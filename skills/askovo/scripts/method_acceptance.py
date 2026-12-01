#!/usr/bin/env python3
"""宿主提交的方法选择，能不能被接受：结构、理由、输入、主张边界。

为什么要单独一层
----------------
`research_method_selection()` 已经能接受宿主显式指定的方法，并把
`method_choice_basis=explicit` 记下来——但它自己的 docstring 写得很清楚：
这是确定性的方法学指引，不是验收判决。于是「宿主选了一个方法」这件事目前
**没有任何地方被判过**：方法 id 拼错、选的阶段不对、所需输入根本没有、
或者要用访谈去支撑总体发生率，都能一路走到底。

`references/method-selection.md` 第 7 条允许宿主覆盖默认方法，前提是给出
理由并记进 loop log。允许覆盖不等于覆盖都对，所以这里补一个可复核的判层：
宿主提交（方法 + 理由 + 已有输入 + 想要的主张），Askovo 逐项判 PASS /
FAIL / UNCHECKED，并说明缺什么。

边界
----
- 判的是**可执行性与声明边界**：方法在目录里存在吗、阶段/领域对不对、
  理由记了没有、所需输入和清关齐不齐、想要的主张是不是方法明说做不到的。
- **不替宿主判语义**：宿主选择即记为 `HOST_JUDGED`；普通任务可直接执行，
  高影响决定是否另需独立复核由 `independent_review` 单独表达。
- `have` 是调用方的自述。工具只检查「你说有的，够不够」，不验证你真的有。
"""
from __future__ import annotations

import json
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence

import sure_engine

SCHEMA = "askovo.method-selection/1"
STATUSES = ("PASS", "FAIL", "UNCHECKED", "INDETERMINATE", "EXPIRED")
SEVERITY = {"FAIL": 0, "INDETERMINATE": 1, "UNCHECKED": 2, "EXPIRED": 3, "PASS": 4}
BOUNDARY = (
    "结构有效性、执行就绪、宿主语义判断与独立复核是四个维度；"
    "高影响决策的独立复核要求不会被结构 PASS 替代"
)
REASON_RULE = (
    "references/method-selection.md 第 7 条：宿主可以覆盖默认方法，但必须给出理由并记录在案"
)

#: 证据形态 -> 该形态要拿到证据，至少要有的东西（用 ``--have`` 声明）。
INPUT_BY_EVIDENCE_FORM: Dict[str, str] = {
    "self_report": "participants_or_responses",
    "observation": "observation_sessions",
    "experiment": "test_population_and_assignment",
    "instrument_log": "event_pipeline",
    "transaction": "transaction_records",
    "product_interaction": "prototype_or_product",
    "support_record": "support_records",
    "lab_report": "lab_report",
}

#: 风险旗 -> 需要单独取得的清关/合规项。旗标来自方法目录自身。
CLEARANCE_BY_RISK_FLAG: Dict[str, str] = {
    "sensitive_data": "data_protection_review",
    "production_logs": "production_access_grant",
    "home_recording": "participant_recording_consent",
    "bystander_recording": "bystander_recording_consent",
    "skin_contact": "skin_contact_safety_review",
    "electrical_thermal": "electrical_thermal_safety_review",
    "food_ingest": "food_ingest_safety_review",
    "moving_parts": "moving_parts_safety_review",
    "road_test": "road_test_permit",
    "simulator_sickness": "simulator_sickness_protocol",
    "destructive_test": "destructive_test_authorization",
    "public_material_licensing": "public_material_licence_review",
}


def _check(check_id: str, status: str, detail: str, **extra: Any) -> Dict[str, Any]:
    body = {"check": check_id, "status": status, "detail": detail}
    body.update(extra)
    return body


def _normalise(items: Optional[Iterable[Any]]) -> List[str]:
    out: List[str] = []
    for item in items or []:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def required_inputs(method: Dict[str, Any]) -> Dict[str, List[str]]:
    """这个方法的证据形态和风险旗要求哪些输入/清关项。"""
    inputs = _normalise(INPUT_BY_EVIDENCE_FORM.get(str(form or ""), "")
                        for form in method.get("evidence_forms") or [])
    clearances = _normalise(CLEARANCE_BY_RISK_FLAG.get(str(flag or ""), "")
                            for flag in method.get("risk_flags") or [])
    return {"inputs": inputs, "clearances": clearances}


def _aggregate(checks: Sequence[Dict[str, Any]]) -> str:
    worst = "PASS"
    for item in checks:
        if SEVERITY.get(item["status"], 2) < SEVERITY[worst]:
            worst = item["status"]
    return worst


