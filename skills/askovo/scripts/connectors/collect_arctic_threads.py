#!/usr/bin/env python3
"""Collect monthly Reddit post listings and their archived comment trees."""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import common
from collect_arctic_reddit import normalize_comment as normalize_archive_comment
from collect_legacy_reddit import month_bounds

ARCTIC_POSTS_SEARCH = "https://arctic-shift.photon-reddit.com/api/posts/search"
ARCTIC_COMMENTS_TREE = "https://arctic-shift.photon-reddit.com/api/comments/tree"
POST_FIELDS = "id,title,author,created_utc,score,num_comments,subreddit"
CONNECTOR_ID = "reddit-arctic-shift-historical"
CONNECTOR_REVISION = "1"


def reddit_id(value: Any, prefix: str) -> str:
    text = str(value or "")
    if not text:
        return ""
    return text if text.startswith(prefix) else prefix + text


def post_thread_url(post: Dict[str, Any]) -> Optional[str]:
    post_id = str(post.get("id") or "")
    subreddit = str(post.get("subreddit") or "").removeprefix("r/")
    if post_id and subreddit:
        return f"https://www.reddit.com/r/{subreddit}/comments/{post_id}/_/"
    return None


def fetch_posts(subreddit: str, after: datetime, before: datetime, *,
                max_posts: int, max_requests: int, max_seconds: float,
                timeout: int) -> Dict[str, Any]:
    after_ts = int(after.timestamp())
    before_ts = int(before.timestamp())

    def build_url(cursor: Any) -> str:
        return common.build_url(ARCTIC_POSTS_SEARCH, {
            "subreddit": subreddit,
            "after": after_ts,
            "before": int(cursor),
            "limit": "auto",
            "sort": "desc",
            "fields": POST_FIELDS,
        })

    def parse_page(payload: Dict[str, Any]) -> Dict[str, Any]:
        posts = list(payload.get("data") or [])
        timestamps = [int(float(item["created_utc"])) for item in posts
                      if item.get("created_utc") is not None]
        oldest = min(timestamps) if timestamps else None
        next_cursor = oldest - 1 if oldest is not None and oldest > after_ts else None
        return {"items": posts, "next_cursor": next_cursor}

    return common.collect_json_pages(
        build_url,
        parse_page,
        access_basis="historical_archive",
        source="arctic_shift",
        initial_cursor=before_ts,
        item_key=lambda item: str(item.get("id") or ""),
        max_requests=max_requests,
        max_records=max_posts,
        max_seconds=max_seconds,
        timeout=timeout,
        retries=2,
    )


def flatten_tree(nodes: List[Dict[str, Any]], initial_depth: int = 0) -> Tuple[List[Tuple[Dict[str, Any], int]], List[Dict[str, Any]]]:
    comments: List[Tuple[Dict[str, Any], int]] = []
    collapsed: List[Dict[str, Any]] = []
    stack = [(node, initial_depth) for node in reversed(nodes)]
    while stack:
        node, depth = stack.pop()
        kind = node.get("kind")
        data = node.get("data") or {}
        if kind == "more":
            collapsed.append(data)
            continue
        if kind != "t1" or not data.get("id"):
            continue
        comments.append((data, depth))
        replies = data.get("replies")
        if isinstance(replies, dict):
            children = (replies.get("data") or {}).get("children") or []
        elif isinstance(replies, list):
            children = replies
        else:
            children = []
        for child in reversed(children):
            stack.append((child, depth + 1))
    return comments, collapsed


