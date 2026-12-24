"""Keyless public collectors and compliant public-web fallback cascade.

Provides stdlib-only collectors for open/mainstream platforms that do not require
paid API keys or local browser sessions:
- Bluesky (official AT Protocol public AppView XRPC API)
- Stack Exchange (official REST API 2.3 across 180+ vertical/consumer sites)
- V2EX (Chinese digital-consumer community public JSON API + public index supplement)
- Public Web Search Index (Bing RSS / DuckDuckGo HTML / Google News RSS / optional
  user-provided Tavily or Serper API key) for discovery-grade cross-platform recall
- Reddit keyless cascade (official public read-only JSON -> Arctic Shift archive)
- X official API v2 when ``X_BEARER_TOKEN`` is configured

Boundaries:
- Never bypasses login walls, paywalls, CAPTCHAs, or anti-bot challenges.
- Never uses reverse-engineered internal mobile/web endpoints for blocked sites.
- Every fallback run transparently stamps its actual ``access_basis``,
  ``source_tier``, and ``warnings`` in the returned metadata so manifests remain
  honest and auditable.
"""
from __future__ import annotations

import email.utils
import gzip
import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Callable

DEFAULT_UA = "Mozilla/5.0 (compatible; AskovoResearchBot/2.40; +https://github.com/roy-tong/Askovo)"
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")

PLATFORM_PUBLIC_DOMAINS: dict[str, str] = {
    "x": "x.com",
    "bluesky": "bsky.app",
    "reddit": "reddit.com",
    "youtube": "youtube.com",
    "instagram": "instagram.com",
    "tiktok": "tiktok.com",
    "bilibili": "bilibili.com",
    "weibo": "weibo.com",
    "zhihu": "zhihu.com",
    "xiaohongshu": "xiaohongshu.com",
    "douban": "douban.com",
    "amazon": "amazon.com",
    "app_store": "apps.apple.com",
    "google_play": "play.google.com",
    "kickstarter": "kickstarter.com",
    "v2ex": "v2ex.com",
    "discord": "discord.com",
    "jd": "jd.com",
    "taobao": "taobao.com",
}


def _clean_html(text: Any) -> str:
    raw = html.unescape(str(text or ""))
    raw = TAG_RE.sub(" ", raw)
    return WS_RE.sub(" ", raw).strip()


