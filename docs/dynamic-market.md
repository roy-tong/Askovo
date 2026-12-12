# 动态市场结构研究

动态市场结构研究回答的不是「竞品现在有什么」，而是「市场在过去一段时间里怎么变、谁进入了哪个位置、变化是否带来了真实需求」。

它把静态竞品表升级为四件事：

1. **产品是历史状态，不是一份不断覆盖的档案。** 同一产品在不同时间有不同价格、版本和可得性。
2. **竞争关系可计算。** 价格带、属性、时间窗和消费者选择共同决定 Direct / Adjacent / Substitute / Emerging / Status Quo。
3. **结果与动作分开。** 发布、降价、功能升级是动作；销量、份额、留存、转购是结果。
4. **判断有证据层级。** 观察、计算、推断、未知分开；因果结论必须另有识别设计。

## 什么时候用

- 研究一个市场过去 6–36 个月的结构变化。
- 判断某个价格带、能力带或人群是否仍有供给缺口。
- 解释竞品为什么在某个时间点增长，以及增长是否来自客户转移。
- 为定价、产品定位、进入顺序或功能优先级提供市场侧证据。

不适合：单个竞品的静态参数查询、纯功能对比、没有时间维度的品牌介绍。

## 五类研究对象

| 对象 | 文件字段 | 关键要求 |
|---|---|---|
| 市场边界 | `market_scope` | 类别、地理、目标细分、JTBD、时间窗、比较单位、价格口径、需求口径、竞争集合 |
| 产品时间轴 | `offers`、`offer_events` | 每个产品有 `valid_from/valid_to`；事件同时记录 `event_time` 与 `observation_time` |
| 价格观测 | `price_observations` | 区分 list / transaction / subscription / usage / TCO；每个数字有来源 |
| 需求观测 | `demand_observations`、`market_totals` | 指标定义、分母、期间、渠道；批发/交付/上险/收入不能混用 |
| 消费者选择证据 | `customer_choice_evidence` | 考虑集、最终选择、放弃项、决策因素、样本与招募方式 |

补充对象：`competitive_relations`（关系等级与依据）、`hypotheses`（可证伪假设）、`claims`（观察/计算/推断/未知 + 因果层级）、`claim_boundaries`（不能证明什么）。

## 五个视图

1. **市场演化地图**：产品进入、退出、价格变化、版本和渠道事件的时间轴。
2. **竞争定位地图**：价格带重叠、自有产品阶梯、相对空档；重叠必须区分同子类与全价格带。
3. **消费者价值地图**：消费者真正提到的决策因素与重要性；没有选择证据时显示 `UNCHECKED`。
4. **竞争响应地图**：谁先动、谁跟进、间隔多久、后续结果如何。
5. **市场表现地图**：绝对量、市场总量、份额、趋势；少于 3 个点不判断趋势。

五张图共享同一份 `04-findings/dynamic-market.json`，不是五个独立报告。

### 视觉编码

| 视图 | 横轴 | 纵轴 / 分组 | 标记 | 空状态 |
|---|---|---|---|---|
| 市场演化地图 | 时间 | 产品 | 进入/退出/价格/功能事件 | 未登记事件 |
| 竞争定位地图 | 价格 | 产品 | 价格带区间、重叠区间、自有阶梯 | 没有可计算重叠 |
| 消费者价值地图 | 决策因素 | 提及次数 / 重要性 | 因素表、重要性分布 | `UNCHECKED` |
| 竞争响应地图 | 时间 | 产品 | 事件、响应对象、间隔期数 | 未登记响应 |
| 市场表现地图 | 时间 | 产品 / 指标 | 最新值、峰值、份额 | 未登记需求 |

P1 用 Markdown 表格实现这五个视图，保证终端可读、可 diff、可重放；P3 再在同一数据上生成 SVG/Web，不改变数据口径。

## 命令

```bash
askovo market init ./study                 # 生成空模板
askovo market validate ./study             # 结构校验；有错返回 1
askovo market derive ./study               # 计算派生视图并写回
askovo market render ./study               # 写 06-report/dynamic-market.md
askovo market status ./study               # 计数、缺口、下一步动作与警告
```

`init` 默认不覆盖已有文件；需要重建时加 `--force`。

## 与七节点主链的关系

- **business**：市场边界、细分、定位、价格、竞争替代、规模口径、成功指标的主要支撑。
- **product**：价格带与产品形态、范围、非目标的约束。
- **feature**：价格带约束下的配置取舍；不能证明特性接受度。
- **need**：相对空档只能生成待验证需求，不能直接写成需求。
- **scene / user / pain**：提供带位假设，不替代真实场景、用户和痛点证据。

矩阵不能把 `business` 节点升为 `validated`；商业节点仍需要 `E4+` 或 `E5` 的自有商业证据。可选的 `business.dynamic_market` 只记录引用：

```json
{
  "dynamic_market": {
    "ref": "04-findings/dynamic-market.json",
    "claim_ids": ["CL1", "CL2"],
    "status": "hypothesis"
  }
}
```

`askovo check` 会检查引用文件、claim id 和状态；`06-report/dynamic-market.md` 存在但没有 business 引用时给出 `dynamic_market_link` 警告。

## 证据规则

- **价格口径先声明**：指导价、成交价、补贴后、订阅价、按量价、TCO 不能混算。竞品指导价不是自有定价证据。
- **需求口径先声明**：批发、交付、零售、上险、收入、付费用户不能直接比较。跨口径必须写 `metric_override_reason`。
- **观察与推断分开**：`claims[].kind` 为 `observed` / `derived` / `inferred` / `unknown`；`inferred` 必须有假设，`observed` 必须有来源。
- **因果分三层**：`temporal_association`（时间相关）、`mechanism_supported`（有机制证据）、`causally_identified`（有识别设计）。后两层分别需要 `mechanism_evidence` 与 `identification_refs`。
- **空白是相对的**：默认 `relative_white_space`；只有竞争集合接近全市场时才谈 `absolute_gap`。
- **份额需要分母**：没有 `market_totals` 或分母时，只报绝对量，不报份额。
- **样本不推总体**：消费者选择证据必须记录样本量、总体、招募方式和边界；便利样本不能推市场。

## 验收

- `askovo market validate` 通过，且 `askovo check --stage full` 没有 `dynamic_market` fail。
- 每个价格、日期、销量都能追到 `sources[]`。
- 派生重叠与手算一致；自有阶梯的空档/重叠有明确标签。
- 每个判断有 `kind`、`causal_level`、`status` 和 `basis`。
- `06-report/dynamic-market.md` 五节齐全；MRD 中能看到「动态市场结构」。
- 没有成交价、市场总量或消费者选择证据时，报告明确显示缺口，不补默认值。

## 边界

它不自动采集竞品数据，不做市场规模的自动估算，不做因果识别，也不替代 `psm`、`economics` 或七节点主链。它是市场侧证据的组织方式，不是第二套市场真值。
