# 产品组合研究（IPD）

产品组合研究回答的不是「单个产品该做什么功能」，而是「多个产品之间如何分配资源、哪些市场值得进入、哪些能力可以共享、未来 12 个月先做什么」。

它把 IPD 的四个视角落成一个可校验的 study 工件：

| IPD 视角 | 工件区块 | 回答 |
|---|---|---|
| Market Management | `markets` | 进入什么市场、买方是谁、购买过程与竞争边界 |
| Portfolio Management | `products`、`capabilities` | 产品组合、共享能力、投资排序 |
| Customer Requirements | `requirements` | 客户分群、JTBD、痛点、需求优先级 |
| Product Development | `roadmap`、`decisions` | 产品 Charter、能力缺口、路线图、组合决策 |

## 什么时候用

- 多产品/多业务线需要排投资优先级。
- 进入新市场前，需要比较市场、客户、竞争和产品边界。
- 需要给每个产品写 Product Charter（定位、目标客户、价值、边界、投资假设）。
- 需要判断哪些能力共享、哪些能力重复建设。
- 需要把组合判断写成可复审的决策资产，而不是一份战略 PPT。

不适合：单产品功能优先级、纯竞品参数对比、没有产品组合的早期想法。

## 七张视图

1. **组合地图**：产品 × 市场 × 阶段 × 需求数 × 路线图项。
2. **市场机会**：市场定义、买方角色、购买过程、竞争、证据状态。
3. **客户需求**：客户分群、任务、痛点、需求、优先级。
4. **产品 Charter**：目标客户、问题、价值、产品边界、商业模式、投资假设。
5. **能力地图**：能力、服务产品、共享/独占、成熟度、依赖。
6. **路线图**：0–3 / 3–6 / 6–12 / 12m+ 的举措、成功指标、投入、状态。
7. **决策与边界**：组合决策、选项、建议、理由、负责人、日期；判断与反证；证据边界。

## 命令

```bash
askovo portfolio init ./study
askovo portfolio validate ./study
askovo portfolio derive ./study
askovo portfolio render ./study
askovo portfolio status ./study
```

`init` 生成 `04-findings/product-portfolio.json` 空模板；`validate` 校验结构、引用、证据和判断；`derive` 计算组合地图、共享能力、Charter 缺口、路线图分组与决策汇总；`render` 写 `06-report/product-portfolio.md`；`status` 输出计数、缺口、下一步动作和警告。

## 核心 Schema

`04-findings/product-portfolio.json`，schema `askovo.product-portfolio/1`。

| 区块 | 关键字段 |
|---|---|
| `portfolio_scope` | 组合 ID、名称、负责人、时间窗、产品、共享资产、决策节奏 |
| `sources[]` | 来源 ID、类型、标题、链接、访问时间 |
| `markets[]` | 市场 ID、定义、买方角色、购买过程、竞争、证据状态 |
| `products[]` | 产品 ID、阶段、市场、目标客户、问题、价值、产品边界、非目标、商业模式、投资假设、证据、状态 |
| `requirements[]` | 需求 ID、产品、客户分群、任务、痛点、需求、优先级、证据、状态 |
| `capabilities[]` | 能力 ID、名称、服务产品、共享、成熟度、依赖、证据 |
| `roadmap[]` | 项目 ID、产品、时间窗、举措、能力、依赖、成功指标、投入、状态 |
| `decisions[]` | 决策 ID、决策、选项、建议、理由、负责人、日期、状态、证据 |
| `claims[]` / `hypotheses[]` | 判断类型、因果层级、依据、假设、反证、状态 |
| `claim_boundaries[]` | 这个组合研究不能证明什么 |
| `links` | 关联的 decision chain 与产品仓库 |

## 证据规则

- 每个产品、需求和决策都要有 `evidence_refs`；市场用 `evidence_status` 标注证据状态；能力可选 `evidence_refs`，共享能力没有证据时只作为假设。没有来源的判断保持 `hypothesis`。
- 产品 Charter 的六个字段（目标客户、问题、价值、产品边界、商业模式、投资假设）缺一项就进入 `charter_gaps`。
- 共享能力必须说明服务哪些产品；没有证据的共享能力只作为假设。
- 路线图项必须有成功指标；没有指标的路线图不进入优先级。
- 组合决策必须有选项、建议、理由、负责人、日期和证据。
- `claims[].kind` 区分观察、计算、推断和未知；`causal_level` 区分时间相关、机制支持、因果识别。
- 组合研究不做市场规模估算；规模仍走 `market_estimates` 的总体、公式和来源。

## 与七节点、动态市场的关系

- **七节点**：组合研究是 `business` 节点的上游/横向视图；它不替代任何单产品的七节点链。
- **动态市场**：`markets` 可以引用 `04-findings/dynamic-market.json` 的市场边界、价格/需求和竞争证据；组合研究不重复计算价格重叠。
- **机会地图**：组合判断可以回写 `opportunity_hypotheses` 和 `validation_paths`。
- **MRD/plan**：组合报告是独立研究交付，不自动进入单产品 MRD；需要时由 `deliver --kind plan` 引用。

## 验收

```bash
python3 -m unittest tests.test_product_portfolio -v
python3 -m unittest discover -s tests
```

- `askovo portfolio validate` 通过。
- 每个产品有市场、Charter、至少一条需求、至少一条路线图项。
- 共享能力、Charter 缺口、路线图分组和决策汇总可复现。
- 没有来源的数字/判断保持 `hypothesis`，不写成已验证事实。
- 组合决策有负责人、日期和复审条件。

## 边界

它不替代 Jira、研发管理、测试管理或企业项目管理系统；不做市场规模自动估算；不做因果识别；不把组合报告写成投资承诺。它是产品组合的研究与决策资产，不是研发执行系统。
