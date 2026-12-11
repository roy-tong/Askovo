# Source fragment 11 of sure_engine.py; executed by the facade.
from __future__ import annotations

def cli_economics(args: Any) -> int:
    """Project the business node's unit economics; arithmetic only, never proof."""
    try:
        study_dir = Path(args.study_dir).resolve()
        reasoning = load_product_reasoning(study_dir)
        if reasoning is None:
            raise ValueError(
                f"missing {study_dir / '04-findings/product-reasoning.json'}; run askovo chain first"
            )
        study = load_json(study_dir / "study.json") if (study_dir / "study.json").is_file() else {}
        title = str(study.get("title") or "产品推理链") if isinstance(study, dict) else "产品推理链"
        markdown, stats = unit_economics_report(reasoning, title)
        report = study_dir / "06-report" / "unit-economics.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(markdown, encoding="utf-8")
        result = {
            "status": "rendered",
            "chain_file": str(study_dir / "04-findings/product-reasoning.json"),
            "report": str(report),
            "chains": stats["chains"],
            "validation": {
                "status": "insufficient",
                "mismatch_count": 0,
                "mismatches": [],
            },
            "boundary": (
                "算术投影，不构成商业证明；null 表示未知；来源缺口需补证后重算；"
                "声明值与计算值不一致只报告，不替用户改数"
            ),
        }
        statuses = [str(chain.get("validation_status") or "insufficient") for chain in stats["chains"]]
        mismatches: list[dict[str, Any]] = []
        for chain in stats["chains"]:
            for mismatch in chain.get("mismatches") or []:
                mismatches.append({"chain": chain.get("id"), **mismatch})
        if any(status == "mismatch" for status in statuses):
            result["validation"]["status"] = "mismatch"
        elif any(status == "ok" for status in statuses):
            result["validation"]["status"] = "ok"
        result["validation"]["mismatches"] = mismatches
        result["validation"]["mismatch_count"] = len(mismatches)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
