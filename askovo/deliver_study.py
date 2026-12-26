"""Single-call read-only study delivery packer (`askovo deliver-study`).

Bundles ingest summary, signal counts, citation-integrity checks, and a compact
brief markdown artifact in one call without mutating remote sources.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


def deliver_study(
    *,
    study_id: str,
    title: str,
    signals: Sequence[Mapping[str, Any]],
    citations: Sequence[str],
    findings: Sequence[Mapping[str, Any]],
    out_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate citations against registered signals and optionally write brief."""
    signal_ids = {str(s.get("id") or "") for s in signals if s.get("id")}
    missing_citations: List[str] = []
    for f in findings:
        for ref in f.get("evidence_refs") or ():
            if str(ref) not in signal_ids and str(ref) not in citations:
                missing_citations.append(str(ref))
    missing_citations = sorted(set(missing_citations))

    lines = [
        f"# {title}",
        "",
        f"- Study ID: `{study_id}`",
        f"- Signals: {len(signals)}",
        f"- Verified citations: {len(citations)}",
        f"- Findings: {len(findings)}",
        "",
        "## Findings",
    ]
    for idx, f in enumerate(findings, start=1):
        refs = ", ".join(str(r) for r in (f.get("evidence_refs") or ()))
        lines.append(f"{idx}. {f.get('statement', '')} ({refs or 'no refs'})")
    if missing_citations:
        lines.extend(["", "## Citation Gaps", *[f"- `{m}`" for m in missing_citations]])
    brief_md = "\n".join(lines) + "\n"

    summary: Dict[str, Any] = {
        "study_id": study_id,
        "title": title,
        "signals_count": len(signals),
        "citations_count": len(citations),
        "findings_count": len(findings),
        "missing_citations": missing_citations,
        "formal_ready": not missing_citations,
        "status": "PASS" if not missing_citations else "FAIL",
        "brief_markdown": brief_md,
        "boundary": "Checks internal reference closure only; missing citations block formal delivery. Does not verify external URLs.",
    }
    if out_dir is not None:
        dest = Path(out_dir)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "brief.md").write_text(brief_md, encoding="utf-8")
        (dest / "delivery-summary.json").write_text(
            json.dumps({k: v for k, v in summary.items() if k != "brief_markdown"}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        summary["out_dir"] = str(dest)
    return summary
