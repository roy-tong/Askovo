"""Loopback Chrome DevTools Protocol (CDP) transport backed by ``ovo_runtime.cdp``.

Delegates RFC6455 loopback WebSocket framing, JSON-RPC torn-stream guards, and
``/json/new`` + ``/json/list`` attachment to ``ovo_runtime.cdp`` when ``ovo-lab``
is available, while keeping a self-contained stdlib fallback so Askovo stays
independently installable and all ``_CDP_OPENER`` / ``CDPClient`` test hooks
continue working seamlessly.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

from askovo.core.compat import ensure_scripts_on_path
from askovo.core.paths import _cdp_strategy

ensure_scripts_on_path()
import shared_capabilities  # noqa: E402

_RT_CDP = shared_capabilities.runtime_module("cdp")
_RT_BROWSER = shared_capabilities.runtime_module("browser")

CDP_LOOPBACK_HOSTS = (
    set(_RT_CDP.CDP_LOOPBACK_HOSTS)
    if _RT_CDP is not None
    else {"127.0.0.1", "localhost", "::1"}
)
CDP_TARGET_HOSTS = {
    "github": ("github.com",),
    "reddit": ("reddit.com",),
    "youtube": ("youtube.com", "youtu.be"),
    "hackernews": ("news.ycombinator.com",),
    "amazon": ("amazon.com", "amazon.ca", "amazon.co.uk", "amazon.de", "amazon.fr", "amazon.co.jp"),
    "instagram": ("instagram.com",),
    "bilibili": ("bilibili.com",),
    "weibo": ("weibo.com", "weibo.cn"),
    "kickstarter": ("kickstarter.com",),
    "discord": ("discord.com",),
    "x": ("x.com", "twitter.com"),
    "tiktok": ("tiktok.com",),
}
MAX_CDP_HANDSHAKE_BYTES = int(getattr(_RT_CDP, "MAX_CDP_HANDSHAKE_BYTES", 64 * 1024))
MAX_CDP_MESSAGE_BYTES = int(getattr(_RT_CDP, "MAX_CDP_MESSAGE_BYTES", 16 * 1024 * 1024))
CAPTURE_CHALLENGE_WAIT_SECONDS = 5.0
CDP_CALL_TIMEOUT_SECONDS = float(getattr(_RT_CDP, "CDP_CALL_TIMEOUT_SECONDS", 30.0))

if _RT_CDP is not None:
    CDPTimeout = _RT_CDP.CDPTimeout
    CDPTransportError = _RT_CDP.CDPTransportError

    class _WebSocket(_RT_CDP.LoopbackWebSocket):
        """Loopback WebSocket backed by ``ovo_runtime.cdp`` (safe with ``__new__`` test doubles)."""

        def _read_exact(self, size: int) -> bytes:
            if not hasattr(self, "_buf"):
                self._buf = bytearray()
            return super()._read_exact(size)

    CDPClient = _RT_CDP.LoopbackCDPClient
    _NoRedirect = _RT_CDP._NoRedirect
    _CDP_OPENER = _RT_CDP.CDP_OPENER
else:  # pragma: no cover - standalone fallback without ovo-lab
    class CDPTimeout(TimeoutError):
        """A CDP call exceeded its budget; the websocket stream is now torn."""

        def __init__(self, method: str, timeout_seconds: float) -> None:
            self.method = method
            self.timeout_seconds = float(timeout_seconds)
            super().__init__(
                f"CDP {method} timed out after {self.timeout_seconds:.0f}s; "
                "the stream is torn — stop touching the platform and reconnect with a fresh page"
            )

    class CDPTransportError(RuntimeError):
        """The CDP connection is unusable (torn by an earlier timeout or closed)."""

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
            return None

    _CDP_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    class _WebSocket:
        """Minimal RFC6455 loopback client for Chrome DevTools Protocol (ws:// only)."""

        def __init__(self, url: str, timeout: float = 30):
            _validate_cdp_ws_url(url)
            parsed = urllib.parse.urlparse(url)
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or 80
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            self.sock = socket.create_connection((host, port), timeout=timeout)
            key = base64.b64encode(os.urandom(16)).decode()
            request = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            )
            self.sock.sendall(request.encode())
            response = b""
            while b"\r\n\r\n" not in response:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise ConnectionError("CDP websocket handshake closed")
                response += chunk
                if len(response) > MAX_CDP_HANDSHAKE_BYTES:
                    raise ConnectionError("CDP websocket handshake is too large")
            header_block, remainder = response.split(b"\r\n\r\n", 1)
            self._buf = bytearray(remainder)
            lines = header_block.decode("iso-8859-1").split("\r\n")
            if " 101 " not in lines[0]:
                raise ConnectionError(f"CDP websocket handshake failed: {lines[0]}")
            headers = {}
            for line in lines[1:]:
                name, separator, value = line.partition(":")
                if separator:
                    headers[name.strip().lower()] = value.strip()
            expected = base64.b64encode(
                hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
            ).decode()
            if headers.get("sec-websocket-accept") != expected:
                raise ConnectionError("CDP websocket handshake has an invalid accept signature")

        def _read_exact(self, size: int) -> bytes:
            while len(self._buf) < size:
                chunk = self.sock.recv(max(4096, size - len(self._buf)))
                if not chunk:
                    raise ConnectionError("CDP websocket closed")
                self._buf.extend(chunk)
            data = bytes(self._buf[:size])
            del self._buf[:size]
            return data

        def _send_frame(self, opcode: int, payload: bytes) -> None:
            header = bytearray([0x80 | opcode])
            length = len(payload)
            if length < 126:
                header.append(0x80 | length)
            elif length < 65536:
                header.append(0x80 | 126)
                header += struct.pack("!H", length)
            else:
                header.append(0x80 | 127)
                header += struct.pack("!Q", length)
            mask = os.urandom(4)
            masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
            self.sock.sendall(bytes(header) + mask + masked)

        def send_text(self, text: str) -> None:
            self._send_frame(0x1, text.encode("utf-8"))

        def recv_text(self) -> str:
            buffer = bytearray()
            while True:
                first, second = self._read_exact(2)
                fin = bool(first & 0x80)
                opcode = first & 0x0F
                masked = bool(second & 0x80)
                length = second & 0x7F
                if length == 126:
                    length = struct.unpack("!H", self._read_exact(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", self._read_exact(8))[0]
                if length > MAX_CDP_MESSAGE_BYTES or len(buffer) + length > MAX_CDP_MESSAGE_BYTES:
                    raise ConnectionError("CDP websocket message is too large")
                mask = self._read_exact(4) if masked else b""
                payload = self._read_exact(length) if length else b""
                if masked:
                    payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
                if opcode == 0x8:
                    raise ConnectionError("CDP websocket closed by peer")
                if opcode == 0x9:
                    self._send_frame(0xA, payload)
                    continue
                if opcode in (0x1, 0x2):
                    buffer = bytearray(payload)
                elif opcode == 0x0:
                    buffer.extend(payload)
                else:
                    continue
                if fin:
                    return bytes(buffer).decode("utf-8", errors="replace")

        def close(self) -> None:
            try:
                self._send_frame(0x8, b"")
            except OSError:
                pass
            finally:
                try:
                    self.sock.close()
                except OSError:
                    pass

    class CDPClient:
        def __init__(self, ws: Any, *, timeout: float = CDP_CALL_TIMEOUT_SECONDS):
            self.ws = ws
            self.timeout = float(timeout)
            self.next_id = 0
            self._broken = ""

        @property
        def broken(self) -> str:
            return self._broken

        def _arm_timeout(self, seconds: float) -> None:
            sock = getattr(self.ws, "sock", None)
            if sock is not None:
                try:
                    sock.settimeout(seconds)
                except OSError:
                    pass

        def call(self, method: str, params: dict[str, Any] | None = None,
                 *, timeout: float | None = None) -> dict[str, Any]:
            if self._broken:
                raise CDPTransportError(
                    f"CDP connection is unusable ({self._broken}); open a fresh page "
                    "instead of retrying on a torn stream"
                )
            budget = self.timeout if timeout is None else float(timeout)
            deadline = time.monotonic() + max(0.0, budget)
            self.next_id += 1
            message_id = self.next_id
            try:
                self._arm_timeout(budget)
                self.ws.send_text(json.dumps({"id": message_id, "method": method, "params": params or {}}))
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(f"{method} exceeded its {budget:g}s wall-clock budget")
                    self._arm_timeout(max(0.05, remaining))
                    raw = self.ws.recv_text()
                    if '"id"' not in raw:
                        continue
                    message = json.loads(raw)
                    if message.get("id") != message_id:
                        continue
                    if "error" in message:
                        raise RuntimeError(f"CDP {method} failed: {message['error']}")
                    return message.get("result") or {}
            except (socket.timeout, TimeoutError) as exc:
                self._broken = f"{method} timed out after {budget:.0f}s"
                raise CDPTimeout(method, budget) from exc
            except ConnectionError:
                self._broken = "connection closed"
                raise

        def evaluate(self, expression: str, *, timeout: float | None = None) -> Any:
            result = self.call(
                "Runtime.evaluate",
                {"expression": expression, "returnByValue": True, "awaitPromise": True},
                timeout=timeout,
            )
            return (result.get("result") or {}).get("value")

        def close(self) -> None:
            self.ws.close()


def _capture_title_reports_not_found(title: str) -> bool:
    return bool(_cdp_strategy().title_reports_not_found(title))


def _validate_cdp_base(cdp_base: str) -> tuple[str, int]:
    if _RT_CDP is not None:
        return _RT_CDP.validate_cdp_base(cdp_base)
    parsed = urllib.parse.urlparse(cdp_base)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in CDP_LOOPBACK_HOSTS
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("CDP endpoint must be a plain http:// loopback URL")
    return parsed.hostname or "127.0.0.1", parsed.port or 80


def _validate_cdp_target(platform: str, url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    allowed = CDP_TARGET_HOSTS.get(platform, ())
    host_matches = any(host == domain or host.endswith("." + domain) for domain in allowed)
    default_port = 443 if parsed.scheme == "https" else 80
    if (
        parsed.scheme not in {"http", "https"}
        or not host_matches
        or parsed.username
        or parsed.password
        or parsed.port not in (None, default_port)
    ):
        raise ValueError(f"CDP target must be a default-port HTTP(S) URL on an approved {platform} host")


def _validate_cdp_ws_url(url: str, expected_port: int | None = None) -> None:
    if _RT_CDP is not None:
        _RT_CDP.validate_cdp_ws_url(url, expected_port)
        return
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "ws" or parsed.hostname not in CDP_LOOPBACK_HOSTS or parsed.username or parsed.password:
        raise ValueError("CDP websocket must be a ws:// loopback URL")
    if expected_port is not None and (parsed.port or 80) != expected_port:
        raise ValueError("CDP websocket must stay on the approved loopback port")


def _read_limited_json(response: Any) -> Any:
    if _RT_CDP is not None:
        return _RT_CDP.read_limited_json(response)
    payload = response.read(MAX_CDP_MESSAGE_BYTES + 1)
    if len(payload) > MAX_CDP_MESSAGE_BYTES:
        raise RuntimeError("CDP response is too large")
    return json.loads(payload.decode("utf-8"))


def cdp_new_page(cdp_base: str, url: str) -> str:
    if _RT_CDP is not None:
        return _RT_CDP.cdp_new_page(cdp_base, url, opener=_CDP_OPENER)
    _, expected_port = _validate_cdp_base(cdp_base)
    base = cdp_base.rstrip("/")
    target = f"{base}/json/new?{urllib.parse.quote(url, safe='')}"
    request = urllib.request.Request(target, method="PUT")
    try:
        with _CDP_OPENER.open(request, timeout=15) as response:
            payload = _read_limited_json(response)
    except urllib.error.HTTPError as exc:
        if exc.code not in (404, 405):
            exc.close()
            raise
        exc.close()
        with _CDP_OPENER.open(target, timeout=15) as response:
            payload = _read_limited_json(response)
    ws_url = payload.get("webSocketDebuggerUrl") if isinstance(payload, dict) else None
    if not ws_url:
        raise RuntimeError("CDP did not return a page websocket URL")
    _validate_cdp_ws_url(str(ws_url), expected_port)
    return str(ws_url)


def cdp_existing_page(cdp_base: str, url: str) -> str:
    """Attach to an already visible authorized page without navigating it."""
    if _RT_CDP is not None:
        return _RT_CDP.cdp_existing_page(cdp_base, url, opener=_CDP_OPENER)
    _, expected_port = _validate_cdp_base(cdp_base)
    target = cdp_base.rstrip("/") + "/json/list"
    with _CDP_OPENER.open(target, timeout=15) as response:
        payload = _read_limited_json(response)
    if not isinstance(payload, list):
        raise RuntimeError("CDP /json/list did not return an array")
    wanted = url.rstrip("/")
    for item in payload:
        if not isinstance(item, dict) or item.get("type") != "page":
            continue
        if str(item.get("url") or "").rstrip("/") != wanted:
            continue
        ws_url = str(item.get("webSocketDebuggerUrl") or "")
        _validate_cdp_ws_url(ws_url, expected_port)
        return ws_url
    raise RuntimeError(
        "no already-open visible page exactly matches the capture URL; "
        "open it in the user browser or omit --attach-existing"
    )


class _CompatCDPClient:
    """Adapt minimal fake clients (whose call/evaluate omit ``timeout``) for ``CDPClientTransport``."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def call(self, method: str, params: dict[str, Any] | None = None,
             *, timeout: float | None = None) -> dict[str, Any]:
        if timeout is None:
            return self._client.call(method, params)
        try:
            return self._client.call(method, params, timeout=timeout)
        except TypeError:
            return self._client.call(method, params)

    def evaluate(self, expression: str, *, timeout: float | None = None) -> Any:
        if timeout is None:
            return self._client.evaluate(expression)
        try:
            return self._client.evaluate(expression, timeout=timeout)
        except TypeError:
            return self._client.evaluate(expression)

    def close(self) -> None:
        self._client.close()


_SITE_LANES: Any = _RT_BROWSER.SiteLaneLock() if _RT_BROWSER is not None else None
_AUDIT_LEDGER: Any = _RT_BROWSER.AuditLedger() if _RT_BROWSER is not None else None


def open_cdp_session(client: Any, *, site: str, audit: Any = None, lane_lock: Any = None,
                     read_scripts: Any = ()) -> Any:
    """Wrap *client* in a shared read-only ``ovo_runtime.browser.BrowserSession``.

    ``read_scripts`` pins the exact extraction scripts this capture may run.
    Without it the session can read/navigate but cannot execute page scripts.
    """
    if _RT_CDP is None or _RT_BROWSER is None:
        return None
    catalog = _RT_BROWSER.ReadScriptCatalog(read_scripts) if read_scripts else None
    transport = _RT_CDP.CDPClientTransport(_CompatCDPClient(client))
    return _RT_BROWSER.BrowserSession(
        transport,
        product="askovo",
        scope=_RT_BROWSER.SCOPE_READ_ONLY,
        site=site,
        read_script_catalog=catalog,
        audit=audit if audit is not None else _AUDIT_LEDGER,
        lane_lock=lane_lock if lane_lock is not None else _SITE_LANES,
    )


def detect_botwall(text: str) -> Optional[str]:
    """Check *text* against ``ovo_runtime.browser.detect_botwall`` when available."""
    if _RT_BROWSER is not None:
        return _RT_BROWSER.detect_botwall(text)
    return None


def challenge_error_types() -> tuple[type[BaseException], ...]:
    if _RT_BROWSER is not None:
        return (_RT_BROWSER.ChallengeDetectedError,)
    return ()