def fetch_tree(post: Dict[str, Any], *, tree_limit: int, start_breadth: int,
               start_depth: int, max_requests: int, expand_more: bool,
               timeout: int) -> Dict[str, Any]:
    link_id = reddit_id(post.get("id"), "t3_")
    pending: List[Tuple[Optional[str], int]] = [(None, 0)]
    queued = set()
    fetched_subtrees = set()
    empty_subtrees = set()
    collapsed: List[Dict[str, Any]] = []
    comments: List[Tuple[Dict[str, Any], int]] = []
    requests = 0
    while pending and requests < max_requests:
        parent, initial_depth = pending.pop(0)
        params: Dict[str, Any] = {
            "link_id": link_id,
            "limit": tree_limit,
            "start_breadth": start_breadth,
            "start_depth": start_depth,
        }
        if parent is not None:
            params["parent_id"] = reddit_id(parent, "t1_")
        payload = common.request_json(
            common.build_url(ARCTIC_COMMENTS_TREE, params), timeout=timeout, retries=2,
        )
        requests += 1
        page_comments, page_collapsed = flatten_tree(
            list(payload.get("data") or []), initial_depth=initial_depth,
        )
        if parent is not None:
            fetched_subtrees.add(parent)
            if not any(item.get("id") == parent for item, depth in page_comments):
                empty_subtrees.add(parent)
        comments.extend(page_comments)
        collapsed.extend(page_collapsed)
        if not expand_more:
            continue
        for more in page_collapsed:
            for child in more.get("children") or []:
                child_id = str(child).removeprefix("t1_")
                if child_id and child_id not in fetched_subtrees and child_id not in queued:
                    queued.add(child_id)
                    pending.append((child_id, int(more.get("depth") or 0)))
    unexpanded = []
    for more in collapsed:
        children = [str(child).removeprefix("t1_") for child in more.get("children") or []]
        if not children:
            if int(more.get("count") or 0) > 0:
                unexpanded.append(more)
        elif any(child not in fetched_subtrees or child in empty_subtrees for child in children):
            unexpanded.append(more)
    return {
        "comments": comments,
        "requests": requests,
        "tree_status": "partial" if unexpanded or pending else "complete",
        "collapsed_branches": len(collapsed),
        "unexpanded_branches": len(unexpanded),
        "unexpanded_comment_count": sum(int(more.get("count") or 0) for more in unexpanded),
    }


def normalize_tree_comment(item: Dict[str, Any], depth: int, post: Dict[str, Any],
                           tree: Dict[str, Any], run_id: str,
                           source_role: Optional[str], month: str) -> Optional[Dict[str, Any]]:
    row = normalize_archive_comment(item, run_id, source_role)
    if row is None:
        return None
    thread_id = reddit_id(post.get("id"), "t3_")
    subreddit = str(post.get("subreddit") or item.get("subreddit") or "")
    row.update({
        "source_channel": f"r/{subreddit.removeprefix('r/')}",
        "source_query": f"thread_backfill:{subreddit.removeprefix('r/')}:{month}",
        "route_id": f"thread:{thread_id}",
        "thread_id": thread_id,
        "parent_id": item.get("parent_id") or item.get("link_id") or thread_id,
        "depth": depth,
        "thread_title": common.clean_text(post.get("title")),
        "thread_url": post_thread_url(post),
        "post_created_at": common.utc_from_timestamp(post.get("created_utc")),
        "post_num_comments": post.get("num_comments"),
        "tree_status": tree["tree_status"],
        "collapsed_branches": tree["collapsed_branches"],
        "unexpanded_branches": tree["unexpanded_branches"],
        "unexpanded_comment_count": tree["unexpanded_comment_count"],
        "sampling_frame": "legacy_public_archive_subreddit_month_thread_tree",
    })
    if not row.get("source_url"):
        comment_id = str(item.get("id") or "")
        thread_url = post_thread_url(post)
        if thread_url and comment_id:
            row["source_url"] = thread_url + f"{comment_id}/"
    return row


def load_seen(path: Path) -> set:
    seen = set()
    if not path.exists():
        return seen
    for line in path.open(encoding="utf-8"):
        try:
            seen.add(json_record_id(line))
        except (ValueError, KeyError):
            continue
    return seen


def json_record_id(line: str) -> str:
    value = json.loads(line).get("record_id")
    if not value:
        raise KeyError("record_id")
    return str(value)