def _judge_method(method_id: str, catalog: Dict[str, Dict[str, Any]], *,
                  have: Sequence[str], claims: Sequence[str],
                  domain: str, stage: str, decision_impact: str = "routine") -> Dict[str, Any]:
    """单个方法的结构判定；未知 id 直接 FAIL，不去猜它想说什么。"""
    method = catalog.get(method_id)
    if method is None:
        return {
            "method_id": method_id,
            "name": "",
            "status": "FAIL",
            "checks": [_check("method_known", "FAIL",
                              "方法目录里没有这个 id；拼错的方法名不能当作方法选择",
                              known_sample=sorted(catalog)[:10])],
            "required": {"inputs": [], "clearances": []},
            "conclusion_boundary": [],
        }
    checks: List[Dict[str, Any]] = [_check("method_known", "PASS", method["name"])]

    if stage:
        fits = stage in (method.get("lifecycle") or [])
        checks.append(_check(
            "stage_fit", "PASS" if fits else "UNCHECKED",
            "阶段 %s 在方法声明的生命周期内" % stage if fits
            else "方法目录声明的生命周期是 %s，不含 %s；跨阶段使用要先说明理由"
                 % ("/".join(method.get("lifecycle") or []) or "-", stage)))
    if domain:
        fits = domain in (method.get("applicable_domains") or [])
        checks.append(_check(
            "domain_fit", "PASS" if fits else "UNCHECKED",
            "领域 %s 在方法声明的适用范围内" % domain if fits
            else "方法目录声明的适用领域是 %s，不含 %s"
                 % ("/".join(method.get("applicable_domains") or []) or "-", domain)))

    required = required_inputs(method)
    missing_inputs = [item for item in required["inputs"] if item not in have]
    missing_clearances = [item for item in required["clearances"] if item not in have]
    checks.append(_check(
        "inputs_present", "PASS" if not missing_inputs else "UNCHECKED",
        "所需证据输入已声明具备" if not missing_inputs
        else "缺证据输入：%s（证据形态 %s）"
             % ("、".join(missing_inputs), "/".join(method.get("evidence_forms") or []) or "-"),
        missing=missing_inputs))
    checks.append(_check(
        "clearances_present", "PASS" if not missing_clearances else "UNCHECKED",
        "风险旗对应的清关项已声明具备" if not missing_clearances
        else "缺清关/合规项：%s（风险旗 %s）"
             % ("、".join(missing_clearances), "/".join(method.get("risk_flags") or []) or "-"),
        missing=missing_clearances))

    if claims:
        unsupported = [claim for claim in claims if claim in (method.get("does_not_support") or [])]
        undeclared = [claim for claim in claims
                      if claim not in (method.get("supports") or [])
                      and claim not in (method.get("does_not_support") or [])]
        if unsupported:
            checks.append(_check(
                "claim_supported", "FAIL",
                "方法目录明说做不到这些主张：%s；要这类结论必须换方法或补一条独立证据链"
                % "、".join(unsupported), unsupported=unsupported))
        elif undeclared:
            checks.append(_check(
                "claim_supported", "UNCHECKED",
                "方法目录没有声明支持也没有声明不支持：%s；不能当作已支持"
                % "、".join(undeclared), undeclared=undeclared))
        else:
            checks.append(_check("claim_supported", "PASS", "想要的主张在方法声明支持范围内"))
    structural_checks = [check for check in checks if check["check"] != "semantic_fit"]
    checks.append(_check("semantic_fit", "HOST_JUDGED",
                         "宿主已对业务问题作出方法语义判断；工具没有替它背书",
                         required_review=("P3 独立复核" if decision_impact == "high"
                                          else "宿主专业判断")))
    return {
        "method_id": method_id,
        "name": method.get("name", ""),
        "status": _aggregate(structural_checks),
        "checks": checks,
        "required": required,
        "conclusion_boundary": list(method.get("does_not_support") or []),
    }


