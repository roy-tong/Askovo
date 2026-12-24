"""Local browser & WebBridge lifecycle manager for Askovo CDP collection.

Encapsulates local Chromium/Chrome/Edge discovery, isolated persistent profile
launch with loopback-only remote debugging (``127.0.0.1``), WebBridge daemon
probing, and structured tab listing so host agents and users do not fail with
raw ``Connection refused`` errors on port 9222.

Safety boundaries:
- Loopback endpoints only (``127.0.0.1`` / ``localhost`` / ``::1``).
- Always uses an isolated profile directory (default ``~/.askovo/browser-profile``);
  never touches the user's primary browser profile, reads stored credentials, or
  exports cookies.
- Login remains strictly user-operated; opening a platform tab lets the human
  sign in once and reuse that persistent isolated profile across sessions.
- Never bypasses CAPTCHAs, botwalls, or platform challenges.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Sequence

from askovo.collection.cdp_extractors import _platform_for_capture_host
from askovo.collection.cdp_transport import (
    CDP_LOOPBACK_HOSTS,
    _CDP_OPENER,
    _read_limited_json,
    _validate_cdp_base,
    cdp_new_page,
)

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


#: Loopback-only opener that explicitly disables system HTTP proxies so local
#: proxy tools (e.g. Clash/Surge) never hijack 127.0.0.1 CDP or WebBridge calls.
_LOOPBACK_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
DEFAULT_CDP_PORT = 9222
DEFAULT_CDP_URL = f"http://127.0.0.1:{DEFAULT_CDP_PORT}"
DEFAULT_WEBBRIDGE_URL = "http://127.0.0.1:10086/command"

PLATFORM_START_URLS: dict[str, str] = {
    "x": "https://x.com/explore",
    "reddit": "https://www.reddit.com/",
    "youtube": "https://www.youtube.com/",
    "instagram": "https://www.instagram.com/",
    "tiktok": "https://www.tiktok.com/",
    "discord": "https://discord.com/app",
    "bilibili": "https://www.bilibili.com/",
    "weibo": "https://weibo.com/",
    "amazon": "https://www.amazon.com/",
    "kickstarter": "https://www.kickstarter.com/",
    "github": "https://github.com/",
    "hackernews": "https://news.ycombinator.com/",
}

_MAC_BROWSER_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("Google Chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    ("Google Chrome Canary", "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary"),
    ("Chromium", "/Applications/Chromium.app/Contents/MacOS/Chromium"),
    ("Microsoft Edge", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ("Brave Browser", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
    ("Arc", "/Applications/Arc.app/Contents/MacOS/Arc"),
)

_POSIX_BIN_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("Google Chrome", "google-chrome"),
    ("Google Chrome", "google-chrome-stable"),
    ("Chromium", "chromium"),
    ("Chromium", "chromium-browser"),
    ("Microsoft Edge", "microsoft-edge"),
    ("Brave Browser", "brave-browser"),
)

_WIN_BIN_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ("Google Chrome", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    ("Microsoft Edge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    ("Microsoft Edge", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ("Brave Browser", r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
)


def _askovo_home() -> Path:
    override = os.environ.get("ASKOVO_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".askovo"


def default_profile_dir() -> Path:
    return _askovo_home() / "browser-profile"


def _state_file(port: int) -> Path:
    return _askovo_home() / f"browser-{int(port)}.json"


def _validate_port(port: int) -> int:
    if isinstance(port, bool) or not isinstance(port, int) or port < 1024 or port > 65535:
        raise ValueError("port must be an integer between 1024 and 65535")
    return port


def _validate_loopback_http(url: str) -> str:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if (
        parsed.scheme != "http"
        or parsed.hostname not in CDP_LOOPBACK_HOSTS
        or parsed.username
        or parsed.password
    ):
        raise ValueError("endpoint must be a plain http:// loopback URL")
    return parsed.geturl()


def detect_browsers() -> list[dict[str, str]]:
    """Return installed Chromium-family browsers that support loopback CDP."""
    found: list[dict[str, str]] = []
    seen_paths: set[str] = set()

    def _add(name: str, candidate: str) -> None:
        if not candidate:
            return
        resolved = str(Path(candidate))
        if resolved in seen_paths:
            return
        if Path(resolved).is_file():
            seen_paths.add(resolved)
            found.append({"name": name, "path": resolved})

    env_bin = os.environ.get("ASKOVO_BROWSER_BIN", "").strip()
    if env_bin:
        _add("Configured Browser (ASKOVO_BROWSER_BIN)", env_bin)

    if sys.platform == "darwin":
        for name, path in _MAC_BROWSER_CANDIDATES:
            _add(name, path)
    elif sys.platform.startswith("win"):
        for name, path in _WIN_BIN_CANDIDATES:
            _add(name, path)
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            _add("Google Chrome", str(Path(local_app) / r"Google\Chrome\Application\chrome.exe"))
            _add("Microsoft Edge", str(Path(local_app) / r"Microsoft\Edge\Application\msedge.exe"))
    for name, exe in _POSIX_BIN_CANDIDATES:
        located = shutil.which(exe)
        if located:
            _add(name, located)
    return found


def probe_cdp(
    cdp_base: str = DEFAULT_CDP_URL,
    *,
    timeout: float = 2.0,
    opener: Any = None,
) -> dict[str, Any]:
    """Probe a loopback Chrome DevTools endpoint and summarize open tabs."""
    _validate_cdp_base(cdp_base)
    base = cdp_base.rstrip("/")
    http_opener = opener if opener is not None else _LOOPBACK_OPENER
    try:
        with http_opener.open(f"{base}/json/version", timeout=timeout) as resp:
            version_info = _read_limited_json(resp)
    except Exception as exc:  # noqa: BLE001 - diagnostic probe must never crash caller
        return {
            "ready": False,
            "endpoint": base,
            "browser": "",
            "protocol_version": "",
            "tab_count": 0,
            "tabs": [],
            "platforms_open": [],
            "error": str(exc),
        }
    tabs: list[dict[str, str]] = []
    platforms_open: list[str] = []
    seen_platforms: set[str] = set()
    try:
        with http_opener.open(f"{base}/json/list", timeout=timeout) as resp:
            raw_tabs = _read_limited_json(resp)
        if isinstance(raw_tabs, list):
            for item in raw_tabs:
                if not isinstance(item, dict) or item.get("type") != "page":
                    continue
                url = str(item.get("url") or "")
                host = urllib.parse.urlparse(url).hostname or ""
                platform = _platform_for_capture_host(host) or ""
                if platform and platform not in seen_platforms:
                    seen_platforms.add(platform)
                    platforms_open.append(platform)
                tabs.append(
                    {
                        "id": str(item.get("id") or ""),
                        "title": str(item.get("title") or "")[:140],
                        "url": url,
                        "platform": platform,
                    }
                )
    except Exception:  # noqa: BLE001 - /json/version succeeded, tab listing is best-effort
        pass
    return {
        "ready": True,
        "endpoint": base,
        "browser": str((version_info or {}).get("Browser") or "") if isinstance(version_info, dict) else "",
        "protocol_version": (
            str((version_info or {}).get("Protocol-Version") or "")
            if isinstance(version_info, dict)
            else ""
        ),
        "tab_count": len(tabs),
        "tabs": tabs,
        "platforms_open": sorted(platforms_open),
        "error": "",
    }


def probe_webbridge(
    daemon_url: str | None = None,
    *,
    timeout: float = 1.5,
    opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Probe an optional local WebBridge daemon (e.g. ``127.0.0.1:10086/command``)."""
    url = (
        daemon_url
        or os.environ.get("OVO_BRIDGE_DAEMON")
        or os.environ.get("MKT_BRIDGE_DAEMON")
        or DEFAULT_WEBBRIDGE_URL
    )
    try:
        validated = _validate_loopback_http(url)
    except ValueError as exc:
        return {"ready": False, "daemon_url": url, "tab_count": 0, "error": str(exc)}
    body = json.dumps({"action": "tabs", "args": {}, "session": "askovo"}).encode("utf-8")
    request = urllib.request.Request(
        validated,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    open_fn = opener if opener is not None else _LOOPBACK_OPENER.open
    try:
        with open_fn(request, timeout=timeout) as resp:
            raw = resp.read(256 * 1024).decode("utf-8", errors="replace")
        data = json.loads(raw) if raw.strip() else {}
        tabs = data.get("tabs") if isinstance(data, dict) else []
        if not isinstance(tabs, list):
            tabs = (data.get("result") or {}).get("tabs", []) if isinstance(data, dict) and isinstance(data.get("result"), dict) else []
        return {
            "ready": True,
            "daemon_url": validated,
            "tab_count": len(tabs) if isinstance(tabs, list) else 0,
            "error": "",
        }
    except Exception as exc:  # noqa: BLE001 - optional daemon may not be installed
        return {
            "ready": False,
            "daemon_url": validated,
            "tab_count": 0,
            "error": str(exc),
        }


def browser_status(
    *,
    cdp_base: str = DEFAULT_CDP_URL,
    daemon_url: str | None = None,
    opener: Any = None,
    webbridge_opener: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Full diagnostic report for local browser / CDP / WebBridge readiness."""
    browsers = detect_browsers()
    cdp = probe_cdp(cdp_base, opener=opener)
    webbridge = probe_webbridge(daemon_url, opener=webbridge_opener)
    recommendations: list[str] = []
    if cdp["ready"]:
        recommendations.append(
            f"CDP browser is ready at {cdp['endpoint']}. Use `askovo collect STUDY --platform <p> "
            f"--cdp-url {cdp['endpoint']} --url <URL> --ack-terms --attach-existing` or `askovo capture page`."
        )
    elif browsers:
        recommendations.append(
            "Launch an isolated Askovo browser session with one command: "
            "`askovo browser launch --open-platforms x,reddit,youtube,bilibili`"
        )
    else:
        recommendations.append(
            "No local Chrome/Chromium/Edge binary found (e.g. headless/cloud sandbox). "
            "Use keyless public collectors (`bluesky`, `stackexchange`, `hackernews`, `github`, `youtube`, `v2ex`, `public_web`) "
            "or pass `--fallback-public` to `askovo collect`."
        )
    recommendations.append(
        "Note: `askovo external-research` is the local subprocess bridge (no network); "
        "browser-visible capture uses `askovo browser` + `askovo collect --cdp-url` / `askovo capture page`."
    )
    return {
        "status": "ready" if (cdp["ready"] or webbridge["ready"]) else "not_running",
        "installed_browsers": browsers,
        "cdp": cdp,
        "webbridge": webbridge,
        "profile_dir": str(default_profile_dir()),
        "keyless_public_platforms": [
            "bluesky",
            "hackernews",
            "github",
            "stackexchange",
            "youtube",
            "v2ex",
            "public_web",
        ],
        "recommendations": recommendations,
    }


def _resolve_start_urls(
    urls: Sequence[str] | None = None,
    platforms: Sequence[str] | None = None,
) -> list[str]:
    targets: list[str] = []
    for raw in platforms or ():
        pid = str(raw or "").strip().lower()
        if not pid:
            continue
        if pid not in PLATFORM_START_URLS:
            raise ValueError(
                f"unknown browser platform {pid!r}; choose from: {', '.join(sorted(PLATFORM_START_URLS))}"
            )
        targets.append(PLATFORM_START_URLS[pid])
    for raw_url in urls or ():
        text = str(raw_url or "").strip()
        if not text:
            continue
        parsed = urllib.parse.urlparse(text)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError(f"start URL must be http(s): {text!r}")
        targets.append(text)
    deduped: list[str] = []
    for item in targets:
        if item not in deduped:
            deduped.append(item)
    return deduped


def launch_browser(
    *,
    port: int = DEFAULT_CDP_PORT,
    profile_dir: Path | None = None,
    urls: Sequence[str] | None = None,
    platforms: Sequence[str] | None = None,
    binary: str | None = None,
    wait_seconds: float = 12.0,
    opener: Any = None,
    popen: Callable[..., Any] = subprocess.Popen,
) -> dict[str, Any]:
    """Launch (or reuse) a local Chromium-family browser with loopback CDP enabled."""
    port = _validate_port(port)
    cdp_base = f"http://127.0.0.1:{port}"
    start_urls = _resolve_start_urls(urls=urls, platforms=platforms)

    existing = probe_cdp(cdp_base, timeout=1.5, opener=opener)
    if existing["ready"]:
        opened: list[str] = []
        for target_url in start_urls:
            try:
                cdp_new_page(cdp_base, target_url)
                opened.append(target_url)
            except Exception:  # noqa: BLE001 - best-effort opening extra tabs
                pass
        return {
            "status": "already_running",
            "endpoint": cdp_base,
            "browser": existing["browser"],
            "opened_urls": opened,
            "tab_count": existing["tab_count"] + len(opened),
            "note": "Reusing already-running loopback CDP browser. Sign in manually inside the browser if a platform requires login.",
        }

    chosen_bin = str(binary or "").strip()
    if chosen_bin:
        if not Path(chosen_bin).is_file():
            return {
                "status": "browser_not_found",
                "reason": f"configured browser binary does not exist: {chosen_bin}",
                "fallback_suggestion": "Use keyless public collectors (`bluesky`, `stackexchange`, `hackernews`, `github`, `youtube`, `v2ex`, `public_web`) or `askovo collect ... --fallback-public`.",
            }
    else:
        detected = detect_browsers()
        if not detected:
            return {
                "status": "browser_not_found",
                "reason": "No local Chrome, Chromium, Edge, Brave, or Arc binary was found on this machine.",
                "fallback_suggestion": "In headless or cloud sandboxes, use keyless public collectors (`bluesky`, `stackexchange`, `hackernews`, `github`, `youtube`, `v2ex`, `public_web`) or `askovo collect ... --fallback-public`.",
            }
        chosen_bin = detected[0]["path"]

    user_data_dir = (Path(profile_dir).expanduser().resolve() if profile_dir else default_profile_dir())
    user_data_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        chosen_bin,
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        *(start_urls or ["about:blank"]),
    ]
    proc = popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=(os.name != "nt"),
    )
    deadline = time.monotonic() + max(1.0, float(wait_seconds))
    probe: dict[str, Any] = {"ready": False, "error": "timed out waiting for CDP"}
    while time.monotonic() < deadline:
        probe = probe_cdp(cdp_base, timeout=1.0, opener=opener)
        if probe["ready"]:
            break
        if proc.poll() is not None:
            break
        time.sleep(0.35)

    if not probe["ready"]:
        return {
            "status": "launch_failed",
            "endpoint": cdp_base,
            "binary": chosen_bin,
            "profile_dir": str(user_data_dir),
            "pid": getattr(proc, "pid", None),
            "reason": probe.get("error") or "browser exited before loopback CDP became ready",
            "fallback_suggestion": "Verify GUI session availability or use keyless public collectors (`askovo collect ... --fallback-public`).",
        }

    state_path = _state_file(port)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {
                "port": port,
                "endpoint": cdp_base,
                "pid": getattr(proc, "pid", None),
                "binary": chosen_bin,
                "profile_dir": str(user_data_dir),
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return {
        "status": "launched",
        "endpoint": cdp_base,
        "pid": getattr(proc, "pid", None),
        "binary": chosen_bin,
        "browser": probe.get("browser", ""),
        "profile_dir": str(user_data_dir),
        "opened_urls": start_urls,
        "tab_count": probe.get("tab_count", 0),
        "next_steps": [
            "Log in manually inside the opened browser window if collecting from login-required platforms (e.g. X, Discord, Instagram).",
            f"Run `askovo browser tabs --port {port}` to confirm the exact open URL.",
            f"Run `askovo collect STUDY --platform x --query \"...\" --cdp-url {cdp_base} --url <URL> --ack-terms --attach-existing`.",
        ],
    }


def stop_browser(*, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    """Stop a browser previously launched by ``askovo browser launch``."""
    port = _validate_port(port)
    state_path = _state_file(port)
    if not state_path.is_file():
        return {
            "status": "not_managed",
            "port": port,
            "reason": f"no Askovo-managed browser state found for port {port}",
        }
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "error", "port": port, "reason": str(exc)}
    pid = state.get("pid")
    stopped = False
    error = ""
    if isinstance(pid, int) and pid > 0:
        try:
            os.kill(pid, signal.SIGTERM)
            stopped = True
        except ProcessLookupError:
            stopped = True
        except OSError as exc:
            error = str(exc)
    try:
        state_path.unlink()
    except OSError:
        pass
    return {
        "status": "stopped" if stopped else "error",
        "port": port,
        "pid": pid,
        "error": error,
    }


def list_browser_tabs(
    *,
    cdp_base: str = DEFAULT_CDP_URL,
    opener: Any = None,
) -> dict[str, Any]:
    """List visible page tabs on the loopback CDP browser with platform tags."""
    probe = probe_cdp(cdp_base, opener=opener)
    if not probe["ready"]:
        return {
            "status": "browser_not_running",
            "endpoint": probe["endpoint"],
            "reason": probe["error"],
            "next_action": f"askovo browser launch --port {urllib.parse.urlparse(probe['endpoint']).port or DEFAULT_CDP_PORT}",
        }
    return {
        "status": "ok",
        "endpoint": probe["endpoint"],
        "browser": probe["browser"],
        "tab_count": probe["tab_count"],
        "platforms_open": probe["platforms_open"],
        "tabs": probe["tabs"],
    }


def browser_not_running_payload(platform: str, cdp_base: str, exc: BaseException) -> dict[str, Any]:
    """Structured guidance payload when a CDP command hits an unopened loopback port."""
    port = urllib.parse.urlparse(cdp_base).port or DEFAULT_CDP_PORT
    return {
        "status": "browser_not_running",
        "platform": platform,
        "cdp_endpoint": cdp_base,
        "reason": f"Loopback CDP browser is not listening on {cdp_base}: {exc}",
        "next_action": f"askovo browser launch --port {port} --open-platforms {platform}",
        "fallback_action": (
            f"If running in a headless sandbox without a local browser, rerun with "
            f"`--fallback-public` or collect from keyless public platforms "
            f"(bluesky, stackexchange, hackernews, github, youtube, v2ex, public_web)."
        ),
    }