def write_manifest(out: Path, run_id: str, subreddits: List[str], started_at: str,
                   stats: Dict[str, Any], requested_records: int, stop_reason: str,
                   errors: List[str]) -> Path:
    path = common.write_collection_manifest(
        out, run_id=run_id, platform="reddit", connector_id=CONNECTOR_ID,
        connector_revision=CONNECTOR_REVISION, access_basis="historical_archive",
        query="subreddit_month_thread_tree:" + ",".join(subreddits),
        started_at=started_at, completed_at=common.utc_now_iso(),
        reached_records=stats["comments"], written_records=stats["comments"],
        stop_reason=stop_reason, requested_records=requested_records, errors=errors,
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload.update({
        "requests": stats["requests"],
        "posts_reached": stats["posts"],
        "trees_complete": stats["trees_complete"],
        "trees_partial": stats["trees_partial"],
        "duplicates_skipped": stats["duplicates"],
        "coverage_complete": stop_reason == "completed" and stats["trees_partial"] == 0,
    })
    common.atomic_write_json(path, payload)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--subreddits", default=None)
    parser.add_argument("--config", type=Path, default=None,
                        help='JSON: {"subreddits": [...], "start": "2024-01-01", "end": "2025-01-01"}')
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument("--max-records", type=int, default=5000)
    parser.add_argument("--max-posts", type=int, default=1000)
    parser.add_argument("--max-requests", type=int, default=500)
    parser.add_argument("--max-seconds", type=float, default=3600.0)
    parser.add_argument("--tree-limit", type=int, default=9999)
    parser.add_argument("--start-breadth", type=int, default=1000)
    parser.add_argument("--start-depth", type=int, default=1000)
    parser.add_argument("--max-comments-per-post", type=int, default=1000)
    parser.add_argument("--max-tree-requests-per-post", type=int, default=20)
    parser.add_argument("--no-expand-more", action="store_true")
    parser.add_argument("--sleep", type=float, default=1.0)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--user-agent", required=True)
    parser.add_argument("--author-salt", default=None)
    parser.add_argument("--primary-after-utc", type=int, default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--source-role", default=None)
    parser.add_argument("--out", type=Path, default=Path("arctic_thread_comments.jsonl"))
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()

    cfg: Dict[str, Any] = common.load_json_config(args.config) if args.config else {}
    subreddits = ([value.strip() for value in args.subreddits.split(",") if value.strip()]
                  if args.subreddits else [str(value) for value in cfg.get("subreddits", [])])
    start = args.start or cfg.get("start")
    end = args.end or cfg.get("end")
    if not subreddits or not start or not end:
        raise SystemExit("subreddits, start and end are required")
    if min(args.max_records, args.max_posts, args.max_requests, args.max_comments_per_post,
           args.max_tree_requests_per_post) < 1 or args.max_seconds <= 0:
        raise SystemExit("collection budgets must be positive")
    if not 1 <= args.tree_limit <= 25000 or args.start_breadth < 0 or args.start_depth < 0:
        raise SystemExit("invalid comment tree bounds")

    common.configure(args.user_agent, args.author_salt, args.primary_after_utc)
    run_id = args.run_id or f"arctic-threads-{int(time.time())}"
    started_at = common.utc_now_iso()
    started = time.monotonic()
    stats = {"requests": 0, "posts": 0, "comments": 0, "duplicates": 0,
             "trees_complete": 0, "trees_partial": 0}
    state = {"completed_posts": [], "completed_windows": [], "counts": {},
             "tree_status": {}, "errors": {}}
    if args.state.exists():
        state.update(json.loads(args.state.read_text(encoding="utf-8")))
    completed_posts = set(state["completed_posts"])
    completed_windows = set(state["completed_windows"])
    seen = load_seen(args.out)
    common.ensure_parent(args.out)
    common.ensure_parent(args.state)
    common.atomic_write_json(args.state, state)
    incomplete = False
    stop_all = False

    try:
        for after, before in month_bounds(start, end):
            month = after.strftime("%Y-%m")
            for subreddit in subreddits:
                window_key = f"{subreddit}:{after.date()}:{before.date()}"
                if stop_all:
                    incomplete = True
                    continue
                if window_key in completed_windows:
                    continue
                remaining_seconds = args.max_seconds - (time.monotonic() - started)
                remaining_requests = args.max_requests - stats["requests"]
                if remaining_seconds <= 0 or remaining_requests <= 0 or stats["posts"] >= args.max_posts:
                    incomplete = True
                    stop_all = True
                    continue
                result = fetch_posts(
                    subreddit, after, before,
                    max_posts=args.max_posts - stats["posts"],
                    max_requests=remaining_requests,
                    max_seconds=remaining_seconds,
                    timeout=args.timeout,
                )
                stats["requests"] += result["requests"]
                stats["duplicates"] += result["duplicates"]
                posts = result["items"]
                window_complete = result["complete"]
                for post in posts:
                    post_id = reddit_id(post.get("id"), "t3_")
                    if not post_id or post_id in completed_posts:
                        continue
                    if stats["comments"] >= args.max_records or stats["requests"] >= args.max_requests:
                        incomplete = True
                        stop_all = True
                        window_complete = False
                        break
                    stats["posts"] += 1
                    try:
                        tree = fetch_tree(
                            post, tree_limit=args.tree_limit,
                            start_breadth=args.start_breadth, start_depth=args.start_depth,
                            max_requests=min(args.max_tree_requests_per_post,
                                             args.max_requests - stats["requests"]),
                            expand_more=not args.no_expand_more, timeout=args.timeout,
                        )
                    except Exception as exc:
                        state["errors"][post_id] = str(exc)[:300]
                        common.atomic_write_json(args.state, state)
                        window_complete = False
                        continue
                    stats["requests"] += tree["requests"]
                    rows = []
                    capped = False
                    for item, depth in tree["comments"]:
                        if len(rows) >= args.max_comments_per_post or stats["comments"] >= args.max_records:
                            capped = True
                            break
                        row = normalize_tree_comment(item, depth, post, tree, run_id,
                                                     args.source_role, month)
                        if row is None:
                            continue
                        if row["record_id"] in seen:
                            stats["duplicates"] += 1
                            continue
                        seen.add(row["record_id"])
                        rows.append(row)
                        stats["comments"] += 1
                    if capped:
                        tree["tree_status"] = "partial"
                    for row in rows:
                        row["tree_status"] = tree["tree_status"]
                    common.write_jsonl(args.out, rows, append=True)
                    if tree["tree_status"] == "complete":
                        stats["trees_complete"] += 1
                        completed_posts.add(post_id)
                    else:
                        stats["trees_partial"] += 1
                        window_complete = False
                    state["tree_status"][post_id] = tree["tree_status"]
                    state["counts"][post_id] = len(rows)
                    state["errors"].pop(post_id, None)
                    state["completed_posts"] = sorted(completed_posts)
                    common.atomic_write_json(args.state, state)
                    time.sleep(args.sleep)
                if window_complete and all(reddit_id(post.get("id"), "t3_") in completed_posts for post in posts):
                    completed_windows.add(window_key)
                    state["errors"].pop(window_key, None)
                else:
                    incomplete = True
                state["completed_windows"] = sorted(completed_windows)
                common.atomic_write_json(args.state, state)
    except Exception as exc:
        state["errors"]["run"] = str(exc)[:300]
        common.atomic_write_json(args.state, state)
        write_manifest(args.out, run_id, subreddits, started_at, stats,
                       args.max_records, "failed", [str(exc)])
        raise SystemExit(1) from exc

    errors = list(state["errors"].values())
    stop_reason = "partial" if errors or incomplete else "completed"
    write_manifest(args.out, run_id, subreddits, started_at, stats,
                   args.max_records, stop_reason, errors)
    print(f"wrote {stats['comments']} Arctic Reddit thread comments to {args.out}")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