def _http_get_bytes(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    max_bytes: int = 8 * 1024 * 1024,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> bytes:
    req_headers = {"User-Agent": DEFAULT_UA, "Accept-Encoding": "gzip"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with opener(req, timeout=timeout) as resp:
        raw = resp.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise RuntimeError("response exceeds size cap")
        encoding = ""
        if hasattr(resp, "headers") and resp.headers is not None:
            encoding = str(resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding or raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
        return raw


def _http_get_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> Any:
    raw = _http_get_bytes(url, headers=headers, timeout=timeout, opener=opener)
    return json.loads(raw.decode("utf-8", errors="replace"))


def _parse_rfc2822_iso(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        dt = email.utils.parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        return text


def collect_bluesky(
    query: str,
    limit: int = 100,
    *,
    timeout: float = 20.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> list[dict[str, Any]]:
    """Collect public posts from Bluesky's keyless AT Protocol AppView API."""
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    cursor = ""
    pages = 0
    while len(records) < limit and pages < 12:
        per_page = min(100, limit - len(records))
        params: dict[str, Any] = {"q": query, "limit": per_page}
        if cursor:
            params["cursor"] = cursor
        url = "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts?" + urllib.parse.urlencode(params)
        payload = _http_get_json(
            url,
            headers={"Accept": "application/json", "User-Agent": DEFAULT_UA},
            timeout=timeout,
            opener=opener,
        )
        posts = payload.get("posts") if isinstance(payload, dict) else []
        if not posts:
            break
        pages += 1
        for post in posts:
            if not isinstance(post, dict):
                continue
            uri = str(post.get("uri") or "")
            if not uri or uri in seen:
                continue
            seen.add(uri)
            rec = post.get("record") if isinstance(post.get("record"), dict) else {}
            text = _clean_html(rec.get("text") or "")
            if len(text) < 10:
                continue
            author = post.get("author") if isinstance(post.get("author"), dict) else {}
            handle = str(author.get("handle") or author.get("did") or "")
            rkey = uri.rsplit("/", 1)[-1] if "/" in uri else uri
            post_url = f"https://bsky.app/profile/{handle}/post/{rkey}" if handle and rkey else uri
            created_at = str(rec.get("createdAt") or post.get("indexedAt") or "")
            records.append(
                {
                    "id": f"bluesky:{rkey or hashlib.sha256(uri.encode()).hexdigest()[:16]}",
                    "title": f"Bluesky post by @{handle}" if handle else "Bluesky post",
                    "text": text,
                    "url": post_url,
                    "author": handle,
                    "created_at": created_at,
                    "context": f"likes={post.get('likeCount', 0)},replies={post.get('replyCount', 0)}",
                    "source_channel": handle,
                    "source_content_type": "post",
                    "date_precision": "exact" if created_at else "unknown",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
        cursor = str(payload.get("cursor") or "") if isinstance(payload, dict) else ""
        if not cursor:
            break
        time.sleep(0.3)
    return records


def collect_stackexchange(
    query: str,
    limit: int = 100,
    *,
    site: str = "",
    timeout: float = 20.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> list[dict[str, Any]]:
    """Collect questions from Stack Exchange official public API 2.3 (no key required)."""
    raw_sites = [s.strip().lower() for s in str(site or "").split(",") if s.strip()]
    sites = raw_sites or ["blender", "gamedev", "video", "photography", "stackoverflow"]
    per_site = max(1, (limit + len(sites) - 1) // len(sites))
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for se_site in sites:
        if len(records) >= limit:
            break
        page = 1
        site_count = 0
        while site_count < per_site and len(records) < limit and page <= 5:
            page_size = min(100, per_site - site_count, limit - len(records))
            params = {
                "order": "desc",
                "sort": "relevance",
                "q": query,
                "site": se_site,
                "pagesize": page_size,
                "page": page,
                "filter": "withbody",
            }
            api_key = os.environ.get("STACKEXCHANGE_API_KEY", "").strip()
            if api_key:
                params["key"] = api_key
            url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode(params)
            try:
                payload = _http_get_json(url, timeout=timeout, opener=opener)
            except (urllib.error.URLError, OSError, json.JSONDecodeError):
                break
            items = payload.get("items") if isinstance(payload, dict) else []
            if not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                qid = str(item.get("question_id") or "")
                rec_id = f"stackexchange:{se_site}:{qid}"
                if not qid or rec_id in seen:
                    continue
                seen.add(rec_id)
                title = _clean_html(item.get("title") or "")
                body = _clean_html(item.get("body") or "")
                text = f"{title}\n{body}".strip() if body else title
                if len(text) < 15:
                    continue
                created_ts = item.get("creation_date")
                created_at = (
                    datetime.fromtimestamp(float(created_ts), tz=timezone.utc).isoformat()
                    if created_ts
                    else ""
                )
                owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
                records.append(
                    {
                        "id": rec_id,
                        "title": title,
                        "text": text,
                        "url": str(item.get("link") or f"https://{se_site}.stackexchange.com/questions/{qid}"),
                        "author": str(owner.get("display_name") or ""),
                        "created_at": created_at,
                        "context": se_site,
                        "source_channel": se_site,
                        "source_content_type": "question",
                        "date_precision": "exact" if created_at else "unknown",
                        "claim_type": "need",
                        "evidence_form": "self_report",
                    }
                )
                site_count += 1
                if site_count >= per_site or len(records) >= limit:
                    break
            backoff = payload.get("backoff") if isinstance(payload, dict) else None
            if backoff:
                time.sleep(min(float(backoff), 10.0))
            if not (isinstance(payload, dict) and payload.get("has_more")):
                break
            page += 1
            time.sleep(0.4)
    return records


def collect_v2ex(
    query: str,
    limit: int = 100,
    *,
    node: str = "",
    timeout: float = 20.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> list[dict[str, Any]]:
    """Collect public Chinese discussions from V2EX public JSON API + public index supplement."""
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    endpoints = (
        [f"https://www.v2ex.com/api/topics/show.json?node_name={urllib.parse.quote(node)}"]
        if node
        else [
            "https://www.v2ex.com/api/topics/hot.json",
            "https://www.v2ex.com/api/topics/latest.json",
        ]
    )
    tokens = [tok.lower() for tok in re.split(r"[\s,;|]+", str(query or "").strip()) if len(tok) >= 2]
    for endpoint in endpoints:
        if len(records) >= limit:
            break
        try:
            payload = _http_get_json(endpoint, timeout=timeout, opener=opener)
        except (urllib.error.URLError, OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, list):
            continue
        for topic in payload:
            if not isinstance(topic, dict):
                continue
            tid = str(topic.get("id") or "")
            if not tid or tid in seen:
                continue
            title = _clean_html(topic.get("title") or "")
            body = _clean_html(topic.get("content") or "")
            combined = f"{title}\n{body}".strip()
            if len(combined) < 10:
                continue
            if tokens and not any(tok in combined.lower() for tok in tokens):
                continue
            seen.add(tid)
            created_ts = topic.get("created")
            created_at = (
                datetime.fromtimestamp(float(created_ts), tz=timezone.utc).isoformat()
                if created_ts
                else ""
            )
            member = topic.get("member") if isinstance(topic.get("member"), dict) else {}
            node_info = topic.get("node") if isinstance(topic.get("node"), dict) else {}
            records.append(
                {
                    "id": f"v2ex:{tid}",
                    "title": title,
                    "text": combined,
                    "url": str(topic.get("url") or f"https://www.v2ex.com/t/{tid}"),
                    "author": str(member.get("username") or ""),
                    "created_at": created_at,
                    "context": str(node_info.get("name") or ""),
                    "source_channel": str(node_info.get("title") or node_info.get("name") or "v2ex"),
                    "source_content_type": "post",
                    "date_precision": "exact" if created_at else "unknown",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
    if len(records) < limit and query.strip():
        needed = limit - len(records)
        extra = collect_public_web(
            query,
            limit=needed,
            site_domain="v2ex.com",
            timeout=timeout,
            opener=opener,
        )
        for item in extra:
            url = str(item.get("url") or "")
            tid_match = re.search(r"/t/(\d+)", url)
            key = tid_match.group(1) if tid_match else url
            if key in seen:
                continue
            seen.add(key)
            item["id"] = f"v2ex:{tid_match.group(1)}" if tid_match else item["id"]
            item["source_channel"] = "v2ex_search_index"
            records.append(item)
            if len(records) >= limit:
                break
    return records


def _parse_rss_items(xml_bytes: bytes, *, engine_name: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return rows
    for item in root.findall(".//item"):
        title = _clean_html(item.findtext("title") or "")
        link = str(item.findtext("link") or "").strip()
        desc = _clean_html(item.findtext("description") or "")
        pub_date = _parse_rfc2822_iso(item.findtext("pubDate") or "")
        text = f"{title}\n{desc}".strip() if desc and desc != title else title
        if not link or len(text) < 12:
            continue
        url_hash = hashlib.sha256(link.encode("utf-8")).hexdigest()[:16]
        rows.append(
            {
                "id": f"public_web:{url_hash}",
                "title": title,
                "text": text,
                "url": link,
                "author": "",
                "created_at": pub_date,
                "context": engine_name,
                "source_channel": urllib.parse.urlparse(link).hostname or engine_name,
                "source_content_type": "search_snippet",
                "date_precision": "exact" if pub_date else "unknown",
                "claim_type": "need",
                "evidence_form": "search_snippet",
                "source_tier": "discovery_search",
            }
        )
    return rows


def _parse_ddg_html(html_text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    blocks = re.findall(
        r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>'
        r'(?:.*?class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|span)>)?',
        html_text,
        flags=re.S | re.I,
    )
    for raw_href, raw_title, raw_snippet in blocks:
        href = html.unescape(raw_href).strip()
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            href = qs.get("uddg", [href])[0]
        if not href.startswith(("http://", "https://")):
            continue
        title = _clean_html(raw_title)
        snippet = _clean_html(raw_snippet)
        text = f"{title}\n{snippet}".strip() if snippet else title
        if len(text) < 12:
            continue
        url_hash = hashlib.sha256(href.encode("utf-8")).hexdigest()[:16]
        rows.append(
            {
                "id": f"public_web:{url_hash}",
                "title": title,
                "text": text,
                "url": href,
                "author": "",
                "created_at": "",
                "context": "duckduckgo_html",
                "source_channel": urllib.parse.urlparse(href).hostname or "duckduckgo_html",
                "source_content_type": "search_snippet",
                "date_precision": "unknown",
                "claim_type": "need",
                "evidence_form": "search_snippet",
                "source_tier": "discovery_search",
            }
        )
    return rows


def collect_public_web(
    query: str,
    limit: int = 50,
    *,
    site_domain: str = "",
    timeout: float = 20.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> list[dict[str, Any]]:
    """Collect publicly indexed search snippets without requiring paid API keys.

    Queries Bing RSS, DuckDuckGo HTML, and Google News RSS (pure public index
    feeds, no login/CAPTCHA bypass). If ``TAVILY_API_KEY`` is configured in the
    user's environment, uses the user's authorized Tavily search API first.
    """
    effective_query = query.strip()
    if site_domain and f"site:{site_domain}" not in effective_query.lower():
        effective_query = f"site:{site_domain} {effective_query}".strip()
    records: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    def _extend(items: list[dict[str, Any]]) -> None:
        for item in items:
            url = str(item.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            records.append(item)
            if len(records) >= limit:
                return

    tavily_key = os.environ.get("TAVILY_API_KEY", "").strip()
    if tavily_key and len(records) < limit:
        try:
            body = json.dumps(
                {
                    "api_key": tavily_key,
                    "query": effective_query,
                    "max_results": min(20, limit),
                    "search_depth": "basic",
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://api.tavily.com/search",
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": DEFAULT_UA},
                method="POST",
            )
            with opener(req, timeout=timeout) as resp:
                data = json.loads(resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace"))
            tavily_rows: list[dict[str, Any]] = []
            for item in data.get("results") or []:
                link = str(item.get("url") or "").strip()
                title = _clean_html(item.get("title") or "")
                content = _clean_html(item.get("content") or "")
                text = f"{title}\n{content}".strip() if content else title
                if not link or len(text) < 12:
                    continue
                url_hash = hashlib.sha256(link.encode("utf-8")).hexdigest()[:16]
                tavily_rows.append(
                    {
                        "id": f"public_web:{url_hash}",
                        "title": title,
                        "text": text,
                        "url": link,
                        "author": "",
                        "created_at": str(item.get("published_date") or ""),
                        "context": "tavily_search_api",
                        "source_channel": urllib.parse.urlparse(link).hostname or "tavily",
                        "source_content_type": "search_snippet",
                        "date_precision": "exact" if item.get("published_date") else "unknown",
                        "claim_type": "need",
                        "evidence_form": "search_snippet",
                        "source_tier": "discovery_search",
                    }
                )
            _extend(tavily_rows)
        except Exception:  # noqa: BLE001 - fall through to keyless public feeds
            pass

    if len(records) < limit:
        try:
            bing_url = "https://www.bing.com/search?" + urllib.parse.urlencode(
                {"format": "rss", "q": effective_query, "count": min(50, limit)}
            )
            xml_bytes = _http_get_bytes(bing_url, timeout=timeout, opener=opener)
            _extend(_parse_rss_items(xml_bytes, engine_name="bing_rss"))
        except Exception:  # noqa: BLE001 - try next public index
            pass

    if len(records) < limit:
        try:
            ddg_url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": effective_query})
            html_bytes = _http_get_bytes(ddg_url, timeout=timeout, opener=opener)
            _extend(_parse_ddg_html(html_bytes.decode("utf-8", errors="replace")))
        except Exception:  # noqa: BLE001 - try next public index
            pass

    if len(records) < limit:
        try:
            gn_url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": effective_query})
            xml_bytes = _http_get_bytes(gn_url, timeout=timeout, opener=opener)
            _extend(_parse_rss_items(xml_bytes, engine_name="google_news_rss"))
        except Exception:  # noqa: BLE001 - public feed best-effort
            pass

    return records[:limit]


def collect_reddit_keyless(
    query: str,
    limit: int = 100,
    *,
    timeout: float = 20.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> tuple[list[dict[str, Any]], str, list[str]]:
    """Keyless Reddit fallback: official public read-only JSON -> Arctic Shift archive."""
    warnings: list[str] = []
    # Tier A: official public read-only JSON search (no auth, polite UA)
    try:
        params = urllib.parse.urlencode(
            {"q": query, "limit": min(100, limit), "sort": "relevance", "t": "year", "raw_json": 1}
        )
        payload = _http_get_json(
            f"https://www.reddit.com/search.json?{params}",
            headers={"User-Agent": DEFAULT_UA, "Accept": "application/json"},
            timeout=timeout,
            opener=opener,
        )
        children = (payload.get("data") or {}).get("children") or []
        records: list[dict[str, Any]] = []
        for child in children:
            item = child.get("data") if isinstance(child, dict) else {}
            if not isinstance(item, dict):
                continue
            title = _clean_html(item.get("title") or "")
            body = _clean_html(item.get("selftext") or "")
            text = f"{title}\n{body}".strip() if body else title
            if len(text) < 15:
                continue
            created_utc = item.get("created_utc")
            created_at = (
                datetime.fromtimestamp(float(created_utc), tz=timezone.utc).isoformat()
                if created_utc
                else ""
            )
            records.append(
                {
                    "id": f"reddit:{item.get('id')}",
                    "title": title,
                    "text": text,
                    "url": "https://www.reddit.com" + str(item.get("permalink") or ""),
                    "author": str(item.get("author") or ""),
                    "created_at": created_at,
                    "context": str(item.get("subreddit") or ""),
                    "source_channel": str(item.get("subreddit") or ""),
                    "source_content_type": "post",
                    "date_precision": "exact" if created_at else "unknown",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
        if records:
            warnings.append(
                "Reddit OAuth credentials not set; collected via keyless public read-only search.json."
            )
            return records, "public_readonly_json", warnings
    except Exception as exc:  # noqa: BLE001 - fall through to Arctic Shift
        warnings.append(f"Reddit public search.json unavailable ({exc}); trying Arctic Shift archive.")

    # Tier B: Arctic Shift public archive
    try:
        params = urllib.parse.urlencode({"query": query, "limit": min(100, limit)})
        payload = _http_get_json(
            f"https://arctic-shift.photon-reddit.com/api/posts/search?{params}",
            headers={"User-Agent": DEFAULT_UA, "Accept": "application/json"},
            timeout=timeout,
            opener=opener,
        )
        items = payload.get("data") if isinstance(payload, dict) else []
        records = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            title = _clean_html(item.get("title") or "")
            body = _clean_html(item.get("selftext") or "")
            text = f"{title}\n{body}".strip() if body else title
            if len(text) < 15:
                continue
            created_utc = item.get("created_utc")
            created_at = (
                datetime.fromtimestamp(float(created_utc), tz=timezone.utc).isoformat()
                if created_utc
                else ""
            )
            permalink = str(item.get("permalink") or "")
            records.append(
                {
                    "id": f"reddit:{item.get('id')}",
                    "title": title,
                    "text": text,
                    "url": ("https://www.reddit.com" + permalink) if permalink.startswith("/") else permalink,
                    "author": str(item.get("author") or ""),
                    "created_at": created_at,
                    "context": str(item.get("subreddit") or ""),
                    "source_channel": str(item.get("subreddit") or ""),
                    "source_content_type": "post",
                    "date_precision": "exact" if created_at else "unknown",
                    "source_tier": "legacy_nonofficial_public_archive",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
        if records:
            warnings.append(
                "Collected via Arctic Shift public archive (historical archive, not live Reddit Data API)."
            )
            return records, "historical_archive", warnings
    except Exception as exc:  # noqa: BLE001 - reported to caller
        warnings.append(f"Arctic Shift archive unavailable ({exc}).")

    return [], "unavailable", warnings


def collect_x_official_api(
    query: str,
    limit: int = 100,
    *,
    bearer_token: str = "",
    timeout: float = 20.0,
    opener: Callable[..., Any] = urllib.request.urlopen,
) -> list[dict[str, Any]]:
    """Collect recent X posts using the official X API v2 when ``X_BEARER_TOKEN`` is set."""
    token = (bearer_token or os.environ.get("X_BEARER_TOKEN", "")).strip()
    if not token:
        raise RuntimeError("X_BEARER_TOKEN is not set")
    records: list[dict[str, Any]] = []
    next_token = ""
    pages = 0
    while len(records) < limit and pages < 10:
        max_results = max(10, min(100, limit - len(records)))
        params: dict[str, Any] = {
            "query": query,
            "max_results": max_results,
            "tweet.fields": "created_at,author_id,lang,public_metrics",
            "expansions": "author_id",
            "user.fields": "username",
        }
        if next_token:
            params["next_token"] = next_token
        url = "https://api.x.com/2/tweets/search/recent?" + urllib.parse.urlencode(params)
        payload = _http_get_json(
            url,
            headers={"Authorization": f"Bearer {token}", "User-Agent": DEFAULT_UA},
            timeout=timeout,
            opener=opener,
        )
        users = {
            str(u.get("id")): str(u.get("username") or "")
            for u in ((payload.get("includes") or {}).get("users") or [])
            if isinstance(u, dict)
        }
        tweets = payload.get("data") if isinstance(payload, dict) else []
        if not tweets:
            break
        pages += 1
        for tweet in tweets:
            if not isinstance(tweet, dict):
                continue
            tid = str(tweet.get("id") or "")
            text = _clean_html(tweet.get("text") or "")
            if not tid or len(text) < 10:
                continue
            handle = users.get(str(tweet.get("author_id") or ""), "")
            post_url = f"https://x.com/{handle}/status/{tid}" if handle else f"https://x.com/i/web/status/{tid}"
            records.append(
                {
                    "id": f"x:{tid}",
                    "title": f"X post by @{handle}" if handle else "X post",
                    "text": text,
                    "url": post_url,
                    "author": f"@{handle}" if handle else "",
                    "created_at": str(tweet.get("created_at") or ""),
                    "context": str(tweet.get("lang") or ""),
                    "source_channel": f"@{handle}" if handle else "",
                    "source_content_type": "post",
                    "date_precision": "exact" if tweet.get("created_at") else "unknown",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
        next_token = str((payload.get("meta") or {}).get("next_token") or "")
        if not next_token:
            break
    return records
