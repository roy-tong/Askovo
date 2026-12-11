"""Askovo package module: ``askovo.commands.stage_cmds``."""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import subprocess
import sys

from askovo.core.compat import ensure_scripts_on_path
ensure_scripts_on_path()
import diary_study  # noqa: E402
import landing_deployment  # noqa: E402
import landing_experiment  # noqa: E402
import prototype_experiment  # noqa: E402
import survey_experiment  # noqa: E402

from askovo.audit.models import ASKOVO_VERSION
from askovo.core.paths import HERE


STAGES_DIR = HERE / "stages"


STAGE_COMMANDS = (
    "import-feedback-export",
    "label-feedback",
    "build-primary-dataset",
    "build-month-balanced-dataset",
    "extract-candidate-signals",
    "export-metadata-detail",
    "audit-workbook",
)


def command_stage(args: argparse.Namespace) -> int:
    stage = str(args.stage_name).replace("_", "-")
    if stage not in STAGE_COMMANDS:
        print(
            json.dumps(
                {"status": "error", "unknown_stage": stage, "known_stages": list(STAGE_COMMANDS)},
                ensure_ascii=False,
            )
        )
        return 2
    script = STAGES_DIR / f"{stage.replace('-', '_')}.py"
    if not script.exists():
        print(json.dumps({"status": "error", "missing_script": str(script)}), ensure_ascii=False)
        return 2
    return _run_stage_script([sys.executable, str(script)] + list(args.stage_args), None)


def _run_stage_script(argv: list, cwd) -> int:
    """Run a stages/ script, re-emitting its output through print/stderr.

    Capturing matters under MCP: the server redirects Python-level stdout,
    so a child writing straight to fd 1 would corrupt the JSON-RPC stream.
    """
    completed = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    if completed.stdout:
        print(completed.stdout.rstrip())
    if completed.stderr:
        print(completed.stderr.rstrip(), file=sys.stderr)
    return int(completed.returncode)


def _run_stage_project(
    script_name: str, project_dir: Path, passthrough: list, defaults: dict
) -> int:
    """Forward to a stages/ script with project-relative defaults (thin shell).

    First-class wiring for ``askovo label/build <dir>``: the analysis project
    dir maps to ``data/raw -> data/processed`` paths plus a
    ``config/taxonomy.json`` default; any flag the caller passed explicitly
    wins over the default. Relative paths in extra args resolve against the
    project dir (the child runs with ``cwd=project_dir``).
    """
    if not project_dir.is_dir():
        print(f"analysis project directory not found: {project_dir}", file=sys.stderr)
        return 2
    script = STAGES_DIR / script_name
    if not script.exists():
        print(json.dumps({"status": "error", "missing_script": str(script)}), ensure_ascii=False)
        return 2
    provided = set()
    for token in passthrough:
        if token.startswith("--"):
            provided.add(token.split("=", 1)[0])
    if "--taxonomy" not in provided and not (project_dir / "config" / "taxonomy.json").is_file():
        print(
            f"missing {project_dir / 'config' / 'taxonomy.json'}; adapt "
            "scripts/stages/taxonomy.example.json into config/taxonomy.json for this project first",
            file=sys.stderr,
        )
        return 2
    argv = [sys.executable, str(script)]
    for flag, value in defaults.items():
        if flag not in provided:
            argv += [flag, value]
    argv += list(passthrough)
    return _run_stage_script(argv, str(project_dir))


def command_label(args: argparse.Namespace) -> int:
    project_dir = Path(args.project_dir).resolve()
    defaults = {
        "--taxonomy": str(project_dir / "config" / "taxonomy.json"),
        "--raw-dir": str(project_dir / "data" / "raw"),
        "--out": str(project_dir / "data" / "processed" / "feedback_labeled.jsonl.gz"),
        "--summary": str(project_dir / "data" / "processed" / "label_summary.json"),
    }
    return _run_stage_project("label_feedback.py", project_dir, list(args.stage_args), defaults)


def command_build(args: argparse.Namespace) -> int:
    project_dir = Path(args.project_dir).resolve()
    defaults = {
        "--taxonomy": str(project_dir / "config" / "taxonomy.json"),
        "--raw-dir": str(project_dir / "data" / "raw"),
        "--out": str(project_dir / "data" / "processed" / "feedback_primary.jsonl.gz"),
        "--summary": str(project_dir / "data" / "processed" / "primary_summary.json"),
    }
    return _run_stage_project("build_primary_dataset.py", project_dir, list(args.stage_args), defaults)


