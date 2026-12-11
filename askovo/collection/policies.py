"""Askovo package module: ``askovo.collection.policies``."""
from __future__ import annotations

from typing import Any
from datetime import datetime
import json

from askovo.collection.field_notes import _registry_artifact_path, _resolve_helper_problem, field_notes_catalog
from askovo.core.catalog import platform_index
from askovo.core.paths import FIELD_NOTES_PATH, HERE, _cdp_strategy


STRATEGY_REQUIRED = (
    "id", "name", "when", "invariant", "mechanism", "platforms", "artifacts",
    "verification", "enforcement",
)


COLLECTION_POLICY_REQUIRED = ("access_modes", "budget", "signals", "stop_rules", "sources")


COLLECTION_SIGNAL_LEVELS = ("block", "throttle", "watch")


COLLECTION_SOURCE_GRADES = ("official", "craft", "lead")


COLLECTION_OBSERVED_CONFIDENCE = ("high", "medium", "low")


COLLECTION_PRIORITY_PLATFORMS = ("reddit", "amazon", "kickstarter", "instagram", "youtube")


def strategy_catalog() -> list[dict[str, Any]]:
    """Cross-platform operating strategies (rotation, lanes, quota, cooldowns)."""
    data = field_notes_catalog()
    strategies = data.get("strategies")
    if strategies is None:
        return []
    if not isinstance(strategies, list):
        raise ValueError(f"invalid strategy layer in {FIELD_NOTES_PATH}")
    return [item for item in strategies if isinstance(item, dict)]


def strategy_problems() -> list[str]:
    """Structural problems in the strategy layer (empty means consistent)."""
    problems: list[str] = []
    try:
        data = field_notes_catalog()
        strategies = strategy_catalog()
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return [str(exc)]
    allowed = set(platform_index()) | set((data.get("source_types") or {}).keys()) | {"*"}
    legend = set((data.get("verification_legend") or {}).keys())
    seen: set[str] = set()
    for index, strategy in enumerate(strategies):
        missing = [key for key in STRATEGY_REQUIRED if strategy.get(key) in (None, "", [])]
        if missing:
            problems.append(f"strategy[{index}] missing {', '.join(missing)}")
            continue
        strategy_id = str(strategy["id"])
        if strategy_id in seen:
            problems.append(f"duplicate strategy id: {strategy_id}")
        seen.add(strategy_id)
        platforms = strategy.get("platforms")
        if not isinstance(platforms, list) or not platforms:
            problems.append(f"{strategy_id}: platforms must be a non-empty list")
        else:
            unknown = sorted({str(item) for item in platforms} - allowed)
            if unknown:
                problems.append(f"{strategy_id}: unknown platform(s) {', '.join(unknown)}")
        artifacts = strategy.get("artifacts")
        if not isinstance(artifacts, list) or not artifacts:
            problems.append(f"{strategy_id}: artifacts must be a non-empty list")
        else:
            for artifact in artifacts:
                if not _registry_artifact_path(artifact).is_file():
                    problems.append(f"{strategy_id}: artifact not found: {artifact}")
        helper_problem = _resolve_helper_problem(strategy_id, strategy.get("helper"))
        if helper_problem:
            problems.append(helper_problem)
        verification = strategy.get("verification")
        if not isinstance(verification, dict):
            problems.append(f"{strategy_id}: verification must be an object")
        else:
            status = str(verification.get("status") or "")
            if legend and status not in legend:
                problems.append(f"{strategy_id}: verification status {status!r} not in the legend")
            if not verification.get("date"):
                problems.append(f"{strategy_id}: verification.date is required")
    return problems


def strategy_index() -> dict[str, dict[str, Any]]:
    return {str(item["id"]): item for item in strategy_catalog() if item.get("id")}


