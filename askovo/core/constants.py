"""Askovo package module: ``askovo.core.constants``."""
from __future__ import annotations

from askovo.chain.schema import REASONING_NODES


STAGES = (
    "discovery",
    "concept",
    "prototype",
    "validation",
    "pricing",
    "prelaunch",
    "postlaunch",
    "audit",
)


INTENTS = ("route", "plan", "instruments", "import", "sources", "collect", "analyze", "audit", "deliver")


CLAIM_TYPES = ("need", "acceptance", "usability", "performance", "commercial", "safety")


DELIVERY_AUDIENCES = (
    "product_manager",
    "user_researcher",
    "user_operations",
    "market_researcher",
    "market_analyst",
    "requirements_analyst",
    "business_analyst",
    "fullstack_developer",
)


REASONING_STAGE_FOCUS = {
    "discovery": ("scene", "user", "pain", "need"),
    "concept": ("need", "feature"),
    "prototype": ("feature", "product"),
    "validation": ("feature", "product"),
    "pricing": ("product", "business"),
    "prelaunch": ("product", "business"),
    "postlaunch": REASONING_NODES,
    "audit": REASONING_NODES,
}


RESEARCH_MODES = ("discover", "validate", "optimize")


RESEARCH_MODE_LABELS = {
    "discover": "机会发现",
    "validate": "假设验证",
    "optimize": "产品迭代",
}


RESEARCH_MODE_BY_STAGE = {
    "discovery": "discover",
    "concept": "discover",
    "prototype": "validate",
    "validation": "validate",
    "pricing": "validate",
    "prelaunch": "validate",
    "postlaunch": "optimize",
    "audit": "optimize",
}


RESEARCH_MODE_KEYWORDS = {
    "discover": (
        "机会",
        "发现",
        "创业",
        "新想法",
        "新点子",
        "新业务",
        "新品类",
        "从0到1",
        "从零到一",
        "市场空白",
        "空白市场",
        "未满足",
        "切入",
        "idea",
        "opportunity",
        "discover",
        "startup",
        "new product",
        "from scratch",
    ),
    "validate": (
        "验证",
        "假设",
        "待验证",
        "证伪",
        "是否成立",
        "能不能成立",
        "支持证据",
        "反证",
        "反例",
        "试点",
        "beta",
        "pilot",
        "hypothesis",
        "validate",
        "validation",
        "falsif",
    ),
    "optimize": (
        "优化",
        "迭代",
        "诊断",
        "改进",
        "下降",
        "下滑",
        "转化",
        "留存",
        "流失",
        "续费",
        "复购",
        "漏斗",
        "现有产品",
        "已有产品",
        "现有功能",
        "下一轮",
        "产品迭代",
        "上线后",
        "churn",
        "retention",
        "conversion",
        "funnel",
        "optimize",
        "improve",
        "iteration",
        "decline",
    ),
}


RESEARCH_MODE_BOUNDARY = (
    "入口只决定先回答什么，不豁免七节点的证据要求；上游未验证前只能作为假设，不能当作事实。"
)


STAGE_HINTS = (
    ("audit", ("审计", "评估报告", "证据够不够", "能不能支持", "看看这份", "review")),
    ("pricing", ("定价", "价格", "付费", "收费", "多少钱", "willingness to pay", "price")),
    ("prelaunch", ("上线前", "发布前", "预发布", "上市前", "开售前", "公测前", "prelaunch", "pre-launch", "go-live")),
    ("postlaunch", ("上市后", "复购", "留存", "流失", "退货", "售后", "维修", "rma", "churn")),
    ("discovery", ("值不值得", "要不要做", "是否值得", "该不该做", "需求是什么", "机会在哪")),
    ("validation", ("验证", "测试", "试验", "beta", "试点", "发布门槛", "soak", "pilot")),
    ("prototype", ("原型", "样机", "可用性", "任务", "安装", "握持", "佩戴", "交互", "prototype")),
    ("concept", ("概念", "包装", "外观", "方案", "卖点", "配置", "concept")),
    ("discovery", ("发现", "需求", "值不值得", "机会", "访谈", "场景", "用户是谁", "discovery")),
)


