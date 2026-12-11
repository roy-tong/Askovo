#!/usr/bin/env python3
"""Write a file manifest of a HuggingFace dataset repository via the tree API.

Collected from the Tiiny user-research project (scripts/amazon_reviews_2023_manifest.py).
Use it to plan downloads (sizes, paths, oids) before running range_download.py
or the streaming collector. Generic value beyond one project: it works for any
HF dataset id and records exact file oids so a later run can prove which file
revision was consumed.

Project-agnostic changes: `--dataset-id` instead of the hardcoded
McAuley-Lab id (kept as default), `--out` resolved relative to the current
directory instead of the project root, and an explicit `--user-agent`.
"""
from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_DATASET = "McAuley-Lab/Amazon-Reviews-2023"


def main() -> None:
    parser = argparse.ArgumentParser(description="List a HuggingFace dataset repository's files with sizes and oids.")
    parser.add_argument("--dataset-id", default=DEFAULT_DATASET)
    parser.add_argument("--prefix", default="raw", help="keep only paths starting with this prefix (use '' for everything)")
    parser.add_argument("--revision", required=True, help="full reviewed HuggingFace commit SHA")
    parser.add_argument("--user-agent", default="askovo-connector/1.0")
    parser.add_argument("--out", type=Path, default=Path("hf_dataset_manifest.json"))
    args = parser.parse_args()

    tree_url = (
        "https://huggingface.co/api/datasets/"
        + urllib.parse.quote(args.dataset_id, safe="")
        + "/tree/" + urllib.parse.quote(args.revision, safe="") + "?recursive=1"
    )
    tree = None
    try:
        import sys
        scripts_parent = str(Path(__file__).resolve().parents[1])
        if scripts_parent not in sys.path:
            sys.path.append(scripts_parent)
        import shared_capabilities
        acq = shared_capabilities.runtime_module("acquisition")
        if acq is not None and callable(getattr(acq, "fetch_json", None)):
            acquired = acq.fetch_json(
                tree_url,
                access_basis="huggingface_public_dataset_tree_api",
                source="huggingface",
                user_agent=args.user_agent,
                opener=urllib.request.urlopen,
                timeout=60,
            )
            tree = acquired["metadata"]["value"]
    except ImportError:
        tree = None
    if tree is None:
        request = urllib.request.Request(tree_url, headers={"User-Agent": args.user_agent})
        with urllib.request.urlopen(request, timeout=60) as response:
            tree = json.loads(response.read().decode("utf-8"))

    relevant = []
    for item in tree:
        path = item.get("path", "")
        if args.prefix and not path.startswith(args.prefix):
            continue
        relevant.append(
            {
                "dataset_id": args.dataset_id,
                "dataset_revision": args.revision,
                "path": path,
                "size": item.get("size"),
                "type": item.get("type"),
                "oid": item.get("oid"),
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(relevant, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(relevant)} manifest rows for {args.dataset_id} to {args.out}")


if __name__ == "__main__":
    main()
