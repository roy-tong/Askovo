"""Askovo package module: ``askovo.core.instruments``."""
from __future__ import annotations

from typing import Any
from pathlib import Path

from askovo.core.paths import _write_if_missing, load_json


INSTRUMENT_RULES = {
    "interview-guide.md": ("discovery-interview", "contextual-inquiry", "diary-study", "survey-ua", "panel-repeat"),
    "observation-sheet.csv": ("contextual-inquiry", "prototype-usability", "clinic-static", "clinic-dynamic", "naturalistic-driving"),
    "task-script.md": ("prototype-usability", "task-analysis", "accessibility-eval"),
    "concept-test.md": ("concept-test", "packaging-test", "clinic-static", "kano"),
    "sensory-protocol.md": ("clt", "hut"),
    "pricing-questionnaire.md": ("pricing-vw", "pricing-gg", "conjoint", "maxdiff"),
    "beta-protocol.md": ("beta-soak", "telemetry-monitoring", "ab-test", "analytics-cohort"),
    "field-protocol.md": ("driving-simulator", "closed-course", "on-road", "naturalistic-driving"),
    "test-matrix.csv": ("lab-bench", "desk-secondary-research"),
    "rma-review.csv": ("rma-review",),
    "shelf-test.md": ("shelf-test", "price-promo-test"),
    "accessibility-checklist.md": ("accessibility-eval",),
    "expert-review.md": ("expert-review",),
}


