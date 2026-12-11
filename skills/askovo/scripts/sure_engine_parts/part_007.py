# Source fragment 8 of sure_engine.py; executed by the facade.
from __future__ import annotations

def _write_run(
    study_dir: Path,
    platform: str,
    run_id: str,
    records: list[dict[str, Any]],
    manifest: dict[str, Any],
    raw_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    manifest = dict(manifest)
    source_rows = list(raw_records) if raw_records is not None else list(records)
    try:
        study = load_json(study_dir / "study.json")
    except (OSError, json.JSONDecodeError):
        study = {}
    manifest["study_id"] = str(manifest.get("study_id") or (study.get("study_id") if isinstance(study, dict) else "") or "")
    adapters = study.get("source_adapters", {}) if isinstance(study, dict) else {}
    adapter = adapters.get(platform, {}) if isinstance(adapters, dict) else {}
    if not isinstance(adapter, dict):
        adapter = {}
    for field_name in (
        "connector_id", "connector_repo", "connector_revision", "connector_license",
        "terms_reviewed_at", "data_rights_reviewed_at", "data_rights_basis", "retention_rule",
    ):
        manifest.setdefault(field_name, adapter.get(field_name) or "")
    if not manifest.get("data_rights_basis"):
        manifest["data_rights_basis"] = "See the approved study design; CLI does not verify platform terms"
    connector_id = str(manifest.get("connector_id") or "unknown")
    connector_revision = str(manifest.get("connector_revision") or "unknown")

    raw_dir = study_dir / "02-data" / "raw" / platform
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{run_id}.jsonl"
    manifest_path = study_dir / "01-sources" / "manifests" / f"{run_id}.json"
    if raw_path.exists() or manifest_path.exists():
        raise FileExistsError(f"collection run already exists: {run_id}")
    with raw_path.open("x", encoding="utf-8") as handle:
        for index, raw in enumerate(source_rows):
            normalized = records[index] if index < len(records) else {}
            text = str(raw.get("text") or raw.get("body") or raw.get("selftext") or raw.get("content") or normalized.get("text") or "")
            envelope = {
                "collection_run_id": run_id,
                "connector_id": connector_id,
                "connector_revision": connector_revision,
                "source_platform": platform,
                "source_record_id": str(raw.get("record_id") or raw.get("id") or normalized.get("record_id") or ""),
                "source_parent_id": raw.get("parent_id"),
                "source_url": str(raw.get("source_url") or raw.get("url") or raw.get("html_url") or normalized.get("source_url") or ""),
                "source_channel": str(raw.get("source_channel") or raw.get("subreddit") or ""),
                "source_content_type": str(raw.get("source_content_type") or raw.get("content_type") or "unknown"),
                "created_at": str(raw.get("created_at") or normalized.get("created_at") or ""),
                "collected_at": str(raw.get("collected_at") or now()),
                "content_status": str(raw.get("content_status") or "present"),
                "text": text,
                "source_fields": raw,
            }
            handle.write(json.dumps(envelope, ensure_ascii=False) + "\n")

    normalized_path = study_dir / "02-data" / "normalized.jsonl"
    added = 0
    dropped = {"duplicate_id": 0, "duplicate_text": 0, "id_conflicts": 0}
    conflicts: list[str] = []
    with _locked_file(normalized_path.with_suffix(".lock")):
        existing_ids: dict[str, str] = {}
        existing_hashes: set[str] = set()
        if normalized_path.is_file():
            for line in normalized_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(item, dict):
                    continue
                item_platform = str(item.get("platform") or item.get("source_family") or "unknown")
                item_id = str(item.get("record_id") or "")
                item_hash = str(item.get("normalized_text_hash") or "")
                if item_id:
                    existing_ids[f"{item_platform}:{item_id}"] = item_hash
                if item_hash:
                    existing_hashes.add(f"{item_platform}:{item_hash}")
        with normalized_path.open("a", encoding="utf-8") as handle:
            for record in records:
                record_id = str(record["record_id"])
                text_hash = str(record.get("normalized_text_hash") or "")
                id_key = f"{platform}:{record_id}"
                hash_key = f"{platform}:{text_hash}"
                if id_key in existing_ids:
                    if existing_ids[id_key] != text_hash:
                        dropped["id_conflicts"] += 1
                        conflicts.append(record_id)
                    else:
                        dropped["duplicate_id"] += 1
                    continue
                if text_hash and hash_key in existing_hashes:
                    dropped["duplicate_text"] += 1
                    continue
                record["collection_run_id"] = run_id
                record["connector_id"] = connector_id
                record["connector_revision"] = connector_revision
                record["source_ref"] = str(record.get("source_ref") or record.get("source_url") or "")
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                existing_ids[id_key] = text_hash
                if text_hash:
                    existing_hashes.add(hash_key)
                added += 1

    requested = manifest.get("requested_records", manifest.get("requested", 0))
    for legacy_name in ("requested", "reached", "written"):
        manifest.pop(legacy_name, None)
    previous_dropped = manifest.get("blocked_or_dropped", {})
    blocked_or_dropped = dict(previous_dropped) if isinstance(previous_dropped, dict) else {}
    blocked_or_dropped.update(dropped)
    warnings = list(manifest.get("warnings") or [])
    if conflicts:
        warnings.append("same platform record id with different content: " + ", ".join(conflicts[:20]))
    manifest.update({
        "collection_run_id": run_id,
        "run_id": run_id,
        "requested_records": requested,
        "reached_records": len(source_rows),
        "written_records": added,
        "blocked_or_dropped": blocked_or_dropped,
        "warnings": warnings,
        "stop_reason": manifest.get("stop_reason") or "completed",
        "requested_at": manifest.get("requested_at") or manifest.get("started_at") or now(),
        "completed_at": manifest.get("completed_at") or now(),
        "raw_file": str(raw_path),
    })
    manifest_dir = study_dir / "01-sources" / "manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    with manifest_path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return {
        "run_id": run_id,
        "raw_file": str(raw_path),
        "normalized_added": added,
        "id_conflicts": dropped["id_conflicts"],
        "manifest": str(manifest_path),
    }
