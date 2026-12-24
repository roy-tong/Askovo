"""Askovo package module: ``askovo.collection.cdp_extractors``."""
from __future__ import annotations

from typing import Any
from typing import Optional
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

from askovo.collection.cdp_transport import CDP_TARGET_HOSTS
from askovo.core.catalog import platform_index
from askovo.core.paths import HERE


CDP_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/Robot Check|Enter the characters|验证码|异常流量|not a robot/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const reviews = Array.from(document.querySelectorAll('[data-hook="review"], article, [role="article"], .review'));
  const rows = [];
  for (const node of reviews) {
    const pick = (sel) => clean((node.querySelector(sel) || {}).innerText || "");
    const title = pick('[data-hook="review-title"]') || pick("h2, h3") || "";
    const body = pick('[data-hook="review-body"]') || pick("p") || "";
    const text = clean([title, body].filter(Boolean).join("\n"));
    if (text.length < 35) continue;
    const rating = pick('[data-hook="review-star-rating"]') || pick('[class*="a-icon-alt"]') || "";
    const date = pick('[data-hook="review-date"]') || pick("time") || "";
    const author = pick('.a-profile-name') || pick('[data-hook="review-author"]') || "";
    const link = node.querySelector('a[href*="/review"], a[href*="/product-reviews"], a[href]');
    rows.push({
      title: title,
      text: text,
      rating: rating,
      created_at: date,
      author: author,
      source_url: link ? new URL(link.getAttribute("href"), location.href).href : location.href,
      page_url: location.href
    });
  }
  if (!rows.length && bodyText.length > 80) {
    rows.push({title: document.title, text: bodyText.slice(0, 8000), rating: "", created_at: "", author: "", source_url: location.href, page_url: location.href});
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_INSTAGRAM_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/Robot Check|Enter the characters|验证码|异常流量|not a robot|captcha/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const rows = [];
  const seen = new Set();
  const add = (row) => {
    if (!row.text || seen.has(row.id + "|" + row.text)) return;
    seen.add(row.id + "|" + row.text);
    rows.push(row);
  };
  for (const article of document.querySelectorAll("article")) {
    const caption = article.querySelector("h1");
    const authorNode = article.querySelector('a[role="link"]');
    const time = article.querySelector("time[datetime]");
    const permalink = time && time.closest('a[href*="/p/"], a[href*="/reel/"]');
    add({
      id: ((permalink && permalink.getAttribute("href")) || location.href) + "#caption",
      title: "Instagram caption",
      text: clean(caption ? caption.innerText : ""),
      author: clean(authorNode ? authorNode.innerText : ""),
      created_at: time ? time.getAttribute("datetime") || "" : "",
      source_url: permalink ? new URL(permalink.getAttribute("href"), location.href).href : location.href,
      source_channel: clean(authorNode ? authorNode.innerText : ""),
      source_content_type: "post",
      page_url: location.href
    });
  }
  for (const time of document.querySelectorAll("time[datetime]")) {
    let row = time;
    for (let depth = 0; depth < 5 && row.parentElement; depth += 1) row = row.parentElement;
    const text = clean(row.innerText);
    const authorNode = row.querySelector('a[role="link"]');
    const permalink = time.closest('a[href*="/p/"], a[href*="/reel/"], a[href*="/comment/"]');
    const href = permalink ? permalink.getAttribute("href") : location.href;
    add({
      id: String(href) + "#" + (time.getAttribute("datetime") || rows.length),
      title: "Instagram comment",
      text: text,
      author: clean(authorNode ? authorNode.innerText : ""),
      created_at: time.getAttribute("datetime") || "",
      source_url: new URL(href, location.href).href,
      source_channel: clean(authorNode ? authorNode.innerText : ""),
      source_content_type: "comment",
      page_url: location.href
    });
  }
  if (!rows.length && bodyText.length > 80) {
    add({id: location.href, title: document.title, text: bodyText, author: "", created_at: "",
         source_url: location.href, source_channel: "", source_content_type: "page", page_url: location.href});
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_DISCORD_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/Robot Check|Enter the characters|验证码|异常流量|not a robot|captcha/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const header = document.querySelector("h1, [class*='header-'] h1, section h1");
  const channel = clean(header ? header.textContent : "");
  const rows = [];
  for (const li of document.querySelectorAll('li[id^="chat-messages-"]')) {
    const id = (li.id.match(/chat-messages-\d+-\d+-(\d+)/) || [])[1] || li.id;
    const time = li.querySelector("time[datetime]");
    const author = li.querySelector('[class*="username"], [class*="author"]');
    const content = li.querySelector('[class*="messageContent"]');
    rows.push({
      id: id,
      title: "Discord message",
      text: clean(content ? content.innerText : li.innerText),
      author: clean(author ? author.textContent : ""),
      created_at: time ? time.getAttribute("datetime") || "" : "",
      source_url: location.href + "/" + id,
      source_channel: channel,
      source_content_type: "message",
      page_url: location.href
    });
  }
  // 论坛/帖子卡片不是 chat-messages 节点；不单独提取就会退回整页文本，
  // created_at、作者和帖子 URL 全部丢失。
  for (const card of document.querySelectorAll("article")) {
    const titleNode = card.querySelector("h1, h2, h3");
    const time = card.querySelector("time[datetime]");
    const link = card.querySelector('a[href*="/channels/"]');
    const href = link ? link.getAttribute("href") : "";
    const text = clean(card.innerText);
    if (text.length < 40) continue;
    const id = (href.match(/(\d+)(?:[/?]|$)/) || [])[1] || clean(titleNode ? titleNode.textContent : "") || String(rows.length);
    rows.push({
      id: id,
      title: clean(titleNode ? titleNode.textContent : "") || "Discord forum post",
      text: text,
      author: clean((card.querySelector('[class*="username"], [class*="author"]') || {}).textContent),
      created_at: time ? time.getAttribute("datetime") || "" : "",
      source_url: href ? new URL(href, location.href).href : location.href,
      source_channel: channel,
      source_content_type: "forum_post",
      page_url: location.href
    });
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_YOUTUBE_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/Robot Check|Enter the characters|验证码|异常流量|not a robot|captcha/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const videoId = new URL(location.href).searchParams.get("v") || "";
  const channelNode = document.querySelector("ytd-channel-name #text, ytd-video-owner-renderer a");
  const channel = clean(channelNode ? channelNode.textContent : "");
  const rows = [];
  for (const thread of document.querySelectorAll("ytd-comment-thread-renderer")) {
    const comment = thread.querySelector("ytd-comment-view-model") || thread;
    const content = comment.querySelector("#content-text");
    const author = comment.querySelector("#author-text");
    const published = comment.querySelector("#published-time-text");
    const publishedText = clean(published ? published.textContent : "");
    const id = thread.getAttribute("data-comment-id") || comment.getAttribute("data-comment-id") ||
      (comment.querySelector("#published-time-text a") || {}).href || String(rows.length);
    rows.push({
      id: id, title: "YouTube comment", text: clean(content ? content.textContent : ""),
      author: clean(author ? author.textContent : ""), created_at: publishedText,
      date_precision: publishedText ? "relative_text" : "unknown", youtube_video_id: videoId,
      source_url: location.href, source_channel: channel,
      source_content_type: "comment", thread_id: videoId, page_url: location.href
    });
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_X_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/Robot Check|Enter the characters|验证码|异常流量|not a robot|captcha|Are you a robot/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const rows = [];
  const seen = new Set();
  for (const article of document.querySelectorAll('article[data-testid="tweet"], article')) {
    const textNode = article.querySelector('[data-testid="tweetText"]');
    const text = clean(textNode ? textNode.innerText : article.innerText);
    if (text.length < 15) continue;
    const time = article.querySelector("time[datetime]");
    const statusLink = (time && time.closest('a[href*="/status/"]')) || article.querySelector('a[href*="/status/"]');
    const href = statusLink ? statusLink.getAttribute("href") : "";
    const statusId = (href.match(/\/status\/(\d+)/) || [])[1] || "";
    const userNode = article.querySelector('[data-testid="User-Name"]');
    const authorText = clean(userNode ? userNode.innerText : "");
    const handleMatch = authorText.match(/@([A-Za-z0-9_]+)/);
    const author = handleMatch ? "@" + handleMatch[1] : authorText.split(" ")[0] || "";
    const id = statusId || (href + "#" + text.slice(0, 40));
    if (seen.has(id)) continue;
    seen.add(id);
    rows.push({
      id: id,
      title: "X post",
      text: text,
      author: author,
      created_at: time ? time.getAttribute("datetime") || "" : "",
      source_url: href ? new URL(href, location.href).href : location.href,
      source_channel: author,
      source_content_type: location.pathname.includes("/status/") ? "reply" : "post",
      page_url: location.href
    });
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_REDDIT_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/Robot Check|Enter the characters|验证码|异常流量|not a robot|captcha|whoa there, pardner/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const rows = [];
  const seen = new Set();
  const subMatch = location.pathname.match(/\/r\/([^/]+)/);
  const subreddit = subMatch ? subMatch[1] : "";
  for (const post of document.querySelectorAll('shreddit-post, [data-testid="post-container"], article')) {
    const title = clean(post.getAttribute("post-title") || (post.querySelector("h1, h2, h3") || {}).innerText || "");
    const body = clean((post.querySelector('[slot="text-body"], [data-click-id="text"], p') || {}).innerText || "");
    const text = clean([title, body].filter(Boolean).join("\n"));
    if (text.length < 25) continue;
    const href = post.getAttribute("permalink") || ((post.querySelector('a[href*="/comments/"]') || {}).getAttribute("href")) || "";
    const id = post.getAttribute("id") || href || String(rows.length);
    if (seen.has(id)) continue;
    seen.add(id);
    const time = post.querySelector("time[datetime]");
    rows.push({
      id: id,
      title: title || "Reddit post",
      text: text,
      author: clean(post.getAttribute("author") || (post.querySelector('a[href*="/user/"]') || {}).innerText || ""),
      created_at: post.getAttribute("created-timestamp") || (time ? time.getAttribute("datetime") || "" : ""),
      source_url: href ? new URL(href, location.href).href : location.href,
      source_channel: post.getAttribute("subreddit-name") || subreddit,
      source_content_type: "post",
      page_url: location.href
    });
  }
  for (const comment of document.querySelectorAll('shreddit-comment, .Comment')) {
    const body = clean((comment.querySelector('[slot="comment"], p') || comment).innerText || "");
    if (body.length < 20) continue;
    const id = comment.getAttribute("thingid") || comment.id || String(rows.length);
    if (seen.has(id)) continue;
    seen.add(id);
    const time = comment.querySelector("time[datetime]");
    const href = comment.getAttribute("permalink") || "";
    rows.push({
      id: id,
      title: "Reddit comment",
      text: body,
      author: clean(comment.getAttribute("author") || ""),
      created_at: time ? time.getAttribute("datetime") || "" : "",
      source_url: href ? new URL(href, location.href).href : location.href,
      source_channel: subreddit,
      source_content_type: "comment",
      page_url: location.href
    });
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_BILIBILI_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/验证码|异常流量|安全验证|人机验证|captcha/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const rows = [];
  const seen = new Set();
  const videoTitle = clean((document.querySelector("h1.video-title, h1") || {}).innerText || document.title || "");
  for (const node of document.querySelectorAll('.reply-item, .sub-reply-item, .bili-video-card')) {
    const textNode = node.querySelector('.reply-content, .sub-reply-content, .bili-video-card__info--tit');
    const text = clean(textNode ? textNode.innerText : node.innerText);
    if (text.length < 15) continue;
    const author = clean((node.querySelector('.user-name, .sub-user-name, .bili-video-card__info--author') || {}).innerText || "");
    const timeText = clean((node.querySelector('.reply-time, .sub-reply-time, .bili-video-card__info--date') || {}).innerText || "");
    const link = node.querySelector('a[href*="/video/"], a[href]');
    const href = link ? link.getAttribute("href") : "";
    const id = (node.getAttribute("data-id") || href || text.slice(0, 48));
    if (seen.has(id)) continue;
    seen.add(id);
    rows.push({
      id: id,
      title: videoTitle || "Bilibili item",
      text: text,
      author: author,
      created_at: timeText,
      date_precision: timeText ? "relative_text" : "unknown",
      source_url: href ? new URL(href, location.href).href : location.href,
      source_channel: videoTitle,
      source_content_type: node.classList.contains("bili-video-card") ? "video" : "comment",
      page_url: location.href
    });
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_WEIBO_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/验证码|异常流量|安全验证|人机验证|captcha/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const rows = [];
  const seen = new Set();
  for (const card of document.querySelectorAll('.card-wrap, article, [class*="Feed_body"]')) {
    const txtNode = card.querySelector('.txt, [class*="detail_wbtext"]');
    const text = clean(txtNode ? txtNode.innerText : card.innerText);
    if (text.length < 20) continue;
    const author = clean((card.querySelector('.name, [class*="head_name"]') || {}).innerText || "");
    const timeLink = card.querySelector('.from a, [class*="head-info_time"]');
    const href = timeLink ? timeLink.getAttribute("href") || "" : "";
    const timeText = clean(timeLink ? timeLink.innerText : "");
    const id = card.getAttribute("mid") || href || text.slice(0, 48);
    if (seen.has(id)) continue;
    seen.add(id);
    rows.push({
      id: id,
      title: "Weibo post",
      text: text,
      author: author,
      created_at: timeText,
      date_precision: timeText ? "relative_text" : "unknown",
      source_url: href ? new URL(href, location.href).href : location.href,
      source_channel: author,
      source_content_type: "post",
      page_url: location.href
    });
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_TIKTOK_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const bodyText = clean(document.body ? document.body.innerText : "");
  if (/Robot Check|Verify to continue|验证码|异常流量|captcha/i.test(bodyText)) {
    return {error: "challenge_page"};
  }
  const rows = [];
  const seen = new Set();
  for (const node of document.querySelectorAll('[data-e2e="comment-level-1"], [data-e2e="comment-level-2"], [data-e2e="search-card-desc"]')) {
    const text = clean(node.innerText);
    if (text.length < 15) continue;
    const container = node.closest('[class*="CommentItem"], [data-e2e="search_top-item"]') || node.parentElement;
    const author = clean(((container && container.querySelector('[data-e2e="comment-username-1"], [data-e2e="search-card-user-unique-id"]')) || {}).innerText || "");
    const timeText = clean(((container && container.querySelector('[data-e2e="comment-time-1"], [data-e2e="comment-time-2"]')) || {}).innerText || "");
    const link = container ? container.querySelector('a[href*="/video/"]') : null;
    const href = link ? link.getAttribute("href") : "";
    const id = (href + "#" + author + "#" + text.slice(0, 40));
    if (seen.has(id)) continue;
    seen.add(id);
    rows.push({
      id: id,
      title: "TikTok item",
      text: text,
      author: author,
      created_at: timeText,
      date_precision: timeText ? "relative_text" : "unknown",
      source_url: href ? new URL(href, location.href).href : location.href,
      source_channel: author,
      source_content_type: node.getAttribute("data-e2e") === "search-card-desc" ? "video" : "comment",
      page_url: location.href
    });
  }
  return {rows: rows, page_title: document.title, page_url: location.href, page_text: bodyText};
})()
"""


CDP_EXTRACTORS = {
    "instagram": CDP_INSTAGRAM_EXTRACTOR,
    "discord": CDP_DISCORD_EXTRACTOR,
    "youtube": CDP_YOUTUBE_EXTRACTOR,
    "x": CDP_X_EXTRACTOR,
    "reddit": CDP_REDDIT_EXTRACTOR,
    "bilibili": CDP_BILIBILI_EXTRACTOR,
    "weibo": CDP_WEIBO_EXTRACTOR,
    "tiktok": CDP_TIKTOK_EXTRACTOR,
}


CDP_PAGE_EXTRACTOR = r"""
(() => {
  const clean = (s) => String(s || "");
  return {
    title: document.title || "",
    url: location.href,
    text: clean(document.body ? document.body.innerText : "").slice(0, 200000)
  };
})()
"""


def _validate_capture_url(url: str) -> str:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    default_port = 443 if parsed.scheme == "https" else 80
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("capture --url must be an http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("capture --url must not contain credentials")
    if parsed.port not in (None, default_port):
        raise ValueError("capture --url must use the default HTTP(S) port")
    return parsed.geturl()


CAPTURE_HOST_PLATFORMS: dict[str, tuple[str, ...]] = {
    platform: hosts for platform, hosts in CDP_TARGET_HOSTS.items()
}


CAPTURE_HOST_PLATFORMS.update({
    "app_store": ("apps.apple.com",),
    "google_play": ("play.google.com",),
    "hackernews": ("news.ycombinator.com",),
    "stackoverflow": ("stackoverflow.com",),
    "zhihu": ("zhihu.com",),
    "xiaohongshu": ("xiaohongshu.com",),
    "jd": ("jd.com",),
    "taobao": ("taobao.com", "tmall.com"),
    "kickstarter": ("kickstarter.com",),
})


def _platform_for_capture_host(hostname: str) -> str | None:
    host = str(hostname or "").lower().rstrip(".")
    if not host:
        return None
    for platform, domains in CAPTURE_HOST_PLATFORMS.items():
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return platform
    return None


def _capture_scope_failure(study: dict[str, Any], url: str) -> dict[str, Any] | None:
    """Apply collect's explicit allowed_sources rule to a capture URL."""
    scope = study.get("scope") if isinstance(study.get("scope"), dict) else {}
    allowed = scope.get("allowed_sources") if isinstance(scope.get("allowed_sources"), list) else []
    allowed_ids = {str(item).strip() for item in allowed if str(item).strip()}
    parsed = urllib.parse.urlparse(str(url))
    platform = _platform_for_capture_host(parsed.hostname or "")
    host = str(parsed.hostname or "")
    if platform in CDP_TARGET_HOSTS and platform in allowed_ids:
        return None
    if platform not in CDP_TARGET_HOSTS:
        return {
            "status": "cdp_not_allowed",
            "platform": platform,
            "reason": (
                f"page host {host} is outside the CDP-enabled platforms "
                f"({'/'.join(CDP_TARGET_HOSTS)}); capture is not a generic browser route "
                "and blocked platforms never use CDP"),
            "allowed_sources": sorted(allowed_ids),
        }
    return {
        "status": "scope_blocked",
        "platform": platform,
        "reason": (
            f"page host {host} maps to {platform!r}, which is not listed in "
            "study.scope.allowed_sources"),
        "allowed_sources": sorted(allowed_ids),
        "note": "capture reuses the collect scope rule: one entrance, one rule set",
    }


def _capture_adapter_failure(study: dict[str, Any], platform: str) -> dict[str, Any] | None:
    """Match collect's registry and enabled-adapter checks before CDP I/O.

    An expired policy review is a warning, not a stop: capture records the
    review status and keeps the route open at a reduced cadence while a
    re-review is scheduled.
    """
    entry = platform_index().get(platform)
    if not entry or not entry.get("cdp") or entry.get("decision") == "blocked":
        return {
            "status": "cdp_not_allowed", "platform": platform,
            "reason": "CDP is only enabled for authorized visible pages on catalog "
                      "platforms with cdp: true and an approved target host",
        }
    adapters = study.get("source_adapters") if isinstance(study.get("source_adapters"), dict) else {}
    adapter = adapters.get(platform) if isinstance(adapters, dict) else None
    if not isinstance(adapter, dict) or not adapter.get("enabled", False):
        return {
            "status": "adapter_disabled", "platform": platform,
            "reason": "capture requires an enabled platform adapter in study.json, same as collect",
        }
    return None


def _ocr_with_vision(image_path: Path) -> dict[str, Any]:
    """Optional macOS Vision OCR adapter. Returns text/engine/error."""
    script = HERE / "ocr_image.swift"
    if sys.platform != "darwin":
        return {"engine": "macos_vision", "text": "", "error": "macOS Vision OCR only on darwin"}
    if not script.is_file():
        return {"engine": "macos_vision", "text": "", "error": f"missing {script.name}"}
    try:
        proc = subprocess.run(["swift", str(script), str(image_path)],
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"engine": "macos_vision", "text": "", "error": str(exc)[:300]}
    if proc.returncode != 0:
        return {"engine": "macos_vision", "text": "",
                "error": (proc.stderr or proc.stdout or "ocr failed").strip()[:300]}
    text = proc.stdout.strip()
    return {"engine": "macos_vision", "text": text,
            "error": "" if text else "no text recognized"}
