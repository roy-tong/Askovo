"""Askovo package module: ``askovo.analysis.boundary``."""
from __future__ import annotations

from typing import Any
from pathlib import Path
from datetime import datetime
import json


BOUNDARY_STOPWORDS = set(
    "the a an and or of to for in on with by is are be as at from that this it its "
    "we you they i our your their will shall should can may need needs want wants "
    "的 了 和 与 或 在 对 从 被 把 是 有 要 会 能 并 等 以及 一个 我们 你们".split()
)


def _boundary_items(path: Path) -> list[tuple[str, str]]:
    """Parse a doc into traceable items: (ref 'file:line', text)."""
    items: list[tuple[str, str]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            items.append((f"{path.name}:{lineno}", line.lstrip("# ").strip()))
            continue
        if len(line) > 2 and line[0] in "-*•" or (line[:2].rstrip(".").isdigit() and "." in line[:4]):
            items.append((f"{path.name}:{lineno}", line.lstrip("-*•0123456789. ").strip()))
            continue
        # prose: split sentences (zh + en)
        buf = ""
        for char in line:
            buf += char
            if char in "。．.!?；;":
                sentence = buf.strip()
                if len(sentence) >= 12:
                    items.append((f"{path.name}:{lineno}", sentence))
                buf = ""
        tail = buf.strip()
        if len(tail) >= 12:
            items.append((f"{path.name}:{lineno}", tail))
    return items


def _boundary_tokens(text: str) -> set[str]:
    """Normalized content tokens; zh chars pass through, en words lowercased."""
    tokens: set[str] = set()
    current = ""
    for char in text:
        if "\u4e00" <= char <= "\u9fff":
            if current:
                word = current.lower()
                if len(word) > 1 and word not in BOUNDARY_STOPWORDS:
                    tokens.add(word)
                current = ""
            tokens.add(char)
        elif char.isalnum():
            current += char
        else:
            if current:
                word = current.lower()
                if len(word) > 1 and word not in BOUNDARY_STOPWORDS:
                    tokens.add(word)
                current = ""
    if current:
        word = current.lower()
        if len(word) > 1 and word not in BOUNDARY_STOPWORDS:
            tokens.add(word)
    return tokens


def boundary_audit(
    requirements_path: Path,
    output_path: Path,
    match_threshold: float = 0.30,
    inflate_ratio: float = 3.0,
    inflate_new_tokens: int = 12,
) -> dict[str, Any]:
    """Deterministic lexical boundary audit: Added / Missing / Inflated.

    Heuristic by design: it flags candidate deviations for human review; it does
    not understand semantics and never claims a deviation is an error.
    """
    req_items = _boundary_items(Path(requirements_path))
    out_items = _boundary_items(Path(output_path))
    req_tokens = [(ref, text, _boundary_tokens(text)) for ref, text in req_items]
    out_tokens = [(ref, text, _boundary_tokens(text)) for ref, text in out_items]

    def best_match(item: tuple[str, str, set], others: list[tuple[str, str, set]]):
        best = (0.0, None)
        for other in others:
            union = item[2] | other[2]
            score = (len(item[2] & other[2]) / len(union)) if union else 0.0
            if score > best[0]:
                best = (score, other)
        return best

    added, missing, inflated = [], [], []
    matched_out_refs = set()
    for ref, text, tokens in out_tokens:
        score, match = best_match((ref, text, tokens), req_tokens)
        if score < match_threshold and len(tokens) >= 3:
            added.append({"ref": ref, "excerpt": text[:120], "closest": (match[0] if match else ""), "score": round(score, 2)})
        elif match is not None:
            matched_out_refs.add(ref)
            req_len = max(1, len(match[2]))
            ratio = len(tokens) / req_len
            new_tokens = len(tokens - match[2])
            if ratio >= inflate_ratio and new_tokens >= inflate_new_tokens:
                inflated.append({
                    "ref": ref, "excerpt": text[:120], "against": match[0],
                    "against_excerpt": match[1][:80], "ratio": round(ratio, 1), "new_tokens": new_tokens,
                })
    matched_req_refs = set()
    for ref, text, tokens in req_tokens:
        score, match = best_match((ref, text, tokens), out_tokens)
        if score < match_threshold and len(tokens) >= 3:
            missing.append({"ref": ref, "excerpt": text[:120], "closest": (match[0] if match else ""), "score": round(score, 2)})
        elif match is not None:
            matched_req_refs.add(match[0])

    return {
        "requirements": {"path": str(requirements_path), "items": len(req_items)},
        "output": {"path": str(output_path), "items": len(out_items)},
        "added": added,
        "missing": missing,
        "inflated": inflated,
        "matched": len(matched_out_refs & matched_req_refs),
        "thresholds": {"match": match_threshold, "inflate_ratio": inflate_ratio, "inflate_new_tokens": inflate_new_tokens},
        "boundary": ("词法启发式对照：三条清单是候选偏差，不是错误判定；语义判断（是否真属未讨论添加/缺失/膨胀）"
                     "由人工复核负责。阈值可在命令行覆盖。"),
    }


def boundary_report(result: dict[str, Any]) -> str:
    lines = [
        "# 边界审计：需求 ↔ AI 产出对照（候选清单）",
        "",
        f"> 需求侧 {result['requirements']['items']} 项 / 产出侧 {result['output']['items']} 项，词法匹配 {result['matched']} 对。",
        f"> {result['boundary']}",
        "",
    ]
    for key, label in (("added", "Added｜产出有、需求未讨论（候选越界添加）"),
                       ("missing", "Missing｜需求有、产出未见（候选遗漏）"),
                       ("inflated", "Inflated｜有对应但显著膨胀（候选范围膨胀）")):
        rows = result[key]
        lines += [f"## {label}（{len(rows)}）", ""]
        if not rows:
            lines += ["（无）", ""]
            continue
        if key == "inflated":
            for row in rows:
                lines.append(f"- `{row['ref']}` {row['excerpt']}")
                lines.append(f"  - 对照 `{row['against']}`（{row['against_excerpt']}…）：{row['ratio']}×，新增实词 {row['new_tokens']} 个")
        else:
            for row in rows:
                hint = f"（最近对照 `{row['closest']}`，重合 {row['score']}）" if row["closest"] else ""
                lines.append(f"- `{row['ref']}` {row['excerpt']} {hint}")
        lines.append("")
    return "\n".join(lines)


def cost_log(study_dir: Path, *, task: str, minutes: int, baseline_minutes, note: str = "") -> dict[str, Any]:
    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes <= 0:
        raise ValueError("minutes must be a positive integer")
    if baseline_minutes is not None and (isinstance(baseline_minutes, bool) or not isinstance(baseline_minutes, int) or baseline_minutes <= 0):
        raise ValueError("baseline_minutes must be a positive integer when provided")
    if not str(task or "").strip():
        raise ValueError("task cannot be empty")
    path = Path(study_dir) / "02-data" / "verify-log.jsonl"
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "task": task,
        "minutes": minutes,
        "baseline_minutes": baseline_minutes,
        "note": note or "",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def cost_report(study_dir: Path) -> dict[str, Any]:
    path = Path(study_dir) / "02-data" / "verify-log.jsonl"
    rows = []
    if path.is_file():
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    total = sum(r["minutes"] for r in rows)
    baseline_rows = [r for r in rows if r.get("baseline_minutes")]
    baseline_total = sum(r["baseline_minutes"] for r in baseline_rows)
    actual_of_baseline = sum(r["minutes"] for r in baseline_rows)
    ratio = round(baseline_total / actual_of_baseline, 2) if actual_of_baseline else None
    return {
        "tasks": len(rows),
        "total_minutes": total,
        "tasks_with_baseline": len(baseline_rows),
        "baseline_minutes": baseline_total,
        "actual_minutes_on_baseline_tasks": actual_of_baseline,
        "baseline_to_actual_ratio": ratio,
        "rows": rows,
        "boundary": ("算术汇总，不是效率证明：基线是同任务自报的无工具口径，样本量与可比性由人工判断；"
                     "ratio 只在提供基线的任务上计算。"),
    }
