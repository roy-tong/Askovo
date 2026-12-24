from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CONNECTORS = ROOT / "skills/askovo/scripts/connectors"
sys.path.insert(0, str(CONNECTORS))


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


threads = load_module("askovo_arctic_threads_test", CONNECTORS / "collect_arctic_threads.py")


def post(post_id: str = "p1") -> dict:
    return {
        "id": post_id,
        "title": "A scene-setting post title",
        "created_utc": 1704067200,
        "num_comments": 2,
        "subreddit": "python",
    }


def comment_node(comment_id: str, parent_id: str, replies=None) -> dict:
    return {
        "kind": "t1",
        "data": {
            "id": comment_id,
            "name": f"t1_{comment_id}",
            "body": f"comment {comment_id} with enough original text",
            "author": "someone",
            "created_utc": 1704067300,
            "link_id": "t3_p1",
            "parent_id": parent_id,
            "subreddit": "python",
            "permalink": f"/r/python/comments/p1/title/{comment_id}/",
            "replies": {"kind": "Listing", "data": {"children": replies or []}},
        },
    }


def more_node(child: str, count: int = 1, depth: int = 1) -> dict:
    return {
        "kind": "more",
        "data": {
            "id": child,
            "name": f"t1_{child}",
            "parent_id": "t1_c1",
            "children": [child],
            "count": count,
            "depth": depth,
        },
    }