def runtime_policy_problems() -> list[str]:
    """Policy layer ↔ runtime code consistency (empty means consistent).

    The registry declares which invariants the runtime enforces
    (``enforcement: runtime``), the helper that enforces each one and the
    per-platform budgets. This gate fails when a declared guard does not
    resolve, when a runtime strategy has no guard, when an operator strategy
    falsely claims one, or when a CDP platform cannot build a policy.
    """
    problems: list[str] = []
    try:
        data = field_notes_catalog()
        strategy = _cdp_strategy()
        strategies = strategy_index()
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
        return [str(exc)]
    section = data.get("runtime_policies")
    if not isinstance(section, dict):
        return ["runtime_policies section is required (see cdp_strategy.policy_problems)"]
    known = sorted(set(platform_index()) | set((data.get("source_types") or {}).keys()))
    problems.extend(strategy.policy_problems(section, known_platforms=known))
    guards = section.get("guards") if isinstance(section.get("guards"), dict) else {}
    for strategy_id, helper in guards.items():
        record = strategies.get(str(strategy_id))
        if record is None:
            problems.append(f"runtime guard {strategy_id!r} is not a declared strategy")
        elif record.get("enforcement") != "runtime":
            problems.append(
                f"{strategy_id}: guarded but enforcement is {record.get('enforcement')!r}"
            )
        helper_problem = _resolve_helper_problem(f"runtime guard {strategy_id}", helper)
        if helper_problem:
            problems.append(helper_problem)
    for strategy_id, record in strategies.items():
        enforcement = record.get("enforcement")
        if enforcement not in ("runtime", "operator"):
            problems.append(f"{strategy_id}: enforcement must be 'runtime' or 'operator'")
        elif enforcement == "runtime" and strategy_id not in guards:
            problems.append(f"{strategy_id}: runtime strategy has no guard in runtime_policies.guards")
        elif enforcement == "operator" and strategy_id in guards:
            problems.append(f"{strategy_id}: operator strategy must not claim a runtime guard")
    for platform, entry in platform_index().items():
        if not entry.get("cdp"):
            continue
        try:
            policy = strategy.policy_for(platform)
        except (ValueError, RuntimeError) as exc:
            problems.append(f"{platform}: cannot build a runtime policy ({exc})")
            continue
        if policy.platform != platform:
            problems.append(f"{platform}: policy platform mismatch ({policy.platform})")
    for name in ("collect_cdp_discord.py", "collect_cdp_kickstarter.py"):
        path = HERE / "connectors" / name
        if not path.is_file():
            problems.append(f"CDP collector missing: {name}")
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except OSError as exc:
            problems.append(f"{name}: cannot read ({exc})")
            continue
        if "cdp_strategy" not in source or "SessionGuard" not in source:
            problems.append(f"{name}: CDP runtime policy is not applied (no cdp_strategy.SessionGuard)")
    return problems


def _policy_day(value: Any) -> datetime | None:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def collection_policy_section() -> dict[str, Any]:
    """The collection-policy layer, or ``{}`` when the registry has none."""
    data = field_notes_catalog()
    section = data.get("collection_policies")
    if section is None:
        return {}
    if not isinstance(section, dict):
        raise ValueError(f"invalid collection_policies section in {FIELD_NOTES_PATH}")
    return section


def collection_policy_catalog() -> dict[str, dict[str, Any]]:
    """Platform id -> collection policy entry."""
    platforms = collection_policy_section().get("platforms")
    if platforms is None:
        return {}
    if not isinstance(platforms, dict):
        raise ValueError(f"invalid collection_policies.platforms in {FIELD_NOTES_PATH}")
    catalog: dict[str, dict[str, Any]] = {}
    for key, value in platforms.items():
        if not isinstance(value, dict):
            raise ValueError(f"collection_policies.platforms[{key!r}] must be an object")
        catalog[str(key)] = value
    return catalog


