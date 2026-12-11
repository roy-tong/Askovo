"""Askovo package module: ``askovo.collection.field_notes``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
import json

from askovo.core.catalog import platform_index
from askovo.core.paths import FIELD_NOTES_PATH, REPO_ROOT, SKILL_ROOT, load_json


FIELD_NOTE_REQUIRED = (
    "id", "platform", "channel", "restriction", "symptom", "solution",
    "artifact", "verification", "cdp",
)


def _registry_artifact_path(artifact: Any) -> Path:
    """Resolve a registry artifact path in both checkout and installed runtime.

    Registry entries use repo-relative paths (`skills/askovo/...`) because the
    skill folder is what ships. A wheel installs that folder as
    `askovo/runtime/`, so `REPO_ROOT / artifact` does not exist there; the
    prefix maps onto ``SKILL_ROOT`` instead of failing the doctor.
    """
    raw = Path(str(artifact))
    if raw.is_absolute():
        return raw
    candidate = REPO_ROOT / raw
    if candidate.exists():
        return candidate
    parts = raw.parts
    if len(parts) >= 3 and parts[0] == "skills" and parts[1] == "askovo":
        mapped = SKILL_ROOT.joinpath(*parts[2:])
        if mapped.exists():
            return mapped
    return candidate


def field_notes_catalog() -> dict[str, Any]:
    data = load_json(FIELD_NOTES_PATH)
    if not isinstance(data, dict) or not isinstance(data.get("notes"), list):
        raise ValueError(f"invalid platform field notes: {FIELD_NOTES_PATH}")
    return data


def field_note_problems() -> list[str]:
    """Structural problems in the field-notes registry (empty means consistent).

    Checks the parts that would silently rot: required fields, unique ids,
    verification status from the legend, artifact paths that exist, helper
    references that resolve, and — for catalog platforms — a ``cdp`` flag that
    matches the platform catalog. A note may describe a source type that is not
    a catalog platform (``source_types``) or cross-platform practice (``*``);
    neither may claim a catalog route.
    """
    problems: list[str] = []
    try:
        data = field_notes_catalog()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return [str(exc)]
    catalog_ids = set(platform_index())
    source_types = data.get("source_types") or {}
    legend = set((data.get("verification_legend") or {}).keys())
    if not isinstance(source_types, dict):
        problems.append("source_types must be an object")
        source_types = {}
    allowed = catalog_ids | set(source_types) | {"*"}
    seen: set[str] = set()
    for index, note in enumerate(data["notes"]):
        if not isinstance(note, dict):
            problems.append(f"note[{index}] is not an object")
            continue
        missing = [key for key in FIELD_NOTE_REQUIRED if note.get(key) in (None, "", [])]
        if missing:
            problems.append(f"note[{index}] missing {', '.join(missing)}")
            continue
        note_id = str(note["id"])
        if note_id in seen:
            problems.append(f"duplicate note id: {note_id}")
        seen.add(note_id)
        platform = str(note["platform"])
        if platform not in allowed:
            problems.append(f"{note_id}: platform {platform!r} is neither a catalog platform, a source type, nor '*'")
        verification = note.get("verification")
        if not isinstance(verification, dict):
            problems.append(f"{note_id}: verification must be an object")
        else:
            status = str(verification.get("status") or "")
            if legend and status not in legend:
                problems.append(f"{note_id}: verification status {status!r} not in the legend")
            if not verification.get("date"):
                problems.append(f"{note_id}: verification.date is required")
        artifact = _registry_artifact_path(note["artifact"])
        if not artifact.is_file():
            problems.append(f"{note_id}: artifact not found: {note['artifact']}")
        helper_problem = _resolve_helper_problem(note_id, note.get("helper"))
        if helper_problem:
            problems.append(helper_problem)
        if platform in catalog_ids:
            entry = platform_index()[platform]
            if bool(note.get("cdp")) != bool(entry.get("cdp")):
                problems.append(
                    f"{note_id}: cdp={bool(note.get('cdp'))} disagrees with the platform catalog "
                    f"({platform} cdp={bool(entry.get('cdp'))})"
                )
    return problems


def field_notes_index() -> dict[str, list[dict[str, Any]]]:
    """Notes grouped by platform; ``*`` holds cross-platform practice."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for note in field_notes_catalog()["notes"]:
        if not isinstance(note, dict):
            continue
        grouped.setdefault(str(note.get("platform") or "*"), []).append(note)
    return grouped


def field_notes_for(platforms: list[str] | tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    """Field notes for the given platforms plus the cross-platform practice.

    ``None`` returns every note. Cross-platform notes lead: they apply to any
    CDP run and are the ones a planner most often needs before a channel.
    """
    grouped = field_notes_index()
    wanted = list(platforms or [])
    if not wanted:
        return [note for notes in grouped.values() for note in notes]
    selected = list(grouped.get("*", []))
    for platform in wanted:
        for note in grouped.get(platform, []):
            if note not in selected:
                selected.append(note)
    return selected


def field_notes_markdown(notes: list[dict[str, Any]] | None = None,
                         platform: str | None = None) -> str:
    """Render field notes as the human-facing restriction/solution table."""
    selected = field_notes_for([platform] if platform else None) if notes is None else notes
    title = "# Askovo 平台实战笔记"
    if platform:
        title += f"：{platform}"
    lines = [
        title,
        "",
        "> 记录的是**实战限制与解法**，不是访问许可：能否采集仍由平台目录、study scope 与"
        "Design gate 决定（见 `askovo platforms` / `docs/connectors.md`）。",
        "",
        "| 平台 | 通道 | 限制 | 解法 | 验证 | 产物 |",
        "|---|---|---|---|---|---|",
    ]
    for note in selected:
        verification = note.get("verification") or {}
        lines.append(
            f"| `{note.get('platform')}` | {note.get('channel')} | "
            f"{note.get('restriction')} | {note.get('solution')} | "
            f"{verification.get('status', '')}（{verification.get('date', '')}） | "
            f"`{note.get('artifact')}` |"
        )
    lines.extend([
        "",
        "## 怎么用",
        "",
        "- 规划前：`askovo platforms \"<需求>\" --field-notes` 看推荐平台的已知坑；",
        "- 采集时：限制命中先按「解法」走；挑战页只被动等待或人工完成，不绕过；",
        "- 收尾时：新的限制/解法补进 `skills/askovo/assets/platform-field-notes.json`"
        "（`askovo doctor` 会校验必填字段、产物路径与 cdp 一致性）。",
        "",
    ])
    return "\n".join(lines)


def _resolve_helper_problem(note_id: str, helper: Any) -> str | None:
    """Validate a ``connectors.<module>.<attr>`` reference, or return None."""
    if not helper:
        return None
    module_name, _, attr = str(helper).rpartition(".")
    module_path = SKILL_ROOT / "scripts" / (module_name.replace(".", "/") + ".py")
    if not module_name or not module_path.is_file():
        return f"{note_id}: helper module not found: {helper}"
    if attr:
        source = module_path.read_text(encoding="utf-8")
        if (
            f"def {attr}(" not in source
            and f"class {attr}(" not in source
            and f"class {attr}:" not in source
        ):
            return f"{note_id}: helper {attr!r} not defined in {module_name}"
    return None