def _instrument_content(name: str, study: dict[str, Any], route: dict[str, Any]) -> str:
    title = study.get("title", "")
    domain = route.get("domain_label", "")
    stage = route.get("stage_label", "")
    if name.endswith(".csv"):
        if name == "observation-sheet.csv":
            return (
                "session_id,participant_role,scene,task,step,observation,quote,artifact,friction,timestamp,consent\n"
            )
        if name == "test-matrix.csv":
            return "test_id,protocol,variant,metric,threshold,lab_or_bench,report_ref,status\n"
        if name == "rma-review.csv":
            return "case_id,sku,batch,channel,use_days,reason_code,repair_action,nff,evidence_ref\n"
    if name == "interview-guide.md":
        return f"""# 访谈提纲：{title}

- 产品：{domain}；阶段：{stage}
- 决策问题：{study['decision']['question']}
- 目标角色：待确认（覆盖使用者、购买者/决策者、流失/替代者）

## 开场
- 目的、录音/记录授权、可随时退出、无对错。

## 最近一次真实事件
1. 请回忆最近一次 [场景]，当时发生了什么？
2. 你原本想完成什么？做到哪一步？
3. 你用了什么替代方案？为什么？
4. 最麻烦/最花时间/最担心的点是什么？后果是什么？
5. 如果问题不解决，会发生什么？

## 方案反应（如适用）
6. 你如何理解这个方案？哪里不清楚？
7. 它和现有做法相比，你会保留/放弃什么？
8. 什么条件下你会尝试？什么条件下不会？

## 收尾
- 反例：有没有人/场景不适用？
- 下一步：最便宜的验证是什么？
"""
    if name == "task-script.md":
        return f"""# 任务脚本：{title}

## 任务（按真实顺序，不提示操作）
- T1：
- T2：
- T3：

## 观察
- 是否独立完成；耗时；错误；求助；恢复；情绪/负担
- 出声思维；不引导；主持人只复述问题

## 成功规则
- 成功：
- 部分成功：
- 失败：

## 事后
- 逐任务 SEQ（1–7）
- 最卡的一步与原因
"""
    if name == "concept-test.md":
        return f"""# 概念/包装测试：{title}

- 刺激物版本：
- 随机/平衡顺序：
- 先理解后偏好：理解 → 相关性 → 独特性 → 取舍 → 购买意愿（标注“自述”）
- 与替代方案比较：
- 开放问题：哪里不可信/不清楚？
- 边界：概念胜出不等于实物喜好，购买意愿不换算销量。
"""
    if name == "sensory-protocol.md":
        return f"""# 感官/使用测试协议：{title}

## 样品与设计
- 样品编码、批次、制备、温度、份量
- 盲法/品牌信息、随机/平衡顺序、清洗/间隔
- 单一样品 / 成对 / 序列单一：

## 消费者喜好
- 9 点喜好量表；偏好排序；理由
- 不能证明性能、功效或安全

## HUT 日记
- 使用频率、用量、场景、弃用原因、不良体验
- 免费样品继续使用不等于复购
"""
    if name == "pricing-questionnaire.md":
        return f"""# 价格研究问卷：{title}

## 说明
- 明确产品/规格/竞品/渠道；随机价格；不诱导。
- 声明性价格不等于真实支付。

## Van Westendorp（如使用）
1. 多少钱算太便宜，以至于你怀疑质量？
2. 多少钱算便宜？
3. 多少钱算贵，但仍会考虑？
4. 多少钱算太贵，不会考虑？

## Gabor-Granger（如使用）
- 随机展示价格 P1/P2/P3；购买可能性 1–5。

## 联合分析（如使用）
- 属性与水平：
- 竞争集与“不选”：
- 模型假设与样本理由：
"""
    if name == "beta-protocol.md":
        return f"""# Beta / 遥测协议：{title}

- 版本/固件/OS/App：
- 参与者与招募偏差：
- 数据清单、授权、去标识、保留期：
- 事件与暴露分母：
- 崩溃/功耗/兼容/回归门槛：
- 退出、回滚、紧急停测：
- 边界：志愿者不等于全量；无报告不等于无问题。
"""
    if name == "field-protocol.md":
        return f"""# 现场/驾驶研究协议：{title}

- 环境：模拟器 / 封闭场地 / 实际道路 / 自然驾驶
- 车辆/设备与版本：
- 任务与场景：
- 安全审批、保险、路线、天气、限速、安全员、中止规则：
- 数据：位置/音视频/乘客/路人最小化与保留期：
- 边界：本协议不构成安全认证；零事件不等于安全。
"""
    if name == "shelf-test.md":
        return f"""# 货架/价格促销测试：{title}

- 真实/仿真货架；价格、库存、陈列一致
- 随机位置/陈列图；门店或人随机
- 指标：发现率、查找时间、选择份额、增量销量/毛利
- 混杂：缺货、店周聚类、促销、季节性
- 边界：模拟选择不等于实销；销量同增不等于增量。
"""
    if name == "accessibility-checklist.md":
        return f"""# 无障碍检查：{title}

- 覆盖：视觉、听觉、运动、认知、老年、临时障碍
- 辅助技术：屏幕阅读、放大、语音、开关、键盘
- 任务：核心任务能否独立完成；拒绝权限后的路径
- 人工检查 + 真实用户 + 标准对照（WCAG 等）
- 边界：自动扫描/合规不等于整机可用。
"""
    if name == "expert-review.md":
        return f"""# 专家红队审阅：{title}

- 每条结论：证据 id、证据类型、样本、版本、适用边界
- 反例：谁不适用？什么情况下结论相反？
- 跨层推断：需求/体验/性能/商业/安全是否混用？
- 会被问的 8 个问题与回答边界
- 输出：可说 / 不可说 / 补证 / 阻断项
"""
    return f"""# 授权与记录说明：{title}

- 研究目的与用途：
- 记录方式（笔记/录音/录像/日志）与范围：
- 自愿参与、可随时退出、不提供无关敏感信息：
- 数据访问、保留期、删除方式：
- 联系人：
"""


def generate_instruments(study_dir: Path) -> list[str]:
    study_dir = study_dir.resolve()
    study = load_json(study_dir / "study.json")
    route = study.get("route") or {}
    selected = set(study.get("selected_methods", []))
    out_dir = study_dir / "01-sources" / "instruments"
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, methods_for_file in INSTRUMENT_RULES.items():
        if selected.intersection(methods_for_file):
            if _write_if_missing(out_dir / name, _instrument_content(name, study, route)):
                written.append(name)
    if _write_if_missing(out_dir / "consent.md", _instrument_content("consent.md", study, route)):
        written.append("consent.md")
    return written