def assess(question: str = "", *, methods: Optional[Sequence[str]] = None,
           reason: str = "", have: Optional[Sequence[str]] = None,
           claims: Optional[Sequence[str]] = None, alternates: Optional[Sequence[str]] = None,
           domain: str = "", stage: str = "", decision_impact: str = "routine") -> Dict[str, Any]:
    """对宿主提交的方法选择给出一份可复核的接受/拒绝判定。"""
    catalog = sure_engine.methods()
    decision_impact = str(decision_impact or "routine").strip().lower()
    if decision_impact not in ("routine", "high"):
        raise ValueError("decision_impact must be routine or high")
    proposed = _normalise(methods)
    have_list = _normalise(have)
    claim_list = _normalise(claims)
    shape_id, shape_label, shape_methods = sure_engine.question_shape(question or "")
    reason_text = str(reason or "").strip()
    matches_shape = bool(shape_methods) and proposed == shape_methods

    rows = [_judge_method(item, catalog, have=have_list, claims=claim_list,
                          domain=domain, stage=stage, decision_impact=decision_impact)
            for item in proposed]
    unknown = [row["method_id"] for row in rows
               if any(c["check"] == "method_known" and c["status"] == "FAIL"
                      for c in row["checks"])]
    unknown_alternates = [item for item in _normalise(alternates) if item not in catalog]

    # 选了默认方法、或只从默认里挑一部分，都不算覆盖，不需要理由；
    # 选了默认之外的方法，就是规则 7 说的覆盖，必须给理由（或问题形态认不出来，
    # 这时也没有「默认」可比，同样要求说明为什么是这些方法）。
    is_subset = bool(proposed) and bool(shape_methods) and all(
        item in shape_methods for item in proposed)
    reason_required = bool(proposed) and not is_subset
    if reason_required and not reason_text:
        reason_check = _check("reason_recorded", "UNCHECKED",
                              "提交的方法在问题形态默认之外，必须按规则给出理由；本次没有理由",
                              rule=REASON_RULE)
    elif reason_text:
        reason_check = _check("reason_recorded", "PASS", "宿主理由已记录：%s" % reason_text,
                              basis="matches_question_shape" if matches_shape
                              else "default_subset" if is_subset else "host_override")
    elif matches_shape:
        reason_check = _check("reason_recorded", "PASS",
                              "提交的方法与问题形态的默认方法一致，不需要额外理由",
                              basis="matches_question_shape")
    else:
        reason_check = _check("reason_recorded", "PASS",
                              "提交的方法是问题形态默认方法的子集，不需要额外理由",
                              basis="default_subset", narrowed=True)

    if not proposed:
        reason_check = _check("reason_recorded", "FAIL",
                              "没有提交任何方法；空集合不能当作方法选择")

    checks = [reason_check]
    overall = reason_check["status"]
    for row in rows:
        if SEVERITY[row["status"]] < SEVERITY[overall]:
            overall = row["status"]

    basis = reason_check.get("basis") or ("unexplained_proposal" if proposed else "no_methods")
    payload: Dict[str, Any] = {
        "schema": SCHEMA,
        "research_question": question or "",
        "proposed_methods": proposed,
        "reason": reason_text,
        "reason_required": reason_required,
        "reason_basis": basis,
        "question_shape": shape_id,
        "question_shape_label": shape_label,
        "default_methods": shape_methods,
        "provided": have_list,
        "claims": claim_list,
        "methods": rows,
        "unknown_methods": unknown,
        "unknown_alternates": unknown_alternates,
        "status": overall,
        "structural_validity": overall,
        "execution_readiness": "READY" if overall == "PASS" else (
            "BLOCKED" if overall == "FAIL" else "NOT_READY"),
        "semantic_fit": "HOST_JUDGED",
        "independent_review": "PENDING" if decision_impact == "high" else "NOT_REQUIRED",
        "decision_impact": decision_impact,
        "checks": checks + [check for row in rows for check in row["checks"]
                            if check["check"] == "method_known"],
        "boundary": BOUNDARY,
        "not_checked": {
            "semantic_fit": "宿主已作专业语义判断；结构校验没有替宿主或独立复核背书",
            "have_claims": "调用方自述的输入与清关没有被逐项核验",
            "execution": "本判定不产生任何执行结果，也不升级任何需求判断为 validated",
        },
    }
    return payload


def render(payload: Dict[str, Any]) -> str:
    lines = ["方法选择校验：%s" % (payload["research_question"] or "-"),
             "  状态：%s" % payload["status"]]
    if payload["proposed_methods"]:
        lines.append("  提交方法：%s" % "、".join(payload["proposed_methods"]))
    if payload["default_methods"]:
        lines.append("  问题形态默认：%s（%s）" % ("、".join(payload["default_methods"]),
                                            payload["question_shape_label"]))
    reason_check = next((check for check in payload["checks"]
                         if check["check"] == "reason_recorded"), None)
    if reason_check and (reason_check["status"] != "PASS" or payload["reason"]):
        lines.append("  理由：%s" % (payload["reason"] or reason_check["detail"]))
    for row in payload["methods"]:
        lines.append("\n- %s %s [%s]" % (row["method_id"], row["name"], row["status"]))
        for check in row["checks"]:
            if check["status"] == "PASS" and check["check"] in ("method_known",):
                continue
            lines.append("    %-20s %-10s %s" % (check["check"], check["status"], check["detail"]))
        if row["conclusion_boundary"]:
            lines.append("    结论边界：不能支撑 %s" % "、".join(row["conclusion_boundary"]))
    if payload["unknown_methods"]:
        lines.append("\n未知方法 id：%s" % "、".join(payload["unknown_methods"]))
    if payload["unknown_alternates"]:
        lines.append("未知备选方法 id：%s" % "、".join(payload["unknown_alternates"]))
    lines.append("\n没判的：")
    for key, text in payload["not_checked"].items():
        lines.append("  %-14s %s" % (key, text))
    lines.append("\n边界：%s" % payload["boundary"])
    return "\n".join(lines)


def cli_method_check(args: Any) -> int:
    try:
        payload = assess(getattr(args, "question", "") or "",
                         methods=getattr(args, "method", None) or [],
                         reason=getattr(args, "reason", "") or "",
                         have=getattr(args, "have", None) or [],
                         claims=getattr(args, "claim", None) or [],
                         alternates=getattr(args, "alternate", None) or [],
                         domain=getattr(args, "domain", "") or "",
                         stage=getattr(args, "stage", "") or "",
                         decision_impact=getattr(args, "decision_impact", "routine") or "routine")
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render(payload))
    # PASS/UNCHECKED 都算正常 exit：没通过不等于调用出错，调用方读 status。
    return 0 if payload["status"] != "FAIL" else 1