def collection_policy_for(platform: str, section: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """One platform's policy with the layer's dates attached (``None`` if absent)."""
    section = collection_policy_section() if section is None else section
    platforms = section.get("platforms") if isinstance(section, dict) else None
    if not isinstance(platforms, dict):
        return None
    entry = platforms.get(str(platform))
    if not isinstance(entry, dict):
        return None
    enriched = dict(entry)
    enriched["platform"] = str(platform)
    enriched["generated_at"] = section.get("generated_at")
    enriched["review_by"] = section.get("review_by")
    return enriched


def collection_policy_problems() -> list[str]:
    """Collection-policy consistency (empty means consistent).

    The layer must not invent access: platform ids resolve to the catalog or a
    declared source type, access modes stay inside the catalog's list, every
    blocked platform is excluded with a reason, and no budget may be looser
    than the runtime policy the connectors actually enforce.
    """
    problems: list[str] = []
    try:
        section = collection_policy_section()
        data = field_notes_catalog()
        catalog = platform_index()
        runtime = _cdp_strategy()
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
        return [str(exc)]
    if not section:
        return [f"collection_policies section is missing from {FIELD_NOTES_PATH.name}"]
    if str(section.get("schema_version")) != "1.0":
        problems.append("collection_policies.schema_version must be '1.0'")
    generated = _policy_day(section.get("generated_at"))
    review = _policy_day(section.get("review_by"))
    if generated is None:
        problems.append("collection_policies.generated_at must be YYYY-MM-DD")
    if review is None:
        problems.append("collection_policies.review_by must be YYYY-MM-DD")
    elif generated is not None and review <= generated:
        problems.append("collection_policies.review_by must be later than generated_at")
    levels = section.get("levels")
    if not isinstance(levels, dict):
        problems.append("collection_policies.levels must be an object")
    else:
        unlabelled = [
            level for level in COLLECTION_SIGNAL_LEVELS
            if not str(levels.get(level) or "").strip()
        ]
        if unlabelled:
            problems.append(f"collection_policies.levels missing {', '.join(unlabelled)}")

    blocked = {pid for pid, item in catalog.items() if item.get("decision") == "blocked"}
    excluded = section.get("excluded")
    excluded_ids: set[str] = set()
    if not isinstance(excluded, list):
        problems.append("collection_policies.excluded must be a list")
    else:
        for index, item in enumerate(excluded):
            if not isinstance(item, dict):
                problems.append(f"collection_policies.excluded[{index}] must be an object")
                continue
            pid = str(item.get("platform") or "")
            if not pid:
                problems.append(f"collection_policies.excluded[{index}] missing platform")
                continue
            excluded_ids.add(pid)
            if not str(item.get("reason") or "").strip():
                problems.append(f"collection_policies.excluded[{index}] ({pid}) missing reason")
            if pid not in blocked:
                problems.append(
                    f"collection_policies.excluded {pid} is not blocked in the platform catalog"
                )
    uncovered = sorted(blocked - excluded_ids)
    if uncovered:
        problems.append(
            "blocked platforms have no exclusion note: " + ", ".join(uncovered)
        )

    platforms = section.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        problems.append("collection_policies.platforms must be a non-empty object")
        return problems
    declared = set((data.get("source_types") or {}).keys())
    known = set(catalog) | declared
    for platform, entry in platforms.items():
        pid = str(platform)
        label = f"collection_policies.platforms[{pid!r}]"
        if pid not in known:
            problems.append(f"{label} is not a catalog platform or source type")
        if not isinstance(entry, dict):
            problems.append(f"{label} must be an object")
            continue
        missing = [key for key in COLLECTION_POLICY_REQUIRED if entry.get(key) in (None, "", [], {})]
        if missing:
            problems.append(f"{label} missing {', '.join(missing)}")
            continue
        catalog_entry = catalog.get(pid) or {}
        allowed_modes = {str(mode) for mode in catalog_entry.get("access_modes", [])}
        modes = entry.get("access_modes")
        if not isinstance(modes, list) or not modes:
            problems.append(f"{label}: access_modes must be a non-empty list")
        else:
            unknown = sorted({str(mode) for mode in modes} - allowed_modes)
            if unknown:
                problems.append(
                    f"{label}: access_modes outside the platform catalog: {', '.join(unknown)}"
                )
        budget = entry.get("budget")
        numbers: dict[str, float] = {}
        if not isinstance(budget, dict):
            problems.append(f"{label}: budget must be an object")
        else:
            for key in ("cadence_seconds", "session_minutes", "budget_fraction"):
                value = budget.get(key)
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    problems.append(f"{label}: budget.{key} must be a number")
                    continue
                numbers[key] = float(value)
            if "cadence_seconds" in numbers and numbers["cadence_seconds"] < 1:
                problems.append(f"{label}: budget.cadence_seconds must be >= 1")
            if "session_minutes" in numbers and numbers["session_minutes"] < 1:
                problems.append(f"{label}: budget.session_minutes must be >= 1")
            if "budget_fraction" in numbers and not 0 < numbers["budget_fraction"] <= 1:
                problems.append(f"{label}: budget.budget_fraction must be in (0, 1]")
            if len(numbers) == 3:
                try:
                    enforced = runtime.policy_for(pid)
                except (ValueError, RuntimeError) as exc:
                    problems.append(f"{label}: cannot read the runtime policy ({exc})")
                else:
                    if numbers["cadence_seconds"] < enforced.cadence_seconds - 1e-9:
                        problems.append(
                            f"{label}: cadence_seconds {numbers['cadence_seconds']:g} is looser "
                            f"than the runtime policy ({enforced.cadence_seconds:g})"
                        )
                    if numbers["session_minutes"] > enforced.session_minutes + 1e-9:
                        problems.append(
                            f"{label}: session_minutes {numbers['session_minutes']:g} is looser "
                            f"than the runtime policy ({enforced.session_minutes:g})"
                        )
                    if numbers["budget_fraction"] > enforced.budget_fraction + 1e-9:
                        problems.append(
                            f"{label}: budget_fraction {numbers['budget_fraction']:g} is looser "
                            f"than the runtime policy ({enforced.budget_fraction:g})"
                        )
        signals = entry.get("signals")
        if not isinstance(signals, list) or not signals:
            problems.append(f"{label}: signals must be a non-empty list")
        else:
            seen: set[str] = set()
            for index, signal in enumerate(signals):
                if not isinstance(signal, dict):
                    problems.append(f"{label}: signals[{index}] must be an object")
                    continue
                sid = str(signal.get("id") or "")
                if not sid:
                    problems.append(f"{label}: signals[{index}] missing id")
                    continue
                if sid in seen:
                    problems.append(f"{label}: duplicate signal id {sid}")
                seen.add(sid)
                if str(signal.get("level")) not in COLLECTION_SIGNAL_LEVELS:
                    problems.append(
                        f"{label}: signal {sid} level must be one of "
                        f"{'/'.join(COLLECTION_SIGNAL_LEVELS)}"
                    )
                for key in ("detect", "action"):
                    if not str(signal.get(key) or "").strip():
                        problems.append(f"{label}: signal {sid} missing {key}")
            if not any(str(item.get("level")) == "block" for item in signals if isinstance(item, dict)):
                problems.append(f"{label}: needs at least one block-level signal")
        stop_rules = entry.get("stop_rules")
        if not isinstance(stop_rules, list) or not stop_rules:
            problems.append(f"{label}: stop_rules must be a non-empty list")
        sources = entry.get("sources")
        if not isinstance(sources, list) or not sources:
            problems.append(f"{label}: sources must be a non-empty list")
        else:
            grades: set[str] = set()
            for index, source in enumerate(sources):
                if not isinstance(source, dict):
                    problems.append(f"{label}: sources[{index}] must be an object")
                    continue
                grade = str(source.get("grade") or "")
                if grade not in COLLECTION_SOURCE_GRADES:
                    problems.append(
                        f"{label}: sources[{index}] grade must be one of "
                        f"{'/'.join(COLLECTION_SOURCE_GRADES)}"
                    )
                else:
                    grades.add(grade)
                if _policy_day(source.get("as_of")) is None:
                    problems.append(f"{label}: sources[{index}] as_of must be YYYY-MM-DD")
                for key in ("url", "claim"):
                    if not str(source.get(key) or "").strip():
                        problems.append(f"{label}: sources[{index}] missing {key}")
            if sources and not grades & {"official", "craft"}:
                problems.append(f"{label}: sources need at least one official or craft source")
        observed = entry.get("observed")
        if observed is None:
            problems.append(f"{label}: observed must be present (may be empty)")
        elif not isinstance(observed, list):
            problems.append(f"{label}: observed must be a list")
        else:
            seen_observed: set[str] = set()
            floor = numbers.get("cadence_seconds")
            for index, item in enumerate(observed):
                if not isinstance(item, dict):
                    problems.append(f"{label}: observed[{index}] must be an object")
                    continue
                oid = str(item.get("id") or "")
                tag = f"observed {oid}" if oid else f"observed[{index}]"
                if not oid:
                    problems.append(f"{label}: observed[{index}] missing id")
                elif oid in seen_observed:
                    problems.append(f"{label}: duplicate observed id {oid}")
                else:
                    seen_observed.add(oid)
                for key in ("claim", "threshold"):
                    if not str(item.get(key) or "").strip():
                        problems.append(f"{label}: {tag} missing {key}")
                confidence = str(item.get("confidence") or "")
                if confidence not in COLLECTION_OBSERVED_CONFIDENCE:
                    problems.append(
                        f"{label}: {tag} confidence must be one of "
                        f"{'/'.join(COLLECTION_OBSERVED_CONFIDENCE)}"
                    )
                if _policy_day(item.get("as_of")) is None:
                    problems.append(f"{label}: {tag} as_of must be YYYY-MM-DD")
                window = item.get("window_seconds")
                if window is not None and (
                    not isinstance(window, int) or isinstance(window, bool) or window < 0
                ):
                    problems.append(
                        f"{label}: {tag} window_seconds must be a non-negative integer or null"
                    )
                suggested = item.get("suggested_cadence_seconds")
                if suggested is not None:
                    if not isinstance(suggested, (int, float)) or isinstance(suggested, bool):
                        problems.append(
                            f"{label}: {tag} suggested_cadence_seconds must be a number or null"
                        )
                    elif floor is not None and suggested < floor - 1e-9:
                        problems.append(
                            f"{label}: {tag} suggests {float(suggested):g}s, faster than the budget "
                            f"({floor:g}s) — experience values may only slow a run down"
                        )
                urls = item.get("source_urls")
                if not isinstance(urls, list) or not urls:
                    problems.append(f"{label}: {tag} source_urls must be a non-empty list")
                else:
                    for url_index, url in enumerate(urls):
                        if not str(url or "").startswith(("http://", "https://")):
                            problems.append(
                                f"{label}: {tag} source_urls[{url_index}] must be an http(s) URL"
                            )
        if "unverified" not in entry:
            problems.append(f"{label}: unverified must be present (may be empty)")
        elif not isinstance(entry.get("unverified"), list):
            problems.append(f"{label}: unverified must be a list")
    absent = [pid for pid in COLLECTION_PRIORITY_PLATFORMS if pid not in platforms]
    if absent:
        problems.append(
            "priority platforms have no collection policy: " + ", ".join(absent)
        )
    return problems


def collection_policies_markdown(platforms: list[str] | None = None) -> str:
    """Render the collection policy cards for the selected platforms."""
    section = collection_policy_section()
    catalog = collection_policy_catalog()
    if platforms is None:
        selected = list(catalog)
    else:
        selected = [str(item) for item in platforms if str(item).strip()]
    selected = [item for item in dict.fromkeys(selected) if item in catalog]
    review_by = section.get("review_by") or "未标注"
    if not selected:
        return (
            "# Askovo 采集策略卡\n\n"
            "> 本次选择里没有可采集策略（目录里 blocked 的平台没有策略卡）。\n"
        )
    lines = [
        "# Askovo 采集策略卡",
        "",
        f"> 策略是**预算**，不是访问许可：能否采集由 `platform-catalog.json` 的 access decision、"
        f"study scope 与已获批 URL 决定。下次复核：**{review_by}**。"
        "挑战页只被动等待或人工完成；不绕过、不伪造指纹、不用代理池、不养马甲、不做 AI 人性化。",
        "",
        "| 平台 | 访问方式 | 站点间隔 | 会话上限 | 预算 | block 信号 | 停止规则 |",
        "|---|---|---|---|---|---|---|",
    ]
    for platform in selected:
        policy = catalog[platform]
        budget = policy.get("budget") or {}
        modes = "、".join(str(mode) for mode in policy.get("access_modes", []))
        blocks = [
            str(signal.get("id"))
            for signal in policy.get("signals", [])
            if str(signal.get("level")) == "block"
        ]
        lines.append(
            f"| `{platform}` | {modes} | {budget.get('cadence_seconds', '')}s | "
            f"{budget.get('session_minutes', '')} min | "
            f"{float(budget.get('budget_fraction') or 0):.0%} | "
            f"{'、'.join(blocks)} | {len(policy.get('stop_rules') or [])} 条 |"
        )
    for platform in selected:
        policy = catalog[platform]
        budget = policy.get("budget") or {}
        lines.extend([
            "",
            f"## {platform}",
            "",
            f"- 访问方式：{'、'.join(str(mode) for mode in policy.get('access_modes', []))}",
            f"- 预算：站点间隔 {budget.get('cadence_seconds', '')}s；"
            f"会话上限 {budget.get('session_minutes', '')} min；"
            f"量级取计划量的 {float(budget.get('budget_fraction') or 0):.0%}",
        ])
        if policy.get("note"):
            lines.append(f"- 备注：{policy['note']}")
        counts = {"high": 0, "medium": 0, "low": 0}
        for item in policy.get("observed") or []:
            confidence = str(item.get("confidence") or "")
            if confidence in counts:
                counts[confidence] += 1
        total = sum(counts.values())
        if total:
            lines.append(
                f"- 社区经验：{total} 条"
                f"（high {counts['high']} / medium {counts['medium']} / low {counts['low']}）"
                "；经验值只用来放慢节奏和提前熔断，low 不进自动门禁"
            )
        lines.extend(["", "| 信号 | 级别 | 检测 | 动作 |", "|---|---|---|---|"])
        for signal in policy.get("signals", []):
            lines.append(
                f"| `{signal.get('id')}` | {signal.get('level')} | "
                f"{signal.get('detect')} | {signal.get('action')} |"
            )
        lines.extend(["", "**停止规则**", ""])
        for rule in policy.get("stop_rules", []):
            lines.append(f"- {rule}")
        lines.extend(["", "**来源**", ""])
        for source in policy.get("sources", []):
            lines.append(
                f"- [{source.get('grade')} {source.get('as_of')}] {source.get('url')} — "
                f"{source.get('claim')}"
            )
        unverified = policy.get("unverified") or []
        if unverified:
            lines.extend(["", "**未核**", ""])
            for item in unverified:
                lines.append(f"- {item}")
    lines.extend([
        "",
        "## 不做",
        "",
        "- 验证码/挑战页绕过（含打码与人工打码服务）；",
        "- 浏览器指纹伪造（含 stealth 补丁与 UA 伪装）；",
        "- 代理池/住宅代理轮换；",
        "- 多账号马甲矩阵；",
        "- 「AI 人性化」行为模拟（随机延迟、鼠标轨迹、拟人打字）。",
        "",
        "口径与判据见 `skills/askovo/references/collection-strategy.md`；"
        "机器可读在 `skills/askovo/assets/platform-field-notes.json` 的 `collection_policies`，"
        "`askovo doctor` 校验。",
        "",
    ])
    return "\n".join(lines)


def strategies_for(platforms: list[str] | tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    """Strategies that apply to the given platforms (``*`` always applies)."""
    wanted = {str(item) for item in (platforms or [])}
    selected: list[dict[str, Any]] = []
    for strategy in strategy_catalog():
        strategy_platforms = {str(item) for item in strategy.get("platforms", [])}
        if not wanted or "*" in strategy_platforms or strategy_platforms & wanted:
            selected.append(strategy)
    return selected


def strategies_markdown(strategies: list[dict[str, Any]] | None = None,
                        platforms: list[str] | None = None) -> str:
    """Render the cross-platform operating strategies as a method table."""
    selected = strategies_for(platforms) if strategies is None else strategies
    lines = [
        "# Askovo 多平台采集策略",
        "",
        "> 策略是**经验**，不是许可：轮转降低的是每个站点感知到的频率，不绕过平台限制；"
        "挑战页只被动等待或人工完成，登录会话仅由用户手工完成，身份/代理不轮换。",
        "",
        "| 策略 | 何时用 | 不变量（不能破的约束） | 机制 | 验证 |",
        "|---|---|---|---|---|",
    ]
    for strategy in selected:
        verification = strategy.get("verification") or {}
        lines.append(
            f"| **{strategy.get('name')}** (`{strategy.get('id')}`) | {strategy.get('when')} | "
            f"{strategy.get('invariant')} | {strategy.get('mechanism')} | "
            f"{verification.get('status', '')}（{verification.get('date', '')}） |"
        )
    lines.extend([
        "",
        "## 怎么用",
        "",
        "- 规划时：`askovo platforms \"<需求>\" --strategies` 按推荐平台取策略；",
        "- 调度时：`connectors/rotation.py` 的 `RotationScheduler` 强制每站点最小间隔、"
        "429/422 冷却、日配额与会话冷却（掉线等人工重登）；",
        "- 收尾时：策略与不变量补进 `skills/askovo/assets/platform-field-notes.json` 的 "
        "`strategies` 段并声明 `enforcement`（`askovo doctor` 校验必填字段、产物、helper 与 "
        "runtime guard 引用）。",
        "",
    ])
    return "\n".join(lines)


def runtime_policies_markdown(platforms: list[str] | None = None) -> str:
    """Render the enforced per-platform CDP runtime budgets."""
    strategy = _cdp_strategy()
    catalog = platform_index()
    registry = field_notes_catalog()
    declared = set((registry.get("source_types") or {}).keys())
    if platforms:
        selected = [str(item) for item in platforms if str(item).strip()]
    else:
        selected = [str(item) for item, entry in catalog.items() if entry.get("cdp")]
        selected += [item for item in declared if item in (registry.get("runtime_policies") or {}).get("platforms", {})]
    if not selected:
        return (
            "# Askovo CDP 运行时策略\n\n"
            "> 本次选择里没有 CDP 平台；运行时策略只约束 CDP 可见页通道"
            "（`cdp: true` 的平台或已声明的 source type）。\n"
        )
    lines = [
        "# Askovo CDP 运行时策略",
        "",
        "> 这些是**运行时预算**，不是访问许可：平台目录、study scope、Design gate、"
        "人工 ack 与获批 URL 才决定能否采集；策略只约束「怎么碰」，不绕过任何限制。",
        "",
        "| 平台 | 站点最小间隔 | 会话上限 | 超时熔断 | 单 cell goto | 预算系数 | 需登录 | 模式互斥 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for platform in dict.fromkeys(selected):
        policy = strategy.policy_for(platform)
        lines.append(
            f"| `{platform}` | {policy.cadence_seconds:g}s | {policy.session_minutes:g} min | "
            f"{policy.timeout_cooldown_minutes:g} min | {policy.max_gotos_per_cell} | "
            f"{policy.budget_fraction:.0%} | {'是' if policy.requires_session else '否'} | "
            f"{'、'.join(policy.exclusive_modes)} |"
        )
    lines.extend([
        "",
        "## 执行口径",
        "",
        "- **超时=熔断**：任何 timeout/abort 后停止接触该平台至少「超时熔断」时长；"
        "不诊断、不截图、不重试——撕裂的输入流本身就是自动化签名；",
        "- **一个 cell 一次 goto**：导航→校验→采集在同一 cell 内完成；`reload()` 默认禁止；",
        "- **会话限时**：登录态采集到「会话上限」即停，人工登出后再开新一段；掉线只由人工重登；",
        "- **预算留头**：cell 预算按「预算系数」打折（Discord 60%，其余 70%），宁可少采；",
        "- **模式互斥**：同一段会话里不混用「模式互斥」列出的模式（如邀请加入与频道抓取）；",
        "- **空渲染=不支持的栈**：200 + 空标题 + 空正文不是挑战页、也不是空语料，换同垂类信源；",
        "- **挑战页只被动等待或人工完成**，不求解、不伪造、不换身份。",
        "",
        "机器可读：`askovo platforms \"<需求>\" --json` 的每个 CDP 平台带 `runtime_policy`；"
        "实现见 `connectors/cdp_strategy.py`（`SessionGuard`），"
        "`python3 connectors/cdp_strategy.py --selftest` 离线自检。",
        "",
    ])
    return "\n".join(lines)