def _collect_github(query: str, limit: int, kind: str = "issues") -> list[dict[str, Any]]:
    token = __import__("os").environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "askovo/2.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    endpoint = "issues" if kind == "issues" else "repositories"
    records: list[dict[str, Any]] = []
    page = 1
    while len(records) < limit and page <= 10:
        per_page = min(100, limit - len(records))
        params = urllib.parse.urlencode({"q": query, "per_page": per_page, "page": page, "sort": "created", "order": "desc"})
        url = f"https://api.github.com/search/{endpoint}?{params}"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                raise RuntimeError("GitHub rate limit or permission denied; set GITHUB_TOKEN or reduce request volume") from exc
            raise
        items = payload.get("items", [])
        if not items:
            break
        for item in items:
            records.append(
                {
                    "id": f"github:{item.get('id')}",
                    "title": item.get("title") or item.get("full_name") or "",
                    "text": item.get("body") or item.get("description") or "",
                    "url": item.get("html_url") or "",
                    "author": (item.get("user") or {}).get("login") or (item.get("owner") or {}).get("login") or "",
                    "created_at": item.get("created_at") or "",
                    "context": item.get("repository_url") or item.get("full_name") or "",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
        page += 1
    return records
def _collect_reddit(query: str, limit: int) -> list[dict[str, Any]]:
    import base64
    import os

    client_id = os.environ.get("ASKOVO_REDDIT_CLIENT_ID")
    client_secret = os.environ.get("ASKOVO_REDDIT_CLIENT_SECRET")
    user_agent = os.environ.get("ASKOVO_REDDIT_USER_AGENT", "askovo/2.0")
    if not client_id or not client_secret:
        raise RuntimeError("Reddit requires ASKOVO_REDDIT_CLIENT_ID and ASKOVO_REDDIT_CLIENT_SECRET (approved Data API app)")
    auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    token_request = urllib.request.Request(
        "https://www.reddit.com/api/v1/access_token",
        data=urllib.parse.urlencode({"grant_type": "client_credentials"}).encode(),
        headers={"Authorization": f"Basic {auth}", "User-Agent": user_agent},
    )
    with urllib.request.urlopen(token_request, timeout=30) as response:
        token = json.loads(response.read().decode()).get("access_token")
    if not token:
        raise RuntimeError("Reddit token request returned no access_token")
    records: list[dict[str, Any]] = []
    after = ""
    while len(records) < limit:
        params = {"q": query, "limit": min(100, limit - len(records)), "sort": "relevance", "t": "year", "raw_json": 1}
        if after:
            params["after"] = after
        request = urllib.request.Request(
            "https://oauth.reddit.com/search?" + urllib.parse.urlencode(params),
            headers={"Authorization": f"Bearer {token}", "User-Agent": user_agent},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode())
        children = (payload.get("data") or {}).get("children") or []
        if not children:
            break
        for child in children:
            item = child.get("data") or {}
            records.append(
                {
                    "id": f"reddit:{item.get('id')}",
                    "title": item.get("title") or "",
                    "text": item.get("selftext") or "",
                    "url": "https://www.reddit.com" + str(item.get("permalink") or ""),
                    "author": item.get("author") or "",
                    "created_at": datetime.fromtimestamp(float(item.get("created_utc") or 0), tz=timezone.utc).isoformat() if item.get("created_utc") else "",
                    "context": item.get("subreddit") or "",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                }
            )
            if len(records) >= limit:
                break
        after = (payload.get("data") or {}).get("after") or ""
        if not after:
            break
    return records
def _collect_youtube(query: str, limit: int) -> list[dict[str, Any]]:
    from connectors import collect_youtube_innertube as collector

    records: list[dict[str, Any]] = []
    for video_id in collector.search_videos(query, min(4, limit)):
        payload = collector.post("next", dict(collector.CTX, videoId=video_id))
        meta = collector.video_meta(payload)
        token = collector.comment_token(payload)
        pages = 0
        while token and len(records) < limit and pages < 40:
            page = collector.post("next", dict(collector.CTX, continuation=token))
            pages += 1
            for comment in collector.parse_comments(page):
                if len(records) >= limit:
                    break
                if not comment.get("text") or not comment.get("id"):
                    continue
                records.append({
                    "id": f"youtube:{comment['id']}",
                    "title": meta.get("title", ""),
                    "text": comment["text"],
                    "url": f"https://youtu.be/{video_id}",
                    "author": comment.get("author") or "",
                    "created_at": collector.approx_time(comment.get("time_text"), time.time()) or "",
                    "context": meta.get("channel", ""),
                    "source_channel": meta.get("channel", ""),
                    "source_content_type": "comment",
                    "thread_id": video_id,
                    "youtube_video_id": video_id,
                    "youtube_item_id": comment["id"],
                    "date_precision": "approximate",
                    "claim_type": "need",
                    "evidence_form": "self_report",
                })
            token = collector.next_page_token(page)
            time.sleep(1.2)
    return records
def _collect_hn(query: str, limit: int) -> list[dict[str, Any]]:
    from connectors import collect_hn as collector

    rows = collector.collect({"queries": [query]}, limit, 100, 0.25, 12)
    return [{
        "id": row["record_id"],
        "title": row.get("thread_title", ""),
        "text": row["text"],
        "url": row["source_url"],
        "author": "",
        "created_at": row.get("created_at", ""),
        "context": row.get("source_channel", ""),
        "source_channel": row.get("source_channel", ""),
        "source_content_type": "comment",
        "parent_id": row.get("parent_id"),
        "claim_type": "need",
        "evidence_form": "self_report",
    } for row in rows]
CDP_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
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
MAX_CDP_HANDSHAKE_BYTES = 64 * 1024
MAX_CDP_MESSAGE_BYTES = 16 * 1024 * 1024
CAPTURE_CHALLENGE_WAIT_SECONDS = 5.0
CDP_CALL_TIMEOUT_SECONDS = 30.0
class CDPTimeout(TimeoutError):
    """A CDP call exceeded its budget; the websocket stream is now torn.

    A torn stream is a stop signal, not a retry signal: the next call would
    resume reading in the middle of the previous frame, and on a session
    platform the timeout itself is the anti-automation signature (field:
    Discord drops the login after timeout-then-continue). Reconnect with a
    fresh page instead.
    """

    def __init__(self, method: str, timeout_seconds: float) -> None:
        self.method = method
        self.timeout_seconds = float(timeout_seconds)
        super().__init__(
            f"CDP {method} timed out after {self.timeout_seconds:.0f}s; "
            "the stream is torn — stop touching the platform and reconnect with a fresh page"
        )
class CDPTransportError(RuntimeError):
    """The CDP connection is unusable (torn by an earlier timeout or closed)."""
def _capture_title_reports_not_found(title: str) -> bool:
    return bool(_cdp_strategy().title_reports_not_found(title))
def _validate_cdp_base(cdp_base: str) -> tuple[str, int]:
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
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "ws" or parsed.hostname not in CDP_LOOPBACK_HOSTS or parsed.username or parsed.password:
        raise ValueError("CDP websocket must be a ws:// loopback URL")
    if expected_port is not None and (parsed.port or 80) != expected_port:
        raise ValueError("CDP websocket must stay on the approved loopback port")
class _WebSocket:
    """Minimal RFC6455 client for Chrome DevTools Protocol (ws:// only)."""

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
        header_block = response.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1")
        lines = header_block.split("\r\n")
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
        data = b""
        while len(data) < size:
            chunk = self.sock.recv(size - len(data))
            if not chunk:
                raise ConnectionError("CDP websocket closed")
            data += chunk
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
    def __init__(self, ws: _WebSocket, *, timeout: float = CDP_CALL_TIMEOUT_SECONDS):
        self.ws = ws
        self.timeout = float(timeout)
        self.next_id = 0
        self._broken = ""

    @property
    def broken(self) -> str:
        """Why this client can no longer be used (empty means healthy)."""
        return self._broken

    def _arm_timeout(self, seconds: float) -> None:
        sock = getattr(self.ws, "sock", None)
        if sock is not None:
            try:
                sock.settimeout(seconds)
            except OSError:  # pragma: no cover - socket already closed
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
                    raise TimeoutError(
                        f"{method} exceeded its {budget:g}s wall-clock budget")
                self._arm_timeout(max(0.05, remaining))
                raw = self.ws.recv_text()
                # Events carry no top-level "id"; skip them before parsing.
                if '"id"' not in raw:
                    continue
                message = json.loads(raw)
                if message.get("id") != message_id:
                    continue
                if "error" in message:
                    raise RuntimeError(f"CDP {method} failed: {message['error']}")
                return message.get("result") or {}
        except (socket.timeout, TimeoutError) as exc:
            # The frame boundary is unknown after a timeout: never read on.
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
def _read_limited_json(response: Any) -> Any:
    payload = response.read(MAX_CDP_MESSAGE_BYTES + 1)
    if len(payload) > MAX_CDP_MESSAGE_BYTES:
        raise RuntimeError("CDP response is too large")
    return json.loads(payload.decode("utf-8"))
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None
_CDP_OPENER = urllib.request.build_opener(_NoRedirect)
def cdp_new_page(cdp_base: str, url: str) -> str:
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
CDP_EXTRACTORS = {
    "instagram": CDP_INSTAGRAM_EXTRACTOR,
    "discord": CDP_DISCORD_EXTRACTOR,
    "youtube": CDP_YOUTUBE_EXTRACTOR,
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
    script = Path(__file__).with_name("ocr_image.swift")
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
def capture_page(
    study_dir: Path,
    url: str,
    cdp_base: str,
    ack_terms: bool,
    *,
    ocr: bool = False,
    wait_seconds: float = 2.0,
    attach_existing: bool = False,
) -> dict[str, Any]:
    """Capture a user-authorized visible page through CDP.

    This writes a *candidate capture* under 01-sources/captures/: page text,
    screenshot, optional OCR text, hashes and source metadata. It does not
    register evidence or change the chain; a human must review it first.
    """
    study_dir = Path(study_dir).resolve()
    if not (study_dir / "study.json").is_file():
        return {"status": "error", "reason": f"missing study.json under {study_dir}"}
    if not ack_terms:
        return {"status": "terms_required",
                "reason": "capture needs --ack-terms and a browser session you are authorized to use"}
    try:
        url = _validate_capture_url(url)
        _validate_cdp_base(cdp_base)
    except ValueError as exc:
        return {"status": "error", "reason": str(exc)}
    try:
        study = load_json(study_dir / "study.json")
    except (OSError, json.JSONDecodeError) as exc:
        return {"status": "error", "reason": f"cannot read study.json: {exc}"}
    if not isinstance(study, dict):
        return {"status": "error", "reason": "study.json must be a JSON object"}
    scope_failure = _capture_scope_failure(study, url)
    if scope_failure is not None:
        return scope_failure
    platform = _platform_for_capture_host(urllib.parse.urlparse(url).hostname or "")
    if platform is None:  # defensive: scope validation normally returns first
        return {"status": "cdp_not_allowed", "reason": "capture host is not approved"}
    try:
        _validate_cdp_target(platform, url)
    except ValueError as exc:
        return {"status": "error", "platform": platform, "reason": str(exc)}
    adapter_failure = _capture_adapter_failure(study, platform)
    if adapter_failure is not None:
        return adapter_failure
    strategy = _cdp_strategy()
    policy = strategy.policy_for(platform)
    capture_id = (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                  + "-" + hashlib.sha256(url.encode()).hexdigest()[:8])
    out_dir = study_dir / "01-sources" / "captures"
    out_dir.mkdir(parents=True, exist_ok=True)
    client: CDPClient | None = None
    try:
        ws_url = cdp_existing_page(cdp_base, url) if attach_existing else cdp_new_page(cdp_base, url)
        client = CDPClient(_WebSocket(ws_url))
        client.call("Runtime.enable")
        # `/json/new` returns before navigation commits. A transient about:blank
        # is still the requested page loading, not evidence of a scope escape.
        deadline = time.monotonic() + max(0.5, wait_seconds)
        while True:
            time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))
            value = client.evaluate(CDP_PAGE_EXTRACTOR)
            if not isinstance(value, dict):
                return {"status": "error", "reason": "CDP did not return page content"}
            final_url = str(value.get("url") or url)
            if final_url != "about:blank" or time.monotonic() >= deadline:
                break
        if final_url == "about:blank":
            return {
                "status": "blank_render", "platform": platform,
                "reason": "page navigation did not commit before the capture wait expired; no candidate was written",
                "final_url": final_url, "terminal_state": "BLOCKED_USER_INPUT",
                "next_action": "retry once with a longer --wait after confirming the visible page loaded",
            }
        final_platform = _platform_for_capture_host(
            urllib.parse.urlparse(final_url).hostname or "")
        if final_platform != platform:
            return {
                "status": "scope_blocked", "platform": platform,
                "reason": "final page URL left the approved platform; capture stopped",
                "final_url": final_url,
            }
        try:
            _validate_cdp_target(platform, final_url)
        except ValueError as exc:
            return {"status": "error", "platform": platform, "reason": str(exc)}
        text = str(value.get("text") or "")
        challenge_waited = False
        if strategy.classify_page("", text) == "challenge":
            # Passive wait only: a human may complete the challenge in the same
            # browser. Never solve it, reload through a bypass, or alter the page.
            deadline = time.monotonic() + max(0.0, CAPTURE_CHALLENGE_WAIT_SECONDS)
            while time.monotonic() < deadline:
                time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
                refreshed = client.evaluate(CDP_PAGE_EXTRACTOR)
                if not isinstance(refreshed, dict):
                    continue
                refreshed_text = str(refreshed.get("text") or "")
                if strategy.classify_page("", refreshed_text) != "challenge":
                    value = refreshed
                    text = refreshed_text
                    challenge_waited = True
                    break
            else:
                return {"status": "challenge",
                        "reason": ("page shows a challenge; passive wait expired and "
                                   "human completion was not observed — capture stopped")}
        title = str(value.get("title") or "")
        verdict = strategy.classify_page(title, text)
        if verdict == "challenge":
            # The title can still report the interstitial after the body
            # cleared; never mint a candidate out of a challenge page.
            return {"status": "challenge",
                    "reason": ("page still reports a challenge after the passive wait; "
                               "capture stopped without a candidate")}
        if verdict == "page_not_found":
            # An error page is not research evidence: stop before the
            # screenshot and persist no candidate for it.
            return {
                "status": "page_not_found",
                "platform": platform,
                "reason": ("final page reports a not-found/error state; "
                           "no candidate was written"),
                "final_url": final_url,
                "title": title,
            }
        if verdict == "blank_render":
            # 200 + empty title + empty body is an unsupported rendering stack,
            # not a challenge and not an empty corpus: no candidate, no retry.
            return {
                "status": "blank_render",
                "platform": platform,
                "reason": ("the page returned an empty title and body; this rendering "
                           "stack is unsupported on the CDP channel — pivot to another "
                           "source in the same vertical instead of retrying"),
                "final_url": final_url,
                "title": title,
                "runtime_policy": policy.to_dict(),
            }
        if platform == "discord" and len(text.strip()) < 1500 and strategy.detect_membership_gate(text):
            # Join is not access: a short page that announces a membership gate
            # is a coverage gap, not evidence. Never capture it as a candidate.
            return {
                "status": "membership_gated",
                "platform": platform,
                "reason": ("the page announces a membership verification gate; joining "
                           "a server is not permission to read its history — record the "
                           "gap; no candidate was written"),
                "final_url": final_url,
                "title": title,
                "runtime_policy": policy.to_dict(),
            }
        shot = client.call("Page.captureScreenshot", {"format": "png"})
        raw = shot.get("data") if isinstance(shot, dict) else None
        if not raw:
            return {"status": "error", "reason": "CDP screenshot returned no data"}
        image_path = out_dir / f"{capture_id}.png"
        image_path.write_bytes(base64.b64decode(raw))
        ocr_payload = {"engine": "not_requested", "text": "", "error": ""}
        if ocr:
            ocr_payload = _ocr_with_vision(image_path)
        # 同时保存平台结构化行：整页文本用于人工阅读，结构化行用于 created_at、
        # 作者和后续归一化。只存整页 title/text 会把平台字段全部丢掉。
        structured = client.evaluate(CDP_EXTRACTORS.get(platform, CDP_EXTRACTOR))
        structured_rows = structured.get("rows") if isinstance(structured, dict) else []
        if not isinstance(structured_rows, list):
            structured_rows = []
        structured_created_at = next(
            (str(row.get("created_at") or "") for row in structured_rows
             if str(row.get("created_at") or "").strip()), "")
        structured_author = next(
            (str(row.get("author") or "") for row in structured_rows
             if str(row.get("author") or "").strip()), "")
        payload = {
            "schema": "askovo.page-capture/1",
            "capture_id": capture_id,
            "captured_at": now(),
            "collected_at": now(),
            "url": url,
            "final_url": final_url,
            "source_url": final_url,
            "capture_platform": platform,
            "capture_mode": "attach_existing" if attach_existing else "new_page",
            "title": title,
            "text": text,
            "created_at": structured_created_at,
            "author": structured_author,
            "structured_rows": structured_rows[:200],
            "text_length": len(text),
            "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "screenshot": str(image_path),
            "screenshot_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
            "ocr": {
                "engine": ocr_payload.get("engine"),
                "text": ocr_payload.get("text") or "",
                "text_length": len(str(ocr_payload.get("text") or "")),
                "text_sha256": hashlib.sha256(
                    str(ocr_payload.get("text") or "").encode()).hexdigest(),
                "error": ocr_payload.get("error") or "",
            },
            "cdp_endpoint": cdp_base,
            "ack_terms": True,
            "governance": {
                "transport": "cdp",
                "scope": "allowed_sources_matched",
                "adapter": "enabled",
                "registry_review": "expired" if platform_review_expired(platform) else "current",
                "challenge_check": ("waited_then_passed" if challenge_waited else "passed"),
                "cdp_loopback": True,
                "runtime_policy": policy.to_dict(),
            },
            "review_status": "expired" if platform_review_expired(platform) else "current",
            "warning": (
                "platform policy review is expired; capture continues on the authorized "
                "visible-page route at a reduced cadence and the registry re-review is "
                "scheduled rather than closing the route"
            ) if platform_review_expired(platform) else "",
            "evidence_status": "candidate",
            "note": "candidate capture only; named-human accept with an explicit evidence level is required", 
        }
        json_path = out_dir / f"{capture_id}.json"
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        with (out_dir / "index.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "capture_id": capture_id, "captured_at": payload["captured_at"],
                "url": url, "title": payload["title"],
                "text_sha256": payload["text_sha256"],
                "screenshot": str(image_path),
                "ocr_error": payload["ocr"]["error"],
            }, ensure_ascii=False) + "\n")
        status = "captured"
        if ocr and payload["ocr"]["error"]:
            status = "ocr_failed"
        return {"status": status, "capture_id": capture_id, "capture": str(json_path),
                "screenshot": str(image_path), "ocr": payload["ocr"],
                "platform": platform, "source_url": final_url,
                "review_status": payload["review_status"],
                "evidence_status": "candidate", "text_length": len(text)}
    except (TimeoutError, socket.timeout) as exc:
        # A timeout tears the CDP stream and, on a session platform, is the
        # anti-automation signature itself: stop instead of retrying.
        decision = strategy.classify_failure(exc, platform=platform, policy=policy)
        return {
            "status": "cdp_timeout",
            "platform": platform,
            "reason": str(exc),
            "action": decision["message"],
            "retry_after_seconds": int(policy.timeout_cooldown_minutes * 60),
            "runtime_policy": policy.to_dict(),
        }
    finally:
        if client is not None:
            client.close()
def _collection_scope_failure(study_dir: Path, platform: str, *, fixture: bool = False) -> dict[str, Any] | None:
    study = load_json(study_dir / "study.json")
    scope = study.get("scope", {}) if isinstance(study, dict) else {}
    allowed_sources = scope.get("allowed_sources", []) if isinstance(scope, dict) else []
    if not isinstance(allowed_sources, list) or platform not in allowed_sources:
        return {"status": "scope_blocked", "platform": platform,
                "reason": "platform is not listed in study.scope.allowed_sources"}
    if fixture:
        # 授权离线导出不需要 live adapter；enabled=false 只阻断真实在线采集。
        return None
    adapters = study.get("source_adapters", {}) if isinstance(study, dict) else {}
    adapter = adapters.get(platform) if isinstance(adapters, dict) else None
    if isinstance(adapter, dict) and adapter.get("enabled") is False:
        # 只有显式 enabled=false 才是禁用；缺省配置、fixture 和 CDP 都按原路线放行。
        return {"status": "adapter_disabled", "platform": platform,
                "reason": "live collection requires an enabled platform adapter in study.json"}
    return None