RISK_RULES = (
    ("road_test", (
        "开放道路", "实车路测", "上路测试", "道路试验", "道路测试", "真实道路", "实车测试",
        "路测", "驾驶分心", "分心驾驶", "试驾测试",
        "on-road", "road test", "road-test", "public road", "test drive",
        "driver distraction", "driving distraction", "behind the wheel",
    )),
    ("food_ingest", ("试吃", "试喝", "摄入", "食用测试", "吃下去", "food ingestion", "ingest", "taste test", "eating", "drinking")),
    ("skin_contact", ("皮肤接触", "涂抹", "上脸", "斑贴", "skin contact", "skin-contact", "topical", "patch test", "on-skin")),
    ("minors", ("儿童", "未成年", "小学生", "幼儿", "children", "child", "minor", "underage", "pediatric")),
    ("sensitive_data", ("健康数据", "生物特征", "位置轨迹", "家庭影像", "医疗记录", "health data", "biometric", "location history", "medical record")),
    ("destructive_test", ("跌落测试", "破坏性", "拆解测试", "针刺", "drop test", "destructive test", "teardown", "nail penetration")),
    ("production_logs", ("生产日志", "全量日志", "用户遥测", "生产环境数据", "production logs", "production data", "user telemetry")),
    ("home_recording", ("入户录像", "家庭录像", "家中拍摄", "home recording", "in-home video", "household recording")),
    ("bystander_recording", ("路人拍摄", "旁观者录像", "公共场所录像", "bystander recording", "public recording")),
    ("electrical_thermal", ("电池测试", "高温测试", "充电异常", "市电测试", "热失控", "battery test", "thermal runaway", "mains voltage", "high temperature test")),
    ("moving_parts", ("机械臂", "运动部件", "夹伤", "旋转叶片", "高扭矩", "moving parts", "pinch point", "rotating blade")),
    ("simulator_sickness", ("晕动症", "模拟器眩晕", "vr眩晕", "驾驶模拟器", "simulator sickness", "motion sickness", "cybersickness")),
    ("public_material_licensing", ("公开素材授权", "版权许可", "商用授权", "public material licensing", "copyright clearance", "third-party license")),
)

# Single source of truth derived from RISK_RULES (never drifts).
HIGH_RISK_FLAGS = frozenset(flag for flag, _ in RISK_RULES)


PUBLIC_COMMUNITY_BOUNDARY = (
    "公开社区是发言者自选择的便利样本，只能描述本语料，不能推总体发生率、市场规模或真实付费。"
)


INTERVIEW_BOUNDARY = "访谈用于理解场景、机制与反例，不能推市场规模或总体比例。"


PRICE_EXPERIMENT_BOUNDARY = (
    "公开评论、购买意向和竞品标价都不能证明本品真实付费；优先真实报价、可拒绝的付费试点或交付实验。"
)


SELECTION_BIAS_FIELDS = [
    "target_population",
    "recruitment_frame",
    "exposure_rule",
    "invited_count",
    "responded_count",
    "offer_accepted_count",
    "paid_count",
    "delivered_count",
    "nonresponse_and_attrition",
    "known_confounders",
]


QUESTION_SHAPES: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("churn-and-funnel",
     "行为、流失与漏斗",
     ("激活率", "激活", "流失", "留存", "转化率", "漏斗", "复购率", "回访",
      "activation", "churn", "retention", "funnel", "drop-off", "dropoff", "cohort"),
     ("analytics-cohort", "telemetry-monitoring")),
    ("competitor-change",
     "竞品与品类变化",
     ("竞品", "竞争对手", "对手", "对标", "同类产品", "竞争格局",
      "competitor", "competitive", "rival", "alternative product"),
     ("desk-secondary-research", "expert-review")),
    ("voice-of-customer",
     "用户抱怨与体验问题",
     ("体验问题", "不满", "吐槽", "投诉", "差评", "工单", "客服记录", "用户反馈",
      "complaint", "ticket", "support record", "negative review"),
     ("rma-review", "desk-secondary-research")),
    ("feature-priority",
     "功能优先级",
     ("先做哪个", "做哪个功能", "优先级", "排序", "取舍", "选哪个方向",
      "which feature", "priorit", "rank the features"),
     ("maxdiff", "kano")),
    ("willingness-to-pay",
     "付费意愿",
     ("付费", "价格", "定价", "成交", "报价", "续费", "涨价",
      "purchase", "pricing", "payment", "paid", "willingness to pay"),
     ("price-promo-test", "pricing-gg")),
    ("market-opportunity",
     "市场机会与替代方案",
     ("有没有机会", "市场机会", "值得做", "值不值得", "进入这个市场", "市场空白",
      "market opportunity", "worth entering", "is there demand"),
     ("desk-secondary-research", "contextual-inquiry")),
)
