<p align="center">
  <img src="https://raw.githubusercontent.com/roy-tong/Askovo/main/assets/brand/askovo-logo-600.png" alt="Askovo" width="300">
</p>

<p align="center"><a href="README.md">English</a> | <b>简体中文</b></p>

# Askovo

> [!IMPORTANT]
> **产品线整合公告（2026-12）：** Askovo 的一手用户与市场研究、七节点商业痛点主链、需求验证实验与 IPD 组合决策能力现已整体并入 **[Resovo (`roy-tong/Resovo`)](https://github.com/roy-tong/Resovo)**（[Resovo 产品页](https://roy-tong.github.io/ovo/resovo/)）。命令行继续保留 `askovo` 兼容别名，新研究任务请直接前往 **[Resovo](https://github.com/roy-tong/Resovo)**。

**发现真实需求，验证产品想法。**

开源 AI 实证研究与需求验证服务。组织真实用户研究、检验需求假设，交回证据、反例和可复审的产品决定。

*边界：实证研究与需求验证，不是通用研究报告生成。*

Askovo 是 **[OVO Lab](https://roy-tong.github.io/ovo/en.html)**（*Deliver Outcomes, Not Software Seats*）旗下的实证研究与需求验证引擎。带来一个产品想法、一个假设或一个已上线产品：Askovo 找到真实用户与市场证据，输出哈希锁定的 `product-reasoning.json` 痛点节点供下游增长与买量引擎（Growovo、Folovo、Adovo）消费，并在新证据到达时复审决定。

[OVO Lab 统一官网](https://roy-tong.github.io/ovo/) · [决策重放](https://roy-tong.github.io/Askovo/examples/decision-replay.html) · [快速开始](docs/quickstart.md) · [当前能力](docs/feature-status.md)

**关注研发进展：**[X @elliwoodtong](https://x.com/elliwoodtong) · [加入 OVO Lab Discord](https://discord.gg/UqrM8MCXb)

[![CI](https://github.com/roy-tong/Askovo/actions/workflows/tests.yml/badge.svg)](https://github.com/roy-tong/Askovo/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/askovo)](https://pypi.org/project/askovo/)
[![License](https://img.shields.io/badge/License-MIT-blue)](LICENSE)

## 为什么需要 Askovo

AI 扩大个体职责的速度，快于它扩大专业能力的速度。产品经理现在能独立开发软件，工程师现在能创办公司。但会用 AI，不等于懂得研究市场、判断样本或验证需求。

这就形成了一个**专业能力缺口**：人们被要求做出专业的产品决策，却不具备这些决策所需的专业研究能力。Askovo 的存在就是为了补上这个缺口——把市场研究、用户研究和需求验证，变成任何人都可以委托的服务。

## 问题所在：通用 Agent 能设计研究，Askovo 把证据带回来

当模型已经有足够上下文时，一个看似合理的答案很便宜。真正昂贵的是找到那个不同意的用户、人们已经在用的替代方案、与产品宣传相矛盾的行为，以及那个应该改变研发路线的结果。

研究设计与判断正越来越多地被通用 LLM 覆盖；真实的研究执行、数据获取和需求验证则没有。这正是 Askovo 集中投入的地方。

## 你会得到什么

- **发现真实需求。** 找到真实用户需求，而不只是总结已有信息。
- **理解市场。** 看清用户、竞品、替代方案和尚未满足的需求，并把产品、价格和需求变化放回时间轴。
- **验证假设。** 通过真实研究和实验降低产品决策的不确定性。
- **改善决策。** 把研究转化为产品范围、取舍和资源分配。
- **规划产品组合。** 比较产品、Charter、共享能力和 12 个月路线图。

### 三项研究服务

| 服务 | 从什么开始 | 业务交付 |
| --- | --- | --- |
| **机会研究** | 一个行业、技术或产品想法 | 真实用户问题、现有替代方案、反例和有证据支撑的机会判断 |
| **需求验证** | 一个需求假设或产品概念 | 参与者筛选、本地实验合同、概念/原型观察和明确的验证结果 |
| **产品情报** | 一个已上线产品 | 持久研究 Watch、增量证据，以及对用户、竞品和需求的持续更新 |

第一项服务创造那个关键时刻：**“我发现了一个之前不知道的重要问题。”** 第二项帮助真实决策，第三项让决策保持最新。

## 真实案例：109,429 条评论改变了研发顺序

一个真实研究项目分析了 **8 个社区、24 个月内的 109,429 条去重评论**，把产品顺序从先做专用硬件，改为先验证软件与导出。这是便利样本，不是用户数量，也不是市场份额估计。

好的首个结果会改变团队接下来做什么：发现未知、检验假设、改变或确认决定，并在新证据到来时重新复审。[查看研究方法](docs/product-reasoning.md) · [看一条反例如何改变决定](https://roy-tong.github.io/Askovo/examples/decision-replay.html)。

## 如何工作

宿主 Agent 决定研究路径，Askovo 提供能力和保护研究质量的规则：

1. **框定有投入代价的决定。** 从一个真实选择开始，而不是泛泛的研究提示。
2. **获取缺失的信息。** 采集公开材料，或导入已授权的客户反馈、访谈和产品记录。
3. **挑战答案。** 为每个候选保留原始材料、替代解释和覆盖缺口。
4. **证据不足时验证。** 在适当场景使用参与者筛选和本地实验运行时；公开招募与部署需要单独授权的服务。
5. **交付并复审。** 生成 Decision Brief，记录负责人的选择，并在新证据到来时重新打开。

## 两种开始方式

### 面向 Agent 用户

把研究问题直接交给你的 Agent，不需要准备任务文件或研究配置：

> 我想做一款面向独立开发者的 AI 账单管理产品。帮我研究真实用户需求、竞品和替代方案，验证哪些需求值得做，并给我第一版产品建议。

宿主 Agent 会先复述决策问题、成功标准和授权边界，再启动研究引擎（底层入口为 `askovo do`，无需研究配置）。

### 面向开发者

先跑离线样例：

<!--OVO:askovo-stable-->
```bash
pipx install askovo==2.41.1
askovo demo
```
<!--/OVO:askovo-stable-->

或直接发起一个研究问题试跑：

```bash
askovo do "要不要为小团队重做 onboarding？" --domain software --dry-run
```

针对完整决策任务：

```bash
askovo decide start --input task.json
askovo decide status TASK_ID
askovo decide brief TASK_ID --format md
askovo decide backlog TASK_ID --format md
askovo decide review TASK_ID --by "$USER"
```

在交互终端中，`decide status` 优先展示业务结果、未决事项和下一步。用 `--format json` 获取完整任务与审计状态；非交互输出保持 JSON。

## 集成方式

CLI、Agent Skill 和 MCP 共享同一个研究引擎。可以使用高阶 `decide` 入口，也可以把采集、分析、实验和证据导出组合为原子能力。

- [CLI 参考](docs/cli.md)
- [Agent Skill](skills/askovo/SKILL.md)
- [平台与连接器](docs/connectors.md)

## 质量与信任

- 外部采集基于来源授权；无法访问的来源保留为具名缺口，其余研究继续推进。
- 交付结果区分已观察、已推断和仍未知；模拟用户不进入需求证据。
- `decide review` 是对现有材料的确定性系统质量门禁，输出 pass / needs_work / fail 并指出下一步修复；独立人类审核与证据提升仍是分开的决定。
- 本地实验交付有边界的观察；招募、公开部署和产品验收各有独立回执，可在后续轮次完成。

## 研究方法与产品哲学

Askovo 建立在数十年的研究与产品决策实践之上，而不是一个更好的 Prompt：

| 方法传统 | 对 Askovo 的贡献 |
| --- | --- |
| Nielsen / Ipsos / Kantar | 抽样、代表性、需求真实性 |
| Jobs to be Done | 用户真正想完成的工作 |
| 数字化分析 | 实际行为优于口头表达 |
| 精益创业 / A/B 测试 | 用低成本真实实验检验产品假设 |
| 产品发现 | 把研究转化为产品决策 |
| Deep Research | 自动化大量基础信息工作 |

长期目标是**自主实证研究与需求验证服务**——更接近一个 AI 原生实证研究团队，而不是一个 AI 研究助手。

## 路线图

- **当前可用：** 研究采集与导入、证据溯源、反例复审、Decision Brief、参与者筛选、本地问卷/落地页/原型/日记运行时、研究 Watch 和证明导出。
- **下一步验证：** 真实参与者招募、公开实验托管、更丰富的产品事件来源和持续的宿主研究。
- **仍需用户证明：** 独立首任务成功、同一负责人的第二次决策复审和重复的外部采用。

实现边界见[功能状态](docs/feature-status.md)。

## OVO 产品生态

OVO Lab 是 AI 原生专业服务。我们选择能够充分利用模型能力、但仍需要专业资产、经营状态和履约责任的工作。

- **Verovo** — AI 经济核验与财务运营：把 AI 支出核到实际任务。
- **Growovo** — 收入增长与销售开发：交付合格商机，不是发送量。
- **Askovo** — 实证研究与需求验证：用一手证据验证产品决定。
- **Folovo** — 专业信息与内容运营（early preview）：把持续信息优势变成专业内容。

## 继续了解

- [快速开始](docs/quickstart.md)
- [需求验证指南](https://roy-tong.github.io/Askovo/guides/need-validation.html)
- [产品与商业推理](docs/product-reasoning.md)
- [Decision Brief](docs/decision-brief.md)
- [平台与连接器](docs/connectors.md)
- [CLI 参考](docs/cli.md)
- [Agent Skill](skills/askovo/SKILL.md) · [llms.txt](llms.txt) · [AGENTS.md](AGENTS.md)

Askovo 以 MIT 开源。通过[任务页](https://roy-tong.github.io/Askovo/first-look.html)带来一个有投入代价的产品决定，或在 [GitHub](https://github.com/roy-tong/Askovo/issues) 开一个可复现的 Issue。