def cli_psm(args: Any) -> int:
    """Van Westendorp PSM projection from a four-question CSV export."""
    csv_path = Path(args.input)
    if not csv_path.is_file():
        print(f"PSM input not found: {csv_path}", file=sys.stderr)
        return 2
    try:
        study_dir = Path(args.study_dir).resolve()
        try:
            study_meta = load_json(study_dir / "study.json")
        except (OSError, json.JSONDecodeError):
            study_meta = None
        study_ref = str(study_meta.get("study_id") or "") if isinstance(study_meta, dict) else ""
        currency = str(getattr(args, "currency", "") or "未注明币种")
        markdown, stats = psm_report(csv_path, currency, study_ref)
        report = study_dir / "06-report" / "pricing-psm.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(markdown, encoding="utf-8")
        result = {
            "status": "rendered",
            "report": str(report),
            "valid_rows": stats["valid_rows"],
            "rejected_rows": stats["rejected_rows"],
            "intersections": stats.get("intersections"),
            "boundary": "陈述意向投影，不是付费行为证据；不能直接 validated 商业节点",
        }
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    points = result.get("intersections") or {}
    computable = [key for key in ("pmc", "opp", "idp", "pme") if points.get(key) is not None]
    if result["valid_rows"] < 2 or not computable:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        print("insufficient valid rows or no computable intersection; check the CSV and sample design", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
def _reasoning_file(study_dir: Path) -> Path:
    return Path(study_dir) / "04-findings" / "product-reasoning.json"
def _select_reasoning_chain(reasoning: dict[str, Any], selector: str) -> dict[str, Any]:
    """Resolve a chain by id or 1-based position; never guess near-misses."""
    chains = reasoning.get("chains")
    if not isinstance(chains, list) or not chains:
        raise ValueError("product-reasoning.json 没有 chains；先运行 `askovo chain STUDY` 生成七节点链")
    text = str(selector or "").strip()
    if not text:
        chain = chains[0]
        if not isinstance(chain, dict):
            raise ValueError("chains[1] 不是对象；先修复 04-findings/product-reasoning.json")
        return chain
    for chain in chains:
        if isinstance(chain, dict) and str(chain.get("id") or "") == text:
            return chain
    if text.isdigit() and 1 <= int(text) <= len(chains):
        chain = chains[int(text) - 1]
        if isinstance(chain, dict):
            return chain
    available = "、".join(
        f"{chain.get('id') or '<无 id>'}（序号 {index}）"
        for index, chain in enumerate(chains, start=1)
        if isinstance(chain, dict)
    )
    raise ValueError(f"未找到推理链 {selector!r}；可用：{available}")
def _reasoning_node(chain: dict[str, Any], node_name: str) -> tuple[str, dict[str, Any]]:
    """Return an editable node object; create a hypothesis stub only for a known node name."""
    name = str(node_name or "").strip()
    if name not in REASONING_NODES:
        raise ValueError(f"未知节点 {node_name!r}；可用节点：{', '.join(REASONING_NODES)}")
    nodes = chain.get("nodes")
    if nodes is None:
        nodes = {}
        chain["nodes"] = nodes
    if not isinstance(nodes, dict):
        raise ValueError(f"{chain.get('id') or 'chain'}.nodes 必须是对象；先修复 product-reasoning.json")
    node = nodes.get(name)
    if node is None:
        node = {
            "statement": "",
            "rationale": "",
            "status": "hypothesis",
            "evidence_ids": [],
            "assumptions": [],
        }
        nodes[name] = node
    elif not isinstance(node, dict):
        raise ValueError(f"{chain.get('id') or 'chain'}.nodes.{name} 必须是对象；先修复 product-reasoning.json")
    if not isinstance(node.get("evidence_ids"), list):
        node["evidence_ids"] = []
    return name, node
def _evidence_records_by_id(study_dir: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for record in _read_jsonl_rows(Path(study_dir) / "02-data" / "evidence.jsonl"):
        if record.get("retracted"):
            continue
        record_id = str(record.get("record_id") or "").strip()
        if record_id and record_id not in records:
            records[record_id] = record
    return records
def _next_change_log_id(changes: list[Any]) -> str:
    used = {str(entry.get("id")) for entry in changes if isinstance(entry, dict)}
    index = len(changes) + 1
    while f"CHG{index:02d}" in used:
        index += 1
    return f"CHG{index:02d}"
def _save_product_reasoning(study_dir: Path, reasoning: dict[str, Any]) -> Path:
    path = _reasoning_file(study_dir)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps(reasoning, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
    return path
def _append_chain_change(
    chain: dict[str, Any],
    chain_id: str,
    node_name: str,
    changed_fields: list[str],
    previous: dict[str, Any],
    reason_evidence_ids: Iterable[str],
    note: str,
) -> dict[str, Any]:
    changes = chain.get("change_log")
    if changes is None:
        changes = []
        chain["change_log"] = changes
    if not isinstance(changes, list):
        raise ValueError(f"{chain_id}.change_log 必须是数组；先修复 product-reasoning.json")
    entry = {
        "id": _next_change_log_id(changes),
        "base_version": f"chain-v{len(changes)}",
        "new_version": f"chain-v{len(changes) + 1}",
        "reason_evidence_ids": sorted({str(value).strip() for value in reason_evidence_ids if str(value).strip()}),
        "affected_refs": [f"{chain_id}.{node_name}"],
        "impact": f"编辑 {node_name}：{', '.join(changed_fields)}",
        "decision": note,
        "owner": "askovo chain-node",
        "decided_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "projection_sync": "pending",
        "previous": previous,
    }
    changes.append(entry)
    return entry
def _chain_node_payload(
    study_dir: Path,
    chain: dict[str, Any],
    node_name: str,
    node: dict[str, Any],
    *,
    status: str,
    changed_fields: list[str],
    previous: dict[str, Any],
    entry: dict[str, Any] | None,
    message: str,
) -> dict[str, Any]:
    chain_id = str(chain.get("id") or "").strip()
    records = _evidence_records_by_id(study_dir)
    evidence_ids = [str(value) for value in node.get("evidence_ids") or [] if str(value).strip()]
    levels = {
        value: str(records[value].get("evidence_level") or "")
        for value in evidence_ids if value in records
    }
    if status == "updated":
        next_step = (
            f"运行 `askovo check {study_dir} --stage full` 重新审计（本次改动涉及 {chain_id}.{node_name}）；"
            "审计通过后再重跑 `askovo deliver STUDY --kind ...` 同步交付物。"
            "本次编辑只改机器真值，不是审计通过，也不代表证据已复核。"
        )
    elif status == "unchanged":
        next_step = "文件未变化，无需重跑 check/deliver；要查看当前审计状态可运行 `askovo check STUDY --stage full`。"
    else:
        next_step = f"只读操作，未写文件；如需查看审计状态，运行 `askovo check {study_dir} --stage full`。"
    result = {
        "status": status,
        "chain": chain_id,
        "chain_status": chain.get("status"),
        "node": node_name,
        "node_status": node.get("status"),
        "changed_fields": changed_fields,
        "previous": previous,
        "evidence_ids": evidence_ids,
        "evidence_levels": levels,
        "change_log_id": entry.get("id") if entry else None,
        "affected_refs": list(entry.get("affected_refs") or []) if entry else [],
        "chain_file": str(_reasoning_file(study_dir)),
        "audit_status": "not_run",
        "message": message,
        "next_step": next_step,
    }
    return result
CHAIN_NODE_FIELD_TYPES = {
    "current_substitute": str, "friction_cost": str, "consequence": str,
    "desired_outcome": str, "measure": str, "capability": str, "form": str, "scope": str,
    "assumptions": list, "constraints": list, "alternatives_considered": list,
    "acceptance_conditions": list, "non_goals": list, "acceptance_criteria": list,
    "market_definition": str, "geographies": list, "time_window": str,
    "included_markets": list, "excluded_markets": list, "target_segment": str,
    "segments": list, "payer": str, "positioning": str,
    "competitive_alternatives": list, "pricing_hypothesis": dict,
    "cost_drivers": list, "success_metrics": list, "revenue_model": dict,
    "gate": dict, "resource_commitment": str, "revisit_trigger": str,
}
CHAIN_FIELD_TYPES = {
    "title": str, "context_key": str, "demand_judgment_id": str,
    "next_test": dict, "counter_evidence_ids": list, "gaps": list,
    "alternative_explanations": list, "human_review": dict,
}
def cli_chain_node(args: Any) -> int:
    """Edit one node of the canonical chain; writes truth + change_log, never audits."""
    try:
        study_dir = Path(args.study_dir).resolve()
        reasoning = load_product_reasoning(study_dir)
        if reasoning is None:
            raise ValueError(
                "找不到 04-findings/product-reasoning.json；先运行 `askovo chain STUDY` 生成七节点链"
            )
        chain = _select_reasoning_chain(reasoning, getattr(args, "chain", ""))
        action = str(getattr(args, "chain_node_action", "") or "")
        node_name = str(getattr(args, "node", "") or "").strip()
        if action == "show":
            if node_name:
                name, node = _reasoning_node(chain, node_name)
                result = _chain_node_payload(
                    study_dir, chain, name, node,
                    status="shown", changed_fields=[], previous={}, entry=None,
                    message="只读查看；未写文件，也未运行审计。",
                )
                result["node_payload"] = node
            else:
                nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
                result = {
                    "status": "shown",
                    "chain": str(chain.get("id") or ""),
                    "chain_status": chain.get("status"),
                    "chain_title": chain.get("title"),
                    "nodes": {
                        name: (nodes.get(name) if isinstance(nodes.get(name), dict) else None)
                        for name in REASONING_NODES
                    },
                    "chain_file": str(_reasoning_file(study_dir)),
                    "audit_status": "not_run",
                    "message": "只读查看；未写文件，也未运行审计。",
                    "next_step": f"运行 `askovo check {study_dir} --stage full` 查看当前证据与门禁状态。",
                }
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        chain_id = str(chain.get("id") or "").strip()
        if not chain_id:
            raise ValueError("该链缺少 id；change_log.affected_refs 需要 CHAIN.node，先补 id 再编辑")
        if not node_name:
            raise ValueError("该动作需要 --node；可用节点：" + ", ".join(REASONING_NODES))
        name, node = _reasoning_node(chain, node_name)

        if action == "set":
            updates: dict[str, str] = {}
            for field_name in ("statement", "rationale", "status"):
                raw = getattr(args, field_name, None)
                if raw is None:
                    continue
                value = str(raw).strip()
                if field_name == "status":
                    if value not in CHAIN_NODE_STATUSES:
                        raise ValueError(
                            f"未知节点状态 {value!r}；可用：{', '.join(CHAIN_NODE_STATUSES)}"
                        )
                elif not value:
                    raise ValueError(
                        f"--{field_name} 不能为空；若该节点不再适用，请用 --status deprioritized 并说明原因"
                    )
                updates[field_name] = value
            field_name = str(getattr(args, "field", "") or "").strip()
            raw_json = getattr(args, "value_json", None)
            if field_name:
                if field_name not in CHAIN_NODE_FIELD_TYPES:
                    raise ValueError("不支持的字段 %r；可用：%s" % (
                        field_name, ", ".join(sorted(CHAIN_NODE_FIELD_TYPES))))
                if raw_json is None:
                    raise ValueError("--field 需要同时提供 --value-json")
                try:
                    typed_value = json.loads(raw_json)
                except json.JSONDecodeError as exc:
                    raise ValueError("--value-json 必须是有效 JSON：%s" % exc) from exc
                expected = CHAIN_NODE_FIELD_TYPES[field_name]
                if not isinstance(typed_value, expected) or (
                        expected is str and not typed_value.strip()):
                    raise ValueError("--field %s 需要%s" % (
                        field_name, "非空字符串" if expected is str else "JSON 数组"))
                updates[field_name] = typed_value
            elif raw_json is not None:
                raise ValueError("--value-json 只能与 --field 一起使用")
            if not updates:
                raise ValueError("set 至少需要字段值、--statement、--rationale 或 --status 之一")
            previous: dict[str, Any] = {}
            changed: list[str] = []
            for field_name, value in updates.items():
                old = node.get(field_name)
                if old != value:
                    previous[field_name] = old
                    node[field_name] = value
                    changed.append(field_name)
            if not changed:
                result = _chain_node_payload(
                    study_dir, chain, name, node,
                    status="unchanged", changed_fields=[], previous={}, entry=None,
                    message="写入值与当前值相同；未写文件，未追加 change_log。",
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            entry = _append_chain_change(
                chain, chain_id, name, changed, previous, [],
                str(getattr(args, "note", "") or "").strip()
                or "人工更新节点字段；未重新审计，不作为审计通过",
            )
            _save_product_reasoning(study_dir, reasoning)
            result = _chain_node_payload(
                study_dir, chain, name, node,
                status="updated", changed_fields=changed, previous=previous, entry=entry,
                message=f"已写入 {chain_id}.{name}；旧值保存在 change_log[{entry['id']}].previous。",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        evidence_ids = [
            str(value).strip()
            for value in (getattr(args, "evidence", None) or [])
            if str(value).strip()
        ]
        if not evidence_ids:
            raise ValueError("该动作需要至少一个 --evidence 证据 ID")
        bound = [str(value) for value in node.get("evidence_ids") or [] if str(value).strip()]
        if action == "bind-evidence":
            records = _evidence_records_by_id(study_dir)
            unknown = [value for value in evidence_ids if value not in records]
            if unknown:
                raise ValueError(
                    "证据库没有这些 ID：" + ", ".join(unknown)
                    + "；核对 02-data/evidence.jsonl，或先运行 `askovo import STUDY FILE`"
                )
            added = [value for value in dict.fromkeys(evidence_ids) if value not in bound]
            if not added:
                result = _chain_node_payload(
                    study_dir, chain, name, node,
                    status="unchanged", changed_fields=[], previous={}, entry=None,
                    message="这些证据已全部绑定在该节点；未写文件，未追加 change_log。",
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            node["evidence_ids"] = bound + added
            entry = _append_chain_change(
                chain, chain_id, name, ["evidence_ids"], {"evidence_ids": bound}, added,
                str(getattr(args, "note", "") or "").strip()
                or "人工绑定证据；证据是否属于该节点可接受的判断类仍由 check 判定",
            )
            _save_product_reasoning(study_dir, reasoning)
            result = _chain_node_payload(
                study_dir, chain, name, node,
                status="updated", changed_fields=["evidence_ids"],
                previous={"evidence_ids": bound}, entry=entry,
                message=f"已把 {', '.join(added)} 绑定到 {chain_id}.{name}；是否可被该节点引用由 check 判定。",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if action == "unbind-evidence":
            missing = [value for value in dict.fromkeys(evidence_ids) if value not in bound]
            if missing:
                raise ValueError(
                    "这些证据未绑定到 " + f"{chain_id}.{name}：" + ", ".join(missing)
                    + "；用 `askovo chain-node STUDY show --node " + name + "` 查看当前绑定"
                )
            remove = set(evidence_ids)
            node["evidence_ids"] = [value for value in bound if value not in remove]
            entry = _append_chain_change(
                chain, chain_id, name, ["evidence_ids"], {"evidence_ids": bound}, evidence_ids,
                str(getattr(args, "note", "") or "").strip()
                or "人工解绑证据；check 的证据覆盖与结论门禁会随之变化",
            )
            _save_product_reasoning(study_dir, reasoning)
            result = _chain_node_payload(
                study_dir, chain, name, node,
                status="updated", changed_fields=["evidence_ids"],
                previous={"evidence_ids": bound}, entry=entry,
                message=f"已从 {chain_id}.{name} 解绑 {', '.join(evidence_ids)}。",
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        raise ValueError(
            "未知动作；可用动作：show、set、bind-evidence、unbind-evidence"
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
def _typed_json_value(args: Any, field_types: dict[str, Any], field_name: str) -> Any:
    if field_name not in field_types:
        raise ValueError("不支持的字段 %r；可用：%s" % (field_name, ", ".join(sorted(field_types))))
    raw = getattr(args, "value_json", None)
    if raw is None:
        raise ValueError("--field 需要同时提供 --value-json")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("--value-json 必须是有效 JSON：%s" % exc) from exc
    expected = field_types[field_name]
    if not isinstance(value, expected) or (expected is str and not value.strip()):
        label = "非空字符串" if expected is str else ("JSON 对象" if expected is dict else "JSON 数组")
        raise ValueError("--field %s 需要%s" % (field_name, label))
    return value
def _write_json_document(path: Path, value: Any) -> None:
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
def _cli_chain_set(study_dir: Path, args: Any, reasoning: dict[str, Any]) -> int:
    chain = _select_reasoning_chain(reasoning, getattr(args, "chain", ""))
    field_name = str(getattr(args, "field", "") or "").strip()
    if not field_name:
        raise ValueError("chain set 需要 --field；可用：" + ", ".join(sorted(CHAIN_FIELD_TYPES)))
    value = _typed_json_value(args, CHAIN_FIELD_TYPES, field_name)
    old = chain.get(field_name)
    if old == value:
        print(json.dumps({"status": "unchanged", "chain": chain.get("id"), "field": field_name}, ensure_ascii=False, indent=2))
        return 0
    chain[field_name] = value
    note = str(getattr(args, "note", "") or "更新链级字段；未重新审计")
    entry = _append_chain_change(chain, str(chain.get("id") or ""), "chain", [field_name], {field_name: old}, [], note)
    entry["affected_refs"] = [f"{chain.get('id')}.{name}" for name in REASONING_NODES]
    _save_product_reasoning(study_dir, reasoning)
    print(json.dumps({"status": "updated", "chain": chain.get("id"), "field": field_name, "previous": old, "change_log_id": entry["id"], "affected_refs": entry["affected_refs"], "audit_status": "not_run"}, ensure_ascii=False, indent=2))
    return 0
def cli_demand_judgment(args: Any) -> int:
    try:
        study_dir = Path(args.study_dir).resolve()
        if getattr(args, "judgment_action", "") != "create":
            raise ValueError("可用动作：create")
        path = study_dir / "04-findings" / "demand-judgments.json"
        judgments = load_json(path) if path.is_file() else []
        if not isinstance(judgments, list):
            raise ValueError("demand-judgments.json 必须是数组")
        judgment_id = str(args.id).strip()
        if not judgment_id:
            raise ValueError("--id 不能为空")
        if any(str(row.get("id") or "") == judgment_id for row in judgments if isinstance(row, dict)):
            raise ValueError(f"需求判断 {judgment_id} 已存在；请使用新 id 或先修正现有记录")
        records = _evidence_records_by_id(study_dir)
        evidence_groups = {}
        for argument, field in (("problem_evidence", "problem_evidence_ids"), ("solution_evidence", "solution_evidence_ids"), ("commercial_evidence", "commercial_evidence_ids"), ("counter_evidence", "counter_evidence_ids")):
            values = [str(value).strip() for value in (getattr(args, argument, None) or []) if str(value).strip()]
            unknown = [value for value in values if value not in records]
            if unknown:
                raise ValueError(f"{field} 引用了不存在的证据 ID：{', '.join(unknown)}")
            evidence_groups[field] = values
        created = {
            "id": judgment_id,
            "title": str(args.title).strip(),
            "user_role": str(args.user_role).strip(),
            "scene": str(args.scene).strip(),
            "task": str(args.task).strip(),
            "current_substitute": str(args.current_substitute).strip(),
            "friction": str(args.friction).strip(),
            "consequence": str(args.consequence).strip(),
            "solution": str(args.solution).strip(),
            "acceptance_conditions": str(args.acceptance_conditions).strip(),
            **evidence_groups,
            "status": "needs-validation",
            "confidence": "low",
            "gaps": [],
            "next_test": str(args.next_test).strip(),
            "context_key": str(getattr(args, "context_key", "") or "").strip(),
        }
        required_text = ("title", "user_role", "scene", "task", "current_substitute", "friction", "consequence", "solution", "acceptance_conditions", "next_test")
        missing = [name for name in required_text if not created[name]]
        if missing:
            raise ValueError("需求判断缺字段：" + ", ".join(missing))
        judgments.append(created)
        _write_json_document(path, judgments)
        print(json.dumps({"status": "created", "judgment": created, "audit_status": "not_run", "next_step": f"运行 `askovo check {study_dir} --stage full` 重新审计"}, ensure_ascii=False, indent=2))
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
def cli_evidence(args: Any) -> int:
    try:
        study_dir = Path(args.study_dir).resolve()
        if getattr(args, "evidence_action", "") in {"retract", "restore"}:
            record_id = str(args.record_id).strip()
            path = study_dir / "02-data" / "evidence.jsonl"
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
            record = next((row for row in rows if str(row.get("record_id") or "") == record_id), None)
            if record is None:
                raise ValueError(f"证据 {record_id} 不存在；请先运行 `askovo import STUDY FILE`")
            actor = str(getattr(args, "by", "") or "").strip()
            if not actor:
                raise ValueError("撤销/恢复证据必须提供 --by，记录责任人")
            action = args.evidence_action
            if action == "retract":
                reason = str(getattr(args, "reason", "") or "").strip()
                if not reason:
                    raise ValueError("撤销证据必须提供 --reason，说明误导入或不再采用的原因")
                if record.get("retracted"):
                    raise ValueError(f"证据 {record_id} 已撤销；如需恢复请先运行 restore")
                record["retracted"] = True
                record["retraction"] = {"at": now(), "by": actor, "reason": reason}
            else:
                if not record.get("retracted"):
                    raise ValueError(f"证据 {record_id} 未撤销，无需恢复")
                record.pop("retracted", None)
                record["restoration"] = {"at": now(), "by": actor}
            temp = path.with_name(path.name + ".tmp")
            try:
                temp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
                os.replace(temp, path)
            finally:
                if temp.exists():
                    temp.unlink()
            print(json.dumps({"status": "retracted" if action == "retract" else "restored",
                              "record_id": record_id, "text_unchanged": True,
                              "audit_status": "not_run"}, ensure_ascii=False, indent=2))
            return 0
        if getattr(args, "evidence_action", "") != "set":
            raise ValueError("可用动作：set / retract / restore")
        record_id = str(args.record_id).strip()
        path = study_dir / "02-data" / "evidence.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        record = next((row for row in rows if str(row.get("record_id") or "") == record_id), None)
        if record is None:
            raise ValueError(f"证据 {record_id} 不存在；请先运行 `askovo import STUDY FILE`")
        field_name = str(getattr(args, "field", "") or "").strip()
        if field_name != "evidence_form":
            raise ValueError("evidence set 目前只支持 --field evidence_form，避免用命令直接改写证据等级")
        form = _typed_json_value(args, {"evidence_form": str}, "evidence_form")
        level = str(getattr(args, "evidence_level", "") or "").strip().upper()
        if level not in IMPORT_LEVEL_ORDER:
            raise ValueError(f"未知证据等级 {level!r}")
        cap = IMPORT_LEVEL_CAPS.get(form, "E2")
        concept_path = getattr(args, "concept_test", "")
        if IMPORT_LEVEL_ORDER[level] > IMPORT_LEVEL_ORDER[cap]:
            if level != "E3" or not concept_path:
                raise ValueError(f"{form} 最高支持 {cap}；E3 还需同时提供 --concept-test")
            import capture_review
            capture_review._load_concept_test(Path(concept_path))
        previous = {"evidence_form": record.get("evidence_form"), "evidence_level": record.get("evidence_level")}
        record["evidence_form"] = form
        record["evidence_level"] = level
        record["evidence_correction"] = {
            "note": str(getattr(args, "note", "") or "纠正导入默认值"),
            "concept_test": str(concept_path or ""),
        }
        temp = path.with_name(path.name + ".tmp")
        try:
            temp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
            os.replace(temp, path)
        finally:
            if temp.exists():
                temp.unlink()
        print(json.dumps({"status": "updated", "record_id": record_id, "previous": previous, "current": {"evidence_form": form, "evidence_level": level}, "audit_status": "not_run"}, ensure_ascii=False, indent=2))
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
def _adapter_revision_platform(field_name: str) -> Optional[str]:
    """Return the platform for `source_adapters.<platform>.connector_revision`.

    `source_adapters.*.connector_revision` (or the shortcut
    `source_adapters.connector_revision`) returns "*" meaning every adapter.
    """
    parts = [part for part in str(field_name or "").split(".") if part]
    if len(parts) == 3 and parts[0] == "source_adapters" and parts[2] == "connector_revision":
        return parts[1]
    if len(parts) == 2 and parts[0] == "source_adapters" and parts[1] == "connector_revision":
        return "*"
    return None
def _cli_study_set_adapter_revision(
    study_dir: Path, study: dict[str, Any], platform: str, args: Any
) -> int:
    adapters = study.get("source_adapters")
    if not isinstance(adapters, dict) or not adapters:
        raise ValueError(
            "study.json 没有 source_adapters；先按平台设计声明采集适配器，再迁移版本"
        )
    def _is_cdp(config: Any) -> bool:
        if not isinstance(config, dict):
            return False
        return (str(config.get("collection_mode") or "") == "authorized_visible_page"
                or str(config.get("connector_id") or "") == "cdp-authorized-visible-page")

    if platform == "*":
        targets = [name for name, config in adapters.items()
                   if _is_cdp(config) and "connector_revision" in config]
    else:
        if not isinstance(adapters.get(platform), dict):
            raise ValueError(
                "study.json 没有 source_adapters.%s；可用：%s"
                % (platform, ", ".join(sorted(str(name) for name in adapters)))
            )
        if not _is_cdp(adapters.get(platform)):
            raise ValueError(
                "source_adapters.%s 不是 CDP 可见页适配器；API/历史数据集连接器的 "
                "connector_revision 是代码版本哈希，不能用引擎版本替换" % platform
            )
        targets = [platform]
    if not targets:
        raise ValueError(
            "没有可迁移的 CDP connector_revision；只有 collection_mode=authorized_visible_page "
            "的适配器需要跟随引擎版本"
        )
    raw = getattr(args, "value_json", None)
    if raw is None:
        raise ValueError(
            "--field source_adapters.<platform>.connector_revision 需要 --value-json；"
            '迁移到当前引擎用 --value-json \'"current"\''
        )
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("--value-json 必须是有效 JSON：%s" % exc) from exc
    if not isinstance(value, str) or not value.strip():
        raise ValueError("--value-json 需要非空字符串，例如 \"current\" 或 \"2.25.1rc1\"")
    value = value.strip()
    if value.lower() in ("current", "engine"):
        value = VERSION
    previous: dict[str, Any] = {}
    changed: list[str] = []
    for name in targets:
        old = adapters[name].get("connector_revision")
        if old != value:
            previous[name] = old
            adapters[name]["connector_revision"] = value
            changed.append(name)
    if not changed:
        print(json.dumps({
            "status": "unchanged",
            "field": "source_adapters.%s.connector_revision" % platform,
            "connector_revision": value,
            "adapters": targets,
        }, ensure_ascii=False, indent=2))
        return 0
    _write_json_document(study_dir / "study.json", study)
    print(json.dumps({
        "status": "updated",
        "field": "source_adapters.%s.connector_revision" % platform,
        "connector_revision": value,
        "previous": previous,
        "adapters": changed,
        "audit_status": "not_run",
        "boundary": (
            "只把 CDP 适配器的版本标记迁移到当前引擎，不重新采集、不提升任何证据，"
            "也不代表旧 run manifest 由当前引擎产生。"
        ),
        "next_step": "运行 `askovo check %s --stage full` 重新审计；旧采集记录仍需按原 manifest 复核" % study_dir,
    }, ensure_ascii=False, indent=2))
    return 0
def cli_study(args: Any) -> int:
    try:
        study_dir = Path(args.study_dir).resolve()
        if getattr(args, "study_action", "") != "set":
            raise ValueError("可用动作：set")
        path = study_dir / "study.json"
        study = load_json(path)
        field_name = str(getattr(args, "field", "") or "").strip()
        adapter_platform = _adapter_revision_platform(field_name)
        if adapter_platform is not None:
            return _cli_study_set_adapter_revision(study_dir, study, adapter_platform, args)
        fields = {
            "title": str,
            "decision.question": str, "decision.owner": str, "decision.deadline": str,
            "decision.options": list, "decision.minimum_evidence": list,
            "scope.target_users": list, "scope.markets": list, "scope.languages": list,
            "scope.allowed_sources": list, "scope.source_time_window": dict,
            "hypotheses": list, "stopping_rules": list, "restart_rules": list,
        }
        value = _typed_json_value(args, fields, field_name)
        target = study
        parts = field_name.split(".")
        for part in parts[:-1]:
            target = target.setdefault(part, {})
            if not isinstance(target, dict):
                raise ValueError(f"{part} 不是对象，无法写入 {field_name}")
        key = parts[-1]
        previous = target.get(key)
        if previous == value:
            print(json.dumps({"status": "unchanged", "field": field_name}, ensure_ascii=False, indent=2))
            return 0
        target[key] = value
        _write_json_document(path, study)
        print(json.dumps({"status": "updated", "field": field_name, "previous": previous, "audit_status": "not_run", "next_step": f"运行 `askovo check {study_dir} --stage full` 重新审计"}, ensure_ascii=False, indent=2))
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
def cli_chain(args: Any) -> int:
    try:
        study_dir = Path(args.study_dir).resolve()
        reasoning = load_product_reasoning(study_dir)
        if reasoning is None:
            scaffold_product_reasoning(study_dir)
            reasoning = load_product_reasoning(study_dir)
        if reasoning is None:
            raise ValueError("cannot create product-reasoning.json")
        if getattr(args, "chain_action", "") == "set":
            return _cli_chain_set(study_dir, args, reasoning)
        scaffold = scaffold_product_reasoning(study_dir)
        reasoning = load_product_reasoning(study_dir)
        if reasoning is None:
            raise ValueError("cannot create product-reasoning.json")
        study = load_json(study_dir / "study.json") if (study_dir / "study.json").is_file() else {}
        title = str(study.get("title") or "产品推理链") if isinstance(study, dict) else "产品推理链"
        report = study_dir / "06-report" / "product-reasoning.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(product_reasoning_markdown(reasoning, title), encoding="utf-8")
        result = {
            "status": scaffold["status"],
            "chain_file": scaffold["path"],
            "report": str(report),
            "flow": list(REASONING_NODES),
            "summary": product_reasoning_summary(reasoning),
            "next_step": (
                "用 `askovo chain-node STUDY show` 查看节点，用 `askovo chain-node STUDY set --node NODE "
                "--statement ... --status ...` 写 statement/rationale/status，用 `bind-evidence` 绑定证据；"
                "改完运行 `askovo check STUDY --stage design 或 --stage full`"
            ),
        }
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
CONTEXT_SCHEMA = "askovo.research-context/1"
CONTEXT_CLAIM_STATUSES = ("evidence_supported", "hypothesis", "insufficient_evidence")
def _context_file_component(text: str, fallback: str) -> str:
    cleaned = re.sub(r"[^\w.-]+", "-", str(text or "").strip(), flags=re.UNICODE).strip("-")
    return cleaned[:80] or fallback
def _write_new_text_file(path: Path, text: str) -> None:
    """Exclusive create: a context version is immutable once written."""
    with open(path, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
def _context_claim(
    chain: dict[str, Any],
    node_name: str,
    node: dict[str, Any],
    records: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Map one chain node to a Growovo-verifiable claim; never upgrades status."""
    chain_id = str(chain.get("id") or "").strip() or "chain"
    statement = str(node.get("statement") or "").strip()
    if len(statement) < 8:
        statement = (
            f"{node_name} 节点：{statement}"
            if statement
            else f"{node_name} 节点尚未填写 statement（待补充）"
        )
    node_status = str(node.get("status") or "").strip()
    evidence_ids = [
        str(value).strip() for value in node.get("evidence_ids") or [] if str(value).strip()
    ]
    refs: list[dict[str, Any]] = []
    unresolved: list[str] = []
    for evidence_id in evidence_ids:
        record = records.get(evidence_id)
        if record is None:
            unresolved.append(evidence_id)
            refs.append({
                "evidence_id": evidence_id,
                "source": f"02-data/evidence.jsonl#{evidence_id}",
                "resolved": False,
            })
            continue
        source = str(record.get("source_ref") or "").strip() or f"02-data/evidence.jsonl#{evidence_id}"
        ref: dict[str, Any] = {"evidence_id": evidence_id, "source": source, "resolved": True}
        level = str(record.get("evidence_level") or "").strip()
        if level:
            ref["evidence_level"] = level
        refs.append(ref)
    note = ""
    if node_status == "validated" and refs and not unresolved:
        status = "evidence_supported"
    elif node_status == "hypothesis":
        status = "hypothesis"
    else:
        status = "insufficient_evidence"
        if node_status == "validated":
            note = "节点标记为 validated，但缺少可用证据或证据未在 evidence.jsonl 中登记；导出时降级为 insufficient_evidence"
        elif node_status in ("rejected", "deprioritized"):
            note = f"节点状态 {node_status} 表示该判断未成立或已降权；下游不得当作已验证事实"
        elif node_status and node_status != "insufficient_evidence":
            note = f"节点状态 {node_status}，尚无足够证据支持；下游只能当作待验证前提"
    claim: dict[str, Any] = {
        "claim_id": f"{chain_id}:{node_name}",
        "statement": statement,
        "status": status,
        "node_status": node_status or "unknown",
        "chain_id": chain_id,
        "node": node_name,
        "evidence_refs": refs,
    }
    chain_context_key = str(chain.get("context_key") or "").strip()
    if chain_context_key:
        claim["context_key"] = chain_context_key
    if status == "hypothesis":
        claim["assumption"] = True
    if unresolved:
        claim["unresolved_evidence_ids"] = unresolved
    if status == "insufficient_evidence" and not refs:
        claim["evidence_refs"] = [{
            "evidence_id": f"reasoning-record:{chain_id}/{node_name}",
            "source": f"04-findings/product-reasoning.json#chains/{chain_id}/nodes/{node_name}",
            "basis": "status_record_only",
        }]
        note = (
            (note + "；" if note else "")
            + "没有任何外部证据引用；这里只引用 status 记录本身，不代表外部研究证据"
        )
    if note:
        claim["note"] = note
    return claim
def cli_context_export(args: Any) -> int:
    """Export a Growovo-verifiable research context: payload file + sha256 envelope."""
    try:
        study_dir = Path(args.study_dir).resolve()
        reasoning = load_product_reasoning(study_dir)
        if reasoning is None:
            raise ValueError(
                "找不到 04-findings/product-reasoning.json；先运行 `askovo chain STUDY` 生成七节点链"
            )
        chains = reasoning.get("chains")
        if not isinstance(chains, list) or not chains:
            raise ValueError("product-reasoning.json 没有 chains；先运行 `askovo chain STUDY` 生成七节点链")
        selector = str(getattr(args, "chain", "") or "").strip()
        selected = (
            [_select_reasoning_chain(reasoning, selector)]
            if selector
            else [chain for chain in chains if isinstance(chain, dict)]
        )
        if not selected:
            raise ValueError("没有可导出的 chain；先修复 04-findings/product-reasoning.json")
        approved_by = str(getattr(args, "approved_by", "") or "").strip()
        if not approved_by:
            raise ValueError("--approved-by 必填：导出上下文等于批准把研究前提交给下游产品")
        value_events = [
            str(value).strip()
            for value in (getattr(args, "value_event", None) or [])
            if str(value).strip()
        ]
        if not value_events:
            raise ValueError(
                "--value-event 至少一个：下游需要知道什么算价值事件，Askovo 不替下游发明口径"
            )
        records = _evidence_records_by_id(study_dir)
        claims: list[dict[str, Any]] = []
        non_goals: list[str] = []
        for chain in selected:
            nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
            for node_name in REASONING_NODES:
                node = nodes.get(node_name)
                if not isinstance(node, dict):
                    continue
                claims.append(_context_claim(chain, node_name, node, records))
                if node_name in ("product", "business"):
                    for value in node.get("non_goals") or []:
                        text = str(value).strip()
                        if text and text not in non_goals:
                            non_goals.append(text)
        for value in getattr(args, "non_goal", None) or []:
            text = str(value).strip()
            if text and text not in non_goals:
                non_goals.append(text)
        if not non_goals:
            raise ValueError(
                "--non-goal 至少一个：product/business 节点没有 non_goals，导出必须写明这次研究不做什么"
            )
        study_file = study_dir / "study.json"
        study = load_json(study_file) if study_file.is_file() else {}
        study_id = str((study or {}).get("study_id") or "").strip() if isinstance(study, dict) else ""
        context_id = str(getattr(args, "context_id", "") or "").strip()
        if not context_id:
            base = (
                study_id
                or str(selected[0].get("context_key") or "").strip()
                or study_dir.name
            )
            context_id = f"askovo-{base}"
        reasoning_path = _reasoning_file(study_dir)
        reasoning_sha = hashlib.sha256(reasoning_path.read_bytes()).hexdigest()
        version = str(getattr(args, "version", "") or "").strip() or f"reasoning-{reasoning_sha[:12]}"
        scope: dict[str, str] = {}
        market = str(getattr(args, "market", "") or "").strip()
        if market:
            scope["market"] = market
        time_window = str(getattr(args, "time_window", "") or "").strip()
        if time_window:
            scope["time_window"] = time_window
        chain_ids = [str(chain.get("id") or "").strip() for chain in selected]
        payload: dict[str, Any] = {
            "schema": CONTEXT_SCHEMA,
            "context_id": context_id,
            "version": version,
            "approved_by": approved_by,
            "subject_id": study_id or context_id,
            "claims": claims,
            "value_event_definitions": value_events,
            "non_goals": non_goals,
            "provenance_refs": sorted({
                str(ref.get("evidence_id") or "")
                for claim in claims
                for ref in claim.get("evidence_refs") or []
                if ref.get("evidence_id")
            }),
            "provenance": {
                "reasoning_file": "04-findings/product-reasoning.json",
                "reasoning_sha256": reasoning_sha,
                "chain_ids": chain_ids,
            },
        }
        if scope:
            payload["scope"] = scope
        payload_text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        digest = hashlib.sha256(payload_text.encode("utf-8")).hexdigest()
        out_dir = Path(getattr(args, "out", "") or "").resolve()
        stem = (
            "askovo-context-"
            + _context_file_component(context_id, "context")
            + "-"
            + _context_file_component(version, "version")
        )
        payload_path = out_dir / f"{stem}.payload.json"
        envelope_path = out_dir / f"{stem}.json"
        out_dir.mkdir(parents=True, exist_ok=True)
        # Two files keep the hash honest: the payload carries no self-reference,
        # and the envelope binds the payload bytes downstream can re-verify.
        _write_new_text_file(payload_path, payload_text)
        envelope = dict(payload)
        envelope["source"] = {"kind": "askovo", "ref": str(payload_path)}
        envelope["content_sha256"] = digest
        try:
            _write_new_text_file(
                envelope_path,
                json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            )
        except FileExistsError:
            payload_path.unlink()
            raise
        counts = {status: 0 for status in CONTEXT_CLAIM_STATUSES}
        for claim in claims:
            counts[claim["status"]] += 1
        result = {
            "status": "exported",
            "context_id": context_id,
            "version": version,
            "payload_file": str(payload_path),
            "envelope_file": str(envelope_path),
            "content_sha256": digest,
            "reasoning_sha256": reasoning_sha,
            "chains": chain_ids,
            "claims": {"total": len(claims), **counts},
            "value_event_definitions": value_events,
            "non_goals": len(non_goals),
            "growovo_import": f"mkt context import --file {envelope_path} --by <operator>",
            "next_step": (
                "把 envelope_file 交给 Growovo：`mkt context import --file <envelope> --by <operator>`；"
                "Growovo 会重算 payload 文件的 sha256 与 content_sha256 比对。"
                "payload 文件必须与 envelope 一起保留在原路径。"
                "本导出只传递研究前提与证据引用：hypothesis 不会被升级为已验证事实。"
            ),
        }
    except FileExistsError as exc:
        print(
            f"导出文件已存在，不会覆盖：{exc.filename}；"
            "如需重新导出，请换一个 --version 或 --out 目录。",
            file=sys.stderr,
        )
        return 2
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
def cli_deliver(args: Any) -> int:
    try:
        result = deliver(Path(args.study_dir), args.kind, baseline=getattr(args, "baseline", None))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        result = delivery_error(Path(args.study_dir), args.kind, exc)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("status") == "blocked" else 0
def cli_doctor(args: Any) -> int:
    return doctor()
def _signoff_page(study: dict[str, Any], reasoning: dict[str, Any],
                  study_dir: Path, audit_status: str = "not_run") -> str:
    """F3 stakeholder sign-off one-pager: conclusion, levels, boundaries, blanks to sign."""
    evidence_levels: dict[str, str] = {}
    reviewed = unreviewed = 0
    evidence_path = Path(study_dir) / "02-data" / "evidence.jsonl"
    if evidence_path.is_file():
        for line in evidence_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue  # 模板注释行等非 JSON 行
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            evidence_levels[str(rec.get("record_id"))] = str(rec.get("evidence_level") or "")
            if rec.get("human_review_status") == "reviewed":
                reviewed += 1
            else:
                unreviewed += 1
    chains = reasoning.get("chains", []) if isinstance(reasoning, dict) else []
    lines = [
        "# 干系人签收页",
        "",
        f"> 研究：{study.get('title', '')}（{study.get('study_id', '')}）",
        f"> 决策问题：{(study.get('decision') or {}).get('question', '')}",
        f"> 责任人：{(study.get('decision') or {}).get('owner', '')} · 截止：{(study.get('decision') or {}).get('deadline', '')}",
        f"> full audit：`{audit_status}`（仅 pass 才可进入签收；签收不替代专业复核）",
        "",
    ]
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        lines += [
            f"## {chain.get('id', '')} · {chain.get('title', '')}",
            "",
            f"- 链状态：`{chain.get('status', '')}`（置信度 {chain.get('confidence', '')}）——**不是需求或商业已证明**",
            f"- 反证 {len(chain.get('counter_evidence_ids') or [])} 条在案；替代解释 {len(chain.get('alternative_explanations') or [])} 条在案",
            "",
            "| 节点 | 判断（摘要） | 状态 | 证据等级 |",
            "| --- | --- | --- | --- |",
        ]
        nodes = chain.get("nodes") if isinstance(chain.get("nodes"), dict) else {}
        for node_name, node in nodes.items():
            if not isinstance(node, dict):
                continue
            ids = [str(v) for v in node.get("evidence_ids", [])] if isinstance(node.get("evidence_ids"), list) else []
            levels = [evidence_levels.get(i, "?") for i in ids]
            level_summary = ", ".join(f"{lv}×{levels.count(lv)}" for lv in sorted(set(levels)) if lv) or "无"
            statement = str(node.get("statement", ""))[:60]
            lines.append(f"| {node_name} | {statement} | `{node.get('status', '')}` | {level_summary} |")
        assumptions = [a for a in (chain.get("gaps") or []) if isinstance(a, str)][:5]
        lines += ["", "**未验证假设（签收前必读）**："]
        lines += [f"- {a}" for a in assumptions] or ["- （无记录）"]
        lines.append("")
    lines += [
        "## 边界声明",
        "",
        "- 本页只汇总研究链现状，不证明总体比例、市场规模、因果或产品成功；",
        f"- 证据复核状态：已复核 {reviewed} 条 / 待复核 {unreviewed} 条——待复核证据不因出现在本页而生效；",
        "- 超出证据等级的表述应被 `askovo check` 拦截；如发现本页与 04-findings 主链不一致，以主链为准。",
        "",
        "## 签收",
        "",
        "| 角色 | 姓名 | 意见（采纳/修改/退回） | 日期 |",
        "| --- | --- | --- | --- |",
        "| 决策人 |  |  |  |",
        "| 复核人 |  |  |  |",
        "",
    ]
    return "\n".join(lines)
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