def command_prototype(args: argparse.Namespace) -> int:
    try:
        if args.prototype_action == "create":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            result = prototype_experiment.create(spec, Path(args.out))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.prototype_action == "import":
            rows = prototype_experiment.load_observations(Path(args.file))
            result = prototype_experiment.import_observations(
                Path(args.dir), rows, imported_by=args.by)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.prototype_action == "status":
            print(json.dumps(prototype_experiment.status(Path(args.dir)),
                             ensure_ascii=False, indent=2))
            return 0
        if args.prototype_action == "export":
            document = prototype_experiment.export_experiment(Path(args.dir), ASKOVO_VERSION)
            out = prototype_experiment.write_shared_export(document, Path(args.out))
            print(json.dumps({"status": "exported", "schema": document["schema"],
                              "observations": len(document["observations"]),
                              "outcome": document["outcome"]["status"],
                              "path": str(out)}, ensure_ascii=False, indent=2))
            return 0
        raise ValueError("unknown prototype action")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)[:500]}, ensure_ascii=False))
        return 1


def command_diary(args: argparse.Namespace) -> int:
    try:
        if args.diary_action == "create":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            result = diary_study.create(spec, Path(args.out))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.diary_action == "import":
            rows = diary_study.load_entries(Path(args.file))
            result = diary_study.import_entries(Path(args.dir), rows, imported_by=args.by)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.diary_action == "status":
            print(json.dumps(diary_study.status(Path(args.dir), now=args.at),
                             ensure_ascii=False, indent=2))
            return 0
        if args.diary_action == "export":
            out = diary_study.write_aggregate(Path(args.dir), Path(args.out))
            print(json.dumps({"status": "exported", "schema": diary_study.EXPORT_SCHEMA,
                              "path": str(out)}, ensure_ascii=False, indent=2))
            return 0
        raise ValueError("unknown diary action")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)[:500]}, ensure_ascii=False))
        return 1


def command_experiment(args: argparse.Namespace) -> int:
    if getattr(args, "experiment_kind", "landing") == "prototype":
        return command_prototype(args)
    if getattr(args, "experiment_kind", "landing") == "diary":
        return command_diary(args)
    try:
        if args.landing_action == "create":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            result = landing_experiment.create(spec, Path(args.out))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.landing_action == "status":
            print(json.dumps(landing_experiment.status(Path(args.dir)),
                             ensure_ascii=False, indent=2))
            return 0
        if args.landing_action == "export":
            export_spec = json.loads(Path(args.design).read_text(encoding="utf-8"))
            document = landing_experiment.export_experiment(
                Path(args.dir), export_spec, ASKOVO_VERSION)
            out = landing_experiment.write_shared_export(document, Path(args.out))
            print(json.dumps({"status": "exported", "schema": document["schema"],
                              "observations": len(document["observations"]),
                              "outcome": document["outcome"]["status"],
                              "path": str(out)}, ensure_ascii=False, indent=2))
            return 0
        if args.landing_action == "deploy":
            adapter = json.loads(Path(args.adapter).read_text(encoding="utf-8"))
            document = landing_deployment.deploy(
                adapter, Path(args.dir), process_runner=landing_deployment.run_process)
            out = landing_deployment.write_new(document, Path(args.out))
            print(json.dumps({"status": document["status"], "url": document["url"],
                              "external_deployment_executed": document["external_deployment_executed"],
                              "path": str(out)}, ensure_ascii=False, indent=2))
            if document["status"] == "DEPLOYMENT_VERIFIED":
                return 0
            if document["status"] == "DEPLOYMENT_REPORTED" and not document["verification_requested"]:
                return 0
            return 1
        if args.landing_action == "serve":
            server = landing_experiment.create_server(
                Path(args.dir), host=args.host, port=args.port)
            print(json.dumps({"status": "serving", "experiment_id": server.spec["experiment_id"],
                              "url": "http://%s:%d/" % (args.host, server.server_port),
                              "network": "loopback_only"}, ensure_ascii=False), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        raise ValueError("unknown landing action")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)[:500]},
                         ensure_ascii=False))
        return 1


def command_survey(args: argparse.Namespace) -> int:
    try:
        if args.survey_action == "create":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            result = survey_experiment.create(spec, Path(args.out))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.survey_action == "status":
            print(json.dumps(survey_experiment.status(Path(args.dir)),
                             ensure_ascii=False, indent=2))
            return 0
        if args.survey_action == "export-candidates":
            out = survey_experiment.write_candidates(Path(args.dir), Path(args.out))
            print(json.dumps({"status": "exported", "path": str(out)},
                             ensure_ascii=False, indent=2))
            return 0
        if args.survey_action == "serve":
            server = survey_experiment.create_server(
                Path(args.dir), host=args.host, port=args.port)
            print(json.dumps({"status": "serving", "survey_id": server.spec["survey_id"],
                              "url": "http://%s:%d/" % (args.host, server.server_port),
                              "network": "loopback_only"}, ensure_ascii=False), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        raise ValueError("unknown survey action")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)[:500]}, ensure_ascii=False))
        return 1