class ArcticThreadTests(unittest.TestCase):
    def test_post_search_uses_auto_and_time_cursor(self):
        captured = {}

        def fake_collect(build_url, parse_page, **kwargs):
            captured.update(kwargs)
            captured["url"] = build_url(1704153600)
            dated_post = post()
            dated_post["created_utc"] = 1704070000
            captured["parsed"] = parse_page({"data": [dated_post]})
            return {"items": [], "requests": 0, "duplicates": 0, "complete": True}

        with mock.patch.object(threads.common, "collect_json_pages", side_effect=fake_collect):
            threads.fetch_posts(
                "python", datetime(2024, 1, 1, tzinfo=timezone.utc),
                datetime(2024, 2, 1, tzinfo=timezone.utc),
                max_posts=10, max_requests=5, max_seconds=30, timeout=10,
            )
        self.assertIn("limit=auto", captured["url"])
        self.assertIn("sort=desc", captured["url"])
        self.assertEqual(1704069999, captured["parsed"]["next_cursor"])


    def test_common_collect_json_pages_cursor_dedup_and_budgets(self):
        pages = [
            {"data": [dict(post(), id="p1"), dict(post(), id="p2")]},
            {"data": [dict(post(), id="p2"), dict(post(), id="p3")]},
        ]

        calls = []
        def fake_request(url, timeout, retries):
            calls.append(url)
            return pages[len(calls) - 1]

        cursors = []
        def build_url(cursor):
            cursors.append(cursor)
            return f"https://example.test/items?cursor={cursor}"

        with mock.patch.object(threads.common, "request_json", side_effect=fake_request):
            res = threads.common.collect_json_pages(
                build_url, lambda payload: {"items": payload["data"], "next_cursor": 1 if len(calls) < 2 else None},
                initial_cursor=0, item_key=lambda item: item["id"],
                max_requests=5, max_records=10, max_seconds=30, timeout=5,
            )
        self.assertTrue(res["complete"])
        self.assertEqual(["p1", "p2", "p3"], [r["id"] for r in res["items"]])

        seq = iter([{"items": [{"id": "a"}], "next_cursor": 1},
                    {"items": [{"id": "b"}], "next_cursor": 2},
                    {"items": [{"id": "c"}], "next_cursor": 3}])
        with mock.patch.object(threads.common, "request_json", side_effect=lambda *a, **k: next(seq)):
            capped = threads.common.collect_json_pages(
                lambda cur: f"https://example.test/?c={cur}",
                lambda payload: payload,
                initial_cursor=0, max_requests=2, max_records=10, max_seconds=30, timeout=5,
            )
        self.assertFalse(capped["complete"])
        self.assertEqual(2, capped["requests"])
        self.assertEqual(["a", "b"], [r["id"] for r in capped["items"]])

    def test_tree_expands_more_children_and_preserves_absolute_depth(self):
        initial = {"data": [comment_node("c1", "t3_p1", [more_node("c2", depth=1)])]}
        subtree = {"data": [comment_node("c2", "t1_c1")]}
        calls = []

        def fake_request(url, timeout, retries):
            calls.append(url)
            return subtree if "parent_id=t1_c2" in url else initial

        with mock.patch.object(threads.common, "request_json", side_effect=fake_request):
            result = threads.fetch_tree(
                post(), tree_limit=100, start_breadth=10, start_depth=10,
                max_requests=3, expand_more=True, timeout=10,
            )
        self.assertEqual("complete", result["tree_status"])
        self.assertEqual(2, result["requests"])
        self.assertEqual([("c1", 0), ("c2", 1)],
                         [(item["id"], depth) for item, depth in result["comments"]])
        self.assertEqual(0, result["unexpanded_branches"])
        self.assertEqual(2, len(calls))

    def test_unexpanded_more_is_partial(self):
        initial = {"data": [comment_node("c1", "t3_p1", [more_node("c2", count=4, depth=1)])]}
        with mock.patch.object(threads.common, "request_json", return_value=initial):
            result = threads.fetch_tree(
                post(), tree_limit=100, start_breadth=10, start_depth=10,
                max_requests=1, expand_more=True, timeout=10,
            )
        self.assertEqual("partial", result["tree_status"])
        self.assertEqual(1, result["unexpanded_branches"])
        self.assertEqual(4, result["unexpanded_comment_count"])

    def test_empty_response_for_promised_subtree_is_partial(self):
        initial = {"data": [comment_node("c1", "t3_p1", [more_node("c2", count=1, depth=1)])]}

        def fake_request(url, timeout, retries):
            return {"data": []} if "parent_id=t1_c2" in url else initial

        with mock.patch.object(threads.common, "request_json", side_effect=fake_request):
            result = threads.fetch_tree(
                post(), tree_limit=100, start_breadth=10, start_depth=10,
                max_requests=2, expand_more=True, timeout=10,
            )
        self.assertEqual("partial", result["tree_status"])
        self.assertEqual(1, result["unexpanded_branches"])

    def test_title_context_is_metadata_not_comment_text(self):
        tree = {"tree_status": "complete", "collapsed_branches": 0,
                "unexpanded_branches": 0, "unexpanded_comment_count": 0}
        item = comment_node("c1", "t3_p1")["data"]
        row = threads.normalize_tree_comment(item, 0, post(), tree, "run-1", None, "2024-01")
        self.assertEqual("A scene-setting post title", row["thread_title"])
        self.assertEqual("t3_p1", row["thread_id"])
        self.assertEqual("t3_p1", row["parent_id"])
        self.assertEqual(0, row["depth"])
        self.assertEqual(item["body"], row["text"])
        self.assertNotIn(row["thread_title"], row["text"])
        self.assertFalse(row["primary_sample_eligible"])

    def test_main_writes_tree_records_state_and_coverage_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out.jsonl"
            state = root / "state.json"
            argv = [
                "collect_arctic_threads.py", "--subreddits", "python",
                "--start", "2024-01-01", "--end", "2024-02-01",
                "--out", str(out), "--state", str(state),
                "--user-agent", "askovo-test/1.0", "--run-id", "run-1", "--sleep", "0",
            ]
            listing = {"items": [post()], "requests": 1, "duplicates": 0, "complete": True}
            tree = {
                "comments": [(comment_node("c1", "t3_p1")["data"], 0)],
                "requests": 1, "tree_status": "complete", "collapsed_branches": 0,
                "unexpanded_branches": 0, "unexpanded_comment_count": 0,
            }
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(threads, "fetch_posts", return_value=listing), \
                    mock.patch.object(threads, "fetch_tree", return_value=tree):
                threads.main()
            rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(1, len(rows))
            self.assertEqual("A scene-setting post title", rows[0]["thread_title"])
            saved = json.loads(state.read_text(encoding="utf-8"))
            self.assertEqual(["t3_p1"], saved["completed_posts"])
            self.assertEqual(1, len(saved["completed_windows"]))
            manifest = json.loads((root / "out.manifest.json").read_text(encoding="utf-8"))
            self.assertEqual("completed", manifest["stop_reason"])
            self.assertTrue(manifest["coverage_complete"])
            self.assertEqual(2, manifest["requests"])
            self.assertEqual(1, manifest["trees_complete"])


if __name__ == "__main__":
    unittest.main()
