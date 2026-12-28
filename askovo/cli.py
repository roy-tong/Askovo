"""`askovo` entry point.

One product command over the bundled SURE research engine and assets.
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

from . import __version__

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT = PACKAGE_DIR.parent


def _runtime_root() -> Path:
    packaged = PACKAGE_DIR / "runtime"
    if (packaged / "scripts" / "askovo.py").is_file():
        return packaged
    return ROOT / "skills" / "askovo"


SKILL = _runtime_root()
CLI = SKILL / "scripts" / "askovo.py"
MCP = SKILL / "scripts" / "askovo_mcp.py"
VERSION_FILE = PACKAGE_DIR / "VERSION" if (PACKAGE_DIR / "VERSION").is_file() else ROOT / "VERSION"

USAGE = """usage: askovo <command> [options]

one entry:
  "<需求>"           shorthand for `do`: route + scaffold in one line
  do "<需求>"        route product domain/stage/method and scaffold a study
  route "<需求>"     route only, no writes
  mode "<需求>"      detect discover/validate/optimize and show the entry contract
  explore <study>    scaffold the five-layer opportunity space for a 0->1 study
  external-research <study> --command <id> --authorize   run a signed host adapter (bounded)
  chain <study>       render the scene-user-pain-need-feature-product-business chain
  market <action> <study> dynamic market structure: init/validate/derive/render/status
  portfolio <action> <study> IPD product portfolio: init/validate/derive/render/status
  roles <action>      80 role families: list/show/recommend/scaffold/template
  platforms "<需求>" rank platforms by data availability and access

research:
  instruments <study>  generate interview/observation/test kits
  collect <study>      run a supported collector or plan an export
  analyze <study>      normalize, dedup and describe collected material (--semantic: unverified candidates)
  semantic <action>    list/review/export constrained candidates; named accept -> E2 observation
  import <study> <file> import interviews/CSV/JSONL/text
  document <file>       convert a local PDF/Office/text source to Markdown (optional Docling)
  codebook <study>     scaffold claim-type codebook
  deliver <study>      plan / MRD / PRD / BRD / ops / role / lifecycle / decision views
  report <study>       write the user-research status projection
  audit <study>        product/business chain gates + signals + per-claim verdicts
  review <study>       decision review: evidence, readiness, falsifiability, bias, deliverables
  decision <action> <study> record/list/replay versioned decisions and current drift
  loop <action> <study>  gap-driven research rounds: plan/authorize/run/status/report
  decide <action>      one-question decide executor: start/status/result/brief/cancel
  issues <action>      issue -> user task/demand: import/extract/list/edit/accept/reject
  brief <study>        Decision Brief: nine-section read-only projection + PRD acceptance
  delta <action>       incremental research delta: sync/show/status/approve (append-only)
  plan <study>         supporting platform/feasibility plan
  demo                 run the bundled offline sample
  doctor               check runtime, catalog, packs and version
  mcp                  start the MCP stdio server
  --version            print the Askovo version
"""


def _require(path: Path) -> None:
    if not path.is_file():
        sys.exit(f"askovo: runtime not found at {path}\nreinstall from the askovo source checkout or a verified local wheel")


def _run(path: Path, argv: list[str]) -> None:
    sys.argv = [str(path), *argv]
    runpy.run_path(str(path), run_name="__main__")


def _doctor() -> int:
    file_version = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.is_file() else "missing"
    checks = [
        ("python>=3.9", sys.version_info >= (3, 9), sys.version.split()[0]),
        ("VERSION", file_version == __version__, f"{__version__} (file: {file_version})"),
        ("askovo.py", CLI.is_file(), str(CLI)),
        ("askovo_mcp.py", MCP.is_file(), str(MCP)),
        ("sample-study", any(
            (path / "examples" / "sample-study" / "study.json").is_file()
            for path in (SKILL, ROOT)
        ), ""),
        ("connector-registry", (SKILL / "assets" / "open-source-connectors.json").is_file(), ""),
        ("method-catalog", (SKILL / "assets" / "method-catalog.json").is_file(), ""),
        ("domain-packs", len(list((SKILL / "assets" / "domain-packs").glob("*.json"))) == 5, ""),
        ("role-runtime", (SKILL / "scripts" / "role_catalog.py").is_file(), ""),
        ("role-catalog", (SKILL / "assets" / "role-catalog.json").is_file(), ""),
        ("industry-contexts", (SKILL / "assets" / "industry-contexts.json").is_file(), ""),
        ("platform-catalog", (SKILL / "assets" / "platform-catalog.json").is_file(), ""),
    ]
    for name, ok, detail in checks:
        print(f"[{'ok' if ok else 'FAIL'}] {name} {detail}".rstrip())
    return 0 if all(ok for _, ok, _ in checks) else 1


def main() -> int:
    argv = sys.argv[1:]

    if argv[:1] in (["--version"], ["-V"]):
        print(f"Askovo {__version__}")
        return 0

    if not argv:
        print(USAGE)
        return 0

    if argv[0] in ("-h", "--help"):
        from askovo.commands.main import main as commands_main

        return int(commands_main(argv))

    cmd, rest = argv[0], argv[1:]

    if cmd == "doctor":
        return _doctor()

    if cmd == "document":
        import argparse
        import json
        from .documents import DocumentIntakeError, ingest_document

        parser = argparse.ArgumentParser(prog="askovo document",
                                         description="Extract a local document; no claims are registered")
        parser.add_argument("source")
        parser.add_argument("--out", required=True, help="Markdown output path")
        parser.add_argument("--force", action="store_true")
        opts = parser.parse_args(rest)
        try:
            result = ingest_document(opts.source, opts.out, overwrite=opts.force)
        except (DocumentIntakeError, OSError) as exc:
            print(f"askovo document: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if cmd == "mcp":
        _require(MCP)
        _run(MCP, rest)
        return 0

    if cmd == "deliver-study":
        import argparse
        import json
        from pathlib import Path
        from .deliver_study import deliver_study

        parser = argparse.ArgumentParser(prog="askovo deliver-study",
                                         description="Single-call study brief packer with citation closure check")
        parser.add_argument("--input", required=True, help="JSON file with study_id, title, signals, citations, findings")
        parser.add_argument("--out-dir", default="")
        opts = parser.parse_args(rest)
        data = json.loads(Path(opts.input).read_text(encoding="utf-8"))
        res = deliver_study(
            study_id=str(data.get("study_id") or ""),
            title=str(data.get("title") or ""),
            signals=data.get("signals") or (),
            citations=data.get("citations") or (),
            findings=data.get("findings") or (),
            out_dir=Path(opts.out_dir) if opts.out_dir else None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("status") == "PASS" else 1

    from askovo.commands.main import main as commands_main

    return int(commands_main([cmd, *rest]))


if __name__ == "__main__":
    raise SystemExit(main())
