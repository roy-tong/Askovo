"""Unit tests for local browser/WebBridge manager, consumer platforms, keyless collectors, and bug fixes."""
from __future__ import annotations

import gzip
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "askovo" / "scripts"
CONNECTORS = SCRIPTS / "connectors"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(CONNECTORS) not in sys.path:
    sys.path.insert(0, str(CONNECTORS))

import common  # noqa: E402
import collect_hn  # noqa: E402
from askovo.collection import browser_bridge, cdp_capture, cdp_extractors, collectors, platform_fit, public_collectors  # noqa: E402


class _FakeHTTPResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(body)
        self.headers = headers or {}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class _FakeOpener:
    def __init__(self, responses: dict[str, bytes]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def open(self, req: object, timeout: float = 5.0) -> _FakeHTTPResponse:
        url = req.full_url if hasattr(req, "full_url") else str(req)
        self.calls.append(url)
        for key, body in self.responses.items():
            if key in url:
                return _FakeHTTPResponse(body)
        raise urllib.error.URLError("connection refused")


def _make_study(tmp: Path, allowed: list[str]) -> Path:
    study = tmp / "study"
    (study / "01-sources").mkdir(parents=True, exist_ok=True)
    (study / "study.json").write_text(
        json.dumps(
            {
                "study_id": "test-public",
                "scope": {"allowed_sources": allowed},
                "source_adapters": {p: {"enabled": True} for p in allowed},
            }
        ),
        encoding="utf-8",
    )
    return study


class BrowserBridgeTests(unittest.TestCase):
    def test_probe_cdp_categorizes_open_platform_tabs(self) -> None:
        opener = _FakeOpener(
            {
                "/json/version": json.dumps(
                    {"Browser": "Chrome/132.0", "Protocol-Version": "1.3"}
                ).encode(),
                "/json/list": json.dumps(
                    [
                        {"id": "1", "type": "page", "title": "Explore / X", "url": "https://x.com/explore"},
                        {"id": "2", "type": "page", "title": "Blender", "url": "https://www.reddit.com/r/blender/"},
                        {"id": "3", "type": "background_page", "title": "ext", "url": "chrome-extension://abc"},
                    ]
                ).encode(),
            }
        )
        res = browser_bridge.probe_cdp("http://127.0.0.1:9222", opener=opener)
        self.assertTrue(res["ready"])
        self.assertEqual("Chrome/132.0", res["browser"])
        self.assertEqual(2, res["tab_count"])
        self.assertEqual(["reddit", "x"], res["platforms_open"])

    def test_probe_cdp_rejects_non_loopback(self) -> None:
        with self.assertRaises(ValueError):
            browser_bridge.probe_cdp("http://192.168.1.5:9222")

    def test_launch_browser_reuses_running_cdp(self) -> None:
        opener = _FakeOpener(
            {
                "/json/version": json.dumps({"Browser": "Chrome/132"}).encode(),
                "/json/list": json.dumps([]).encode(),
            }
        )
        with mock.patch.object(browser_bridge, "cdp_new_page", return_value="ws://127.0.0.1:9222/p/1") as new_page:
            res = browser_bridge.launch_browser(port=9222, platforms=["x"], opener=opener)
        self.assertEqual("already_running", res["status"])
        self.assertEqual(["https://x.com/explore"], res["opened_urls"])
        new_page.assert_called_once_with("http://127.0.0.1:9222", "https://x.com/explore")

    def test_launch_browser_reports_fallback_when_no_binary_found(self) -> None:
        opener = _FakeOpener({})
        with mock.patch.object(browser_bridge, "detect_browsers", return_value=[]):
            res = browser_bridge.launch_browser(port=9222, opener=opener)
        self.assertEqual("browser_not_found", res["status"])
        self.assertIn("--fallback-public", res["fallback_suggestion"])

    def test_capture_page_returns_browser_not_running_instead_of_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = _make_study(Path(tmp), ["x"])
            with mock.patch.object(
                cdp_capture,
                "cdp_new_page",
                side_effect=urllib.error.URLError("Connection refused"),
            ):
                res = cdp_capture.capture_page(
                    study, "https://x.com/explore", "http://127.0.0.1:9222", ack_terms=True
                )
        self.assertEqual("browser_not_running", res["status"])
        self.assertIn("askovo browser launch", res["next_action"])


class ConsumerPlatformAndExtractorTests(unittest.TestCase):
    def test_consumer_platforms_have_dedicated_cdp_extractors(self) -> None:
        for pid in ("x", "reddit", "bilibili", "weibo", "tiktok", "instagram", "discord", "youtube"):
            with self.subTest(platform=pid):
                self.assertIn(pid, cdp_extractors.CDP_EXTRACTORS)
        self.assertIn('data-testid="tweet"', cdp_extractors.CDP_EXTRACTORS["x"])
        self.assertIn("shreddit-comment", cdp_extractors.CDP_EXTRACTORS["reddit"])

    def test_toc_software_query_recommends_consumer_platforms(self) -> None:
        plan = platform_fit.platform_fit("面向 ToC 创作者的 AI 视频与 3D 需求调研", domain="software")
        ids = {item["id"] for item in plan["recommended"]}
        self.assertIn("x", ids)
        self.assertIn("youtube", ids)
        self.assertIn("bluesky", ids)
        self.assertIn("public_web", ids)
        self.assertIn("stackexchange", ids)
        self.assertIn("v2ex", ids)


class KeylessCollectorsAndFallbackTests(unittest.TestCase):
    def test_bluesky_collector_parses_public_xrpc_posts(self) -> None:
        payload = {
            "posts": [
                {
                    "uri": "at://did:plc:123/app.bsky.feed.post/abc123",
                    "author": {"handle": "creator.bsky.social"},
                    "record": {"text": "Character consistency in AI video tools still breaks after 5 seconds.", "createdAt": "2026-12-20T10:00:00Z"},
                    "likeCount": 12,
                    "replyCount": 3,
                }
            ]
        }

        def fake_urlopen(req: object, timeout: float = 20.0) -> _FakeHTTPResponse:
            return _FakeHTTPResponse(json.dumps(payload).encode())

        rows = public_collectors.collect_bluesky("AI video consistency", limit=5, opener=fake_urlopen)
        self.assertEqual(1, len(rows))
        self.assertEqual("bluesky:abc123", rows[0]["id"])
        self.assertEqual("https://bsky.app/profile/creator.bsky.social/post/abc123", rows[0]["url"])

    def test_stackexchange_collector_handles_gzip_response(self) -> None:
        payload = {
            "items": [
                {
                    "question_id": 99901,
                    "title": "Cloth simulation passes through mesh",
                    "body": "<p>My jacket collar keeps clipping during animation.</p>",
                    "link": "https://blender.stackexchange.com/questions/99901",
                    "creation_date": 1766534400,
                    "owner": {"display_name": "artist1"},
                }
            ],
            "has_more": False,
        }
        gz = gzip.compress(json.dumps(payload).encode())

        def fake_urlopen(req: object, timeout: float = 20.0) -> _FakeHTTPResponse:
            return _FakeHTTPResponse(gz, headers={"Content-Encoding": "gzip"})

        rows = public_collectors.collect_stackexchange("cloth simulation", limit=5, site="blender", opener=fake_urlopen)
        self.assertEqual(1, len(rows))
        self.assertEqual("stackexchange:blender:99901", rows[0]["id"])
        self.assertIn("jacket collar keeps clipping", rows[0]["text"])

    def test_public_web_collector_parses_bing_rss(self) -> None:
        rss = b"""<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>AI video consistency review on X</title>
            <link>https://x.com/demo/status/1234567890</link>
            <description>Users report slot-machine regeneration fatigue on 8s clips.</description>
            <pubDate>Thu, 24 Dec 2026 08:00:00 GMT</pubDate>
          </item>
        </channel></rss>"""

        def fake_urlopen(req: object, timeout: float = 20.0) -> _FakeHTTPResponse:
            return _FakeHTTPResponse(rss)

        with mock.patch.dict("os.environ", {"TAVILY_API_KEY": ""}, clear=False):
            rows = public_collectors.collect_public_web("AI video", limit=5, site_domain="x.com", opener=fake_urlopen)
        self.assertEqual(1, len(rows))
        self.assertEqual("https://x.com/demo/status/1234567890", rows[0]["url"])
        self.assertEqual("discovery_search", rows[0]["source_tier"])

    def test_collect_platform_x_with_fallback_public_succeeds_without_paid_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = _make_study(Path(tmp), ["x"])
            fake_rows = [
                {
                    "id": "public_web:abc",
                    "title": "X post snippet",
                    "text": "Switching tools because character face drifts every shot.",
                    "url": "https://x.com/creator/status/42",
                    "created_at": "2026-12-20T00:00:00+00:00",
                    "source_tier": "discovery_search",
                }
            ]
            with mock.patch.dict("os.environ", {"X_BEARER_TOKEN": ""}, clear=False), \
                    mock.patch.object(collectors, "collect_public_web", return_value=fake_rows) as pub:
                res = collectors.collect_platform(
                    study, "x", "AI video consistency", limit=5, fallback_public=True
                )
            self.assertEqual("collected", res["status"], res)
            self.assertTrue(res["fallback_used"])
            self.assertEqual("public_web_search_index", res["access_basis"])
            pub.assert_called_once_with("AI video consistency", limit=5, site_domain="x.com")
            manifest = json.loads(Path(res["manifest"]).read_text(encoding="utf-8"))
            self.assertTrue(manifest["fallback_used"])
            self.assertEqual("discovery_search", manifest["source_tier"])

    def test_collect_platform_blocked_source_supports_explicit_fallback_public(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            study = _make_study(Path(tmp), ["public_web"])
            # Without --fallback-public, blocked platform stays blocked
            blocked = collectors.collect_platform(study, "xiaohongshu", "AI视频 吐槽", limit=5)
            self.assertEqual("blocked", blocked["status"])
            self.assertIn("--fallback-public", blocked["fallback_hint"])

            # With --fallback-public, queries public search index (site:xiaohongshu.com) without scraping
            fake_rows = [
                {
                    "id": "public_web:xhs1",
                    "title": "AI视频抽卡太贵",
                    "text": "普通镜头抽5次才能出1条可用的",
                    "url": "https://www.xiaohongshu.com/explore/abc",
                    "created_at": "2026-12-20T00:00:00+00:00",
                    "source_tier": "discovery_search",
                }
            ]
            with mock.patch.object(collectors, "collect_public_web", return_value=fake_rows) as pub:
                res = collectors.collect_platform(
                    study, "xiaohongshu", "AI视频 吐槽", limit=5, fallback_public=True
                )
            self.assertEqual("collected", res["status"], res)
            self.assertTrue(res["fallback_used"])
            pub.assert_called_once_with("AI视频 吐槽", limit=5, site_domain="xiaohongshu.com")


class FieldBugRegressionTests(unittest.TestCase):
    def test_stable_text_hash_distinguishes_bare_urls(self) -> None:
        h1 = common.stable_text_hash("https://example.com/article/1")
        h2 = common.stable_text_hash("https://example.com/article/2")
        self.assertIsNotNone(h1)
        self.assertIsNotNone(h2)
        self.assertNotEqual(h1, h2)
        # Normal sentences containing different URLs still normalize URLs as before
        s1 = common.stable_text_hash("Check this out https://a.test/1 great tool")
        s2 = common.stable_text_hash("Check this out https://b.test/2 great tool")
        self.assertEqual(s1, s2)

    def test_collect_hn_balances_quota_across_queries(self) -> None:
        def fake_fetch(query: str, *, hits_per_page: int, page: int, after_utc: object, timeout: int):
            if page > 0:
                return [], 1
            hits = [
                {
                    "objectID": f"{query}-{i}",
                    "comment_text": f"Long comment about {query} number {i} for demand validation",
                    "created_at": "2026-12-20T00:00:00Z",
                }
                for i in range(10)
            ]
            return hits, 1

        with mock.patch.object(collect_hn, "_fetch_hn_page", side_effect=fake_fetch):
            rows = collect_hn.collect(
                {"queries": ["q1", "q2", "q3"]},
                max_records=6,
                hits_per_page=10,
                sleep_s=0.0,
                timeout=5,
            )
        self.assertEqual(6, len(rows))
        by_query = {r["source_query"] for r in rows}
        self.assertEqual({"q1", "q2", "q3"}, by_query)


if __name__ == "__main__":
    unittest.main()
