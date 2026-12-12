# Askovo Dynamic Market Research v1.0 技术产品规格

> 版本：v1.0（working tree）
> 日期：2026-12-12
> 状态：P0 已实现并通过本地测试；P1–P3 为后续阶段
> 关联实现：`askovo/market/`、`askovo market`、`04-findings/dynamic-market.json`

## 0. 结论

Dynamic Market Research 把「市场结构」从一张静态竞品表，变成一个有时间、有竞争关系、有量化证据、有结果验证的动态决策模型。

v1.0 只做 P0：**研究方法契约、数据结构、证据边界、确定性派生、五张 Markdown 视图、CLI 与验收测试**。不做自动采集、预测模型、因果识别或实时监控；这些留给 P1–P3。

它不是第八个节点，也不是第二套市场真值。它是 `business` 节点的市场侧证据组织方式，最终仍回到七节点主链。

## 1. 目标与非目标

### 目标

1. 重建一个市场在过去一段时间内的产品、价格、能力和渠道变化。
2. 计算产品之间的价格重叠、自有产品阶梯和相对空档。
3. 把竞争动作与需求结果分开记录，并保留指标定义、分母和来源。
4. 记录消费者真实考虑集、选择、放弃和决策因素。
5. 让每个判断都能回答：这是观察、计算、推断还是未知？因果到哪一层？
6. 把结论回写到 `business` 节点，并由 MRD/plan 投影给业务读者。

### 非目标

- 不做自动竞品采集或爬虫；输入由用户、已有采集或授权来源提供。
- 不做市场规模自动估算；规模仍走 `market_estimates` 的总体、公式和来源。
- 不做因果识别；因果仍走实验或准实验引用。
- 不做未来趋势预测；P3 才考虑情景推演。
- 不替代 `psm`、`economics`、`opportunity-map` 或七节点主链。
- 不把价格重叠、空档或销量增长直接写成机会、替代或因果。

## 2. 方法契约

### 2.1 五类研究对象

| 对象 | Schema 区块 | 必须回答 |
|---|---|---|
| 市场边界 | `market_scope` | 哪个类别、地理、细分、任务、时间窗、比较单位、价格口径、需求口径、竞争集合 |
| 产品时间轴 | `offers`、`offer_events` | 每个产品何时存在、价格/能力/渠道何时变化；事件发生时间与发现时间分开 |
| 价格观测 | `price_observations` | 指导价、成交价、订阅价、按量价还是 TCO；金额、币种、单位、条件、有效期、来源 |
| 需求观测 | `demand_observations`、`market_totals` | 指标定义、值、单位、期间、渠道、分母；批发/交付/零售/上险/收入/付费用户不混用 |
| 消费者选择证据 | `customer_choice_evidence` | 考虑集、最终选择、放弃项、决策因素、样本、总体、招募方式 |

补充：`competitive_relations`（Direct / Adjacent / Substitute / Emerging / Status Quo）、`hypotheses`、`claims`、`claim_boundaries`、`links`。

### 2.2 七阶段工作流

1. **Decision Framing**：决策、选项（含不做）、负责人、截止时间、错误代价。
2. **Market & Competitor Discovery**：直接、相邻、替代、潜在进入者和 Status Quo。
3. **Temporal Market Reconstruction**：产品进入/退出、价格、功能、渠道、竞争响应。
4. **Competitive Positioning**：价格带、属性、重叠、自有阶梯、相对空档。
5. **Demand & Market Validation**：真实选择、付费、份额、留存、单位经济。
6. **Competitive Response & Scenario**：谁先动、谁跟进、间隔多久、结果如何；情景只作假设。
7. **Decision & Learning**：回写 `business` 节点，记录选择、反证和复审触发。

不是每个问题都必须走完七阶段。研究深度由决策影响、信息增益和成本决定。

### 2.3 判断分层

| 层级 | `kind` | 要求 |
|---|---|---|
| 直接观察 | `observed` | 有 `source_refs`，不把推断写进事实 |
| 计算 | `derived` | 有 `basis`，计算可复现 |
| 推断 | `inferred` | 有 `basis` + `assumptions`，默认 `hypothesis` |
| 未知 | `unknown` | 可以没有 `basis`，但不能伪装成结论 |

因果层级：

| `causal_level` | 含义 | 额外要求 |
|---|---|---|
| `not_claimed` | 不主张因果 | — |
| `temporal_association` | 时间相关 | 有 `basis` |
| `mechanism_supported` | 有机制证据 | `mechanism_evidence` |
| `causally_identified` | 有识别设计 | `identification_refs` |

### 2.4 方法来源与边界

| 来源 | 吸收什么 | 不吸收什么 |
|---|---|---|
| McKinsey Value Map / Dynamic Value Management | 价格与感知收益分开；消费者真正重视的属性不一定等于企业自认为重要的功能 | 不把感知价值公式当成可直接计算的商业结论 |
| Dynamic SWOT / 多源竞争定位 | 竞争对象识别、属性重要性、产品表现和优先级应连成一条链路 | 不把属性重要性模型当成总体偏好或因果 |
| Dynamic Pricing / Time-to-Market | 进入时机、价格和竞争响应相互影响 | 不把双寡头模型的结论外推到所有行业 |

这些来源提供动态视角，不提供本规格的认证、市场份额或因果结论。

## 3. 数据 Schema

文件：`04-findings/dynamic-market.json`
Schema：`askovo.dynamic-market/1`

### 3.1 顶层

| 字段 | 类型 | 说明 |
|---|---|---|
| `schema` | string | 固定 `askovo.dynamic-market/1` |
| `study_id` | string | 所属 study |
| `market_scope` | object | 市场边界与口径 |
| `sources[]` | array | `id`、`kind`、`title`、`url`、`publisher`、`published_at`、`accessed_at` |
| `offers[]` | array | 产品/套餐/配置的历史状态 |
| `offer_events[]` | array | 发布、退市、降价、功能、渠道、竞争响应 |
| `price_observations[]` | array | 价格观测 |
| `demand_observations[]` | array | 需求观测 |
| `market_totals[]` | array | 同期市场总量，用于份额 |
| `customer_choice_evidence[]` | array | 消费者选择证据 |
| `competitive_relations[]` | array | 竞争关系等级与依据 |
| `hypotheses[]` | array | 可证伪假设 |
| `claims[]` | array | 观察/计算/推断/未知判断 |
| `claim_boundaries[]` | array | 不能证明什么 |
| `links` | object | `chain_ids`、`business_node_refs`、`opportunity_map_refs` |
| `derived` | object | CLI 计算，不手填 |

### 3.2 关键字段

`market_scope`：`market_id`、`category`、`definition`、`geography[]`、`target_segment`、`job_to_be_done`、`time_window{start,end,granularity}`、`comparison_unit`、`price_basis`、`price_unit`、`demand_metric`、`demand_unit`、`included_offers[]`、`excluded_offers[]`、`selection_rationale`、`focal_product`。

`offers[]`：`offer_id`、`company_id`、`company`、`product`、`own`、`comparison_unit`、`product_segment`、`body_type`、`powertrain`、`seats`、`status`、`valid_from`、`valid_to`、`price{basis,low,high,unit,as_of,source_ref,basis_override_reason?}`、`feature_profile`、`positioning`、`evidence_ids[]`、`source_refs[]`。

`offer_events[]`：`event_id`、`offer_id`、`event_type`、`event_time`、`observation_time`、`summary`、`response_to`、`source_refs[]`、`evidence_ids[]`。

`price_observations[]`：`observation_id`、`offer_id`、`price_type`、`amount{low,high}`、`currency`、`unit`、`geography`、`conditions`、`valid_from`、`valid_to`、`source_refs[]`。

`demand_observations[]`：`observation_id`、`offer_id`、`metric_type`、`value`、`unit`、`period`、`geography`、`channel`、`denominator`、`metric_definition`、`metric_override_reason?`、`source_refs[]`。

`customer_choice_evidence[]`：`evidence_id`、`method`、`sample{size,population,recruitment}`、`considered_offers[]`、`chosen_offer`、`rejected_offers[]`、`decision_factors[{factor,importance,source_refs[]}]`、`switching_from`、`source_refs[]`、`claim_boundary`。

`claims[]`：`id`、`statement`、`kind`、`causal_level`、`basis[]`、`assumptions[]`、`counter_evidence[]`、`mechanism_evidence[]`、`identification_refs[]`、`status`、`source_refs[]`。

### 3.3 最小示例

```json
{
  "schema": "askovo.dynamic-market/1",
  "study_id": "family-suv-cn-2024",
  "market_scope": {
    "market_id": "MKT-01",
    "category": "family SUV",
    "definition": "中国大陆 20–60 万元家庭 SUV",
    "geography": ["CN"],
    "target_segment": "家庭换购用户",
    "job_to_be_done": "全家出行",
    "time_window": {"start": "2022-06", "end": "2024-12", "granularity": "month"},
    "comparison_unit": "model_trim",
    "price_basis": "msrp_guide_price",
    "price_unit": "10k_CNY",
    "demand_metric": "wholesale",
    "demand_unit": "vehicles",
    "included_offers": ["LI-L6", "AITO-M7"],
    "excluded_offers": ["BYD"],
    "selection_rationale": "按价格带直接竞争筛选；不是全市场",
    "focal_product": "LI-L6"
  },
  "sources": [
    {"id": "S1", "kind": "official_price_page", "title": "理想 L6 指导价", "url": "https://example.com", "accessed_at": "2024-12-31"}
  ],
  "offers": [
    {
      "offer_id": "LI-L6",
      "company_id": "LI",
      "company": "理想",
      "product": "L6",
      "own": true,
      "comparison_unit": "model_trim",
      "product_segment": "family_suv",
      "body_type": "SUV",
      "powertrain": "EREV",
      "seats": 5,
      "status": "on_sale",
      "valid_from": "2024-04",
      "valid_to": null,
      "price": {"basis": "msrp_guide_price", "low": 24.98, "high": 27.98, "unit": "10k_CNY", "as_of": "2024-04", "source_ref": "S1"},
      "source_refs": ["S1"]
    }
  ],
  "claim_boundaries": ["指导价不是成交价", "价格重叠不等于直接竞争"],
  "links": {"chain_ids": ["PR01"], "business_node_refs": ["PR01.business"], "opportunity_map_refs": ["market_and_alternatives"]}
}
```

## 4. Agent 工作流

```text
init → 填写五类对象 → validate → derive → render → check → 回写 business → MRD/plan
```

| 步骤 | 命令 | 产出 | 失败处理 |
|---|---|---|---|
| 初始化 | `askovo market init <study>` | 空模板 | 已有文件时拒绝覆盖，需 `--force` |
| 填写 | 编辑 JSON 或由宿主生成 | 五类对象 | 缺来源/口径时保持 `unknown`，不补默认值 |
| 校验 | `askovo market validate <study>` | errors / warnings | 结构错误返回 1，修复后再继续 |
| 派生 | `askovo market derive <study>` | `derived` | 不手填重叠/空档/份额 |
| 渲染 | `askovo market render <study>` | `06-report/dynamic-market.md` | 五视图 + 判断 + 来源 |
| 审计 | `askovo check <study> --stage full` | `dynamic_market` / `dynamic_market_link` | 报告存在但未挂链时警告 |
| 回写 | `business.dynamic_market` | `ref`、`claim_ids`、`status` | 只引用，不复制结论 |
| 投影 | `askovo deliver <study> --kind mrd` | MRD「动态市场结构」 | 业务读者可读，研究工件保留完整口径 |

Agent 不应在没有来源的情况下填写数字；不应把 `derived` 手写进输入；不应把 `inferred` 标成 `supported` 而没有假设或反证。

## 5. 可视化规范

| 视图 | 横轴 | 纵轴 / 分组 | 标记 | 空状态 |
|---|---|---|---|---|
| 市场演化地图 | 时间 | 产品 | 进入/退出/价格/功能事件 | 未登记事件 |
| 竞争定位地图 | 价格 | 产品 | 价格带区间、重叠区间、自有阶梯 | 没有可计算重叠 |
| 消费者价值地图 | 决策因素 | 提及次数 / 重要性 | 因素表、重要性分布 | `UNCHECKED` |
| 竞争响应地图 | 时间 | 产品 | 事件、响应对象、间隔期数 | 未登记响应 |
| 市场表现地图 | 时间 | 产品 / 指标 | 最新值、峰值、份额 | 未登记需求 |

v1.0 用 Markdown 表格实现五视图，保证终端可读、可 diff、可重放；P3 再生成 SVG/Web，不改变数据口径。

视觉规则：

- 价格带是区间，不是单点；同一产品有多个配置时优先用配置级价格。
- 自有产品和竞品同轴；空档标注「相对空档」，不写「市场空白」。
- 需求指标必须显示口径；不同口径不能放在同一趋势判断里。
- 份额只在有市场总量时显示；没有总量显示「不可计算」。
- 高亮只表示决策焦点，不暗示因果。

## 6. 校验与审计

### 硬错误

- `market_scope` 缺类别、定义、地理、目标细分、JTBD、时间窗、比较单位、价格口径、需求口径、竞争集合。
- 价格下限高于上限；`valid_to` 早于 `valid_from`。
- 价格口径或需求口径与 `market_scope` 不一致，且没有 override 理由。
- 数字缺 `source_ref`，或引用不存在的来源。
- 产品 ID、事件 ID、观测 ID 重复。
- `claims[].basis` 为空（`unknown` 除外）；`inferred` 无假设。
- `causal_level=mechanism_supported` 无机制证据；`causally_identified` 无识别引用。
- `claim_boundaries` 为空。
- `business.dynamic_market.ref` 绝对路径或包含 `..`。

### 警告

- 只纳入一个品牌；自有产品未挂链。
- 少于 3 个需求点；首月不是上市月。
- 需求口径混用；多个指标定义。
- 直接竞争关系没有消费者选择证据。
- 因果语言但 `causal_level=not_claimed`。
- 报告存在但没有 `business.dynamic_market.ref`（`dynamic_market_link`）。

## 7. 验收测试

`tests/test_dynamic_market.py`（20 项）：

| 类别 | 用例 |
|---|---|
| Schema | sample valid；template empty；price range/source；price basis override；demand metric override |
| 判断 | inferred requires assumptions；causal level requires evidence；unknown claim may have no basis |
| 派生 | overlap/gap/share；response_to later event |
| 警告 | direct relation without choice；causal language；thin evidence |
| CLI | init/validate/derive/render/status；init refuses overwrite |
| 集成 | orphan report warning；linked market passes + MRD section；unknown claim fails；path escape rejected |

验收命令：

```bash
python3 -m unittest tests.test_dynamic_market -v
python3 -m unittest discover -s tests
```

当前结果：动态市场 20 项通过；全量 1298 项通过（1 skipped，含后续 portfolio 模块）。

## 8. 与现有架构的关系

- **七节点**：`business` 是主要落点；`product`/`feature`/`need` 只读它的市场约束，不能把空档直接写成需求。
- **证据层**：矩阵是市场侧证据组织方式，不是 `evidence.jsonl`；进入链的证据仍走 `evidence.jsonl` 和 demand judgment。
- **MRD**：`deliver --kind mrd` 增加「动态市场结构」；报告与工件同源。
- **机会地图**：`observations` → `market_and_alternatives`；`inferences` → `opportunity_hypotheses`；`next_test` → `validation_paths`。
- **PSM / economics**：分别解决价格敏感度和单位经济；矩阵解决组合、时间、竞争关系和结果。
- **不建第二真值**：链仍是决策真值；矩阵的 `inferred` 默认 `hypothesis`，不自动升级。

## 9. 研发纪律四问

| 问题 | 回答 |
|---|---|
| 宿主能否直接完成？ | 能画图，但不能强制口径、来源、重叠计算和证据连接；CLI 负责契约与派生。 |
| 宿主是否已有该工具？ | 没有。`economics`/`psm`/`market_estimates`/`opportunity-map` 都不覆盖这个组合。 |
| 有无成熟开源实现？ | 图表渲染有 Vega-Lite/ECharts；P3 可复用。v1 用标准库 Markdown，不引入依赖。 |
| 是否 OVO 专业差异化？ | 是。差异化在证据约束的竞争推理：口径先声明、观察与推断分开、空白标注为相对、结论挂链。 |

## 10. 交付清单与后续

### v1.0 已交付

- `askovo/market/dynamic_market.py`：schema、校验、模板。
- `askovo/market/dynamic_market_derive.py`：警告与派生。
- `askovo/market/dynamic_market_render.py`：五视图、MRD 段、CLI。
- `askovo market init/validate/derive/render/status`。
- `business.dynamic_market` 可选引用；`check` 的 `dynamic_market` / `dynamic_market_link`。
- MRD「动态市场结构」投影。
- `examples/dynamic-market-sample/`、`docs/dynamic-market.md`、`skills/askovo/references/dynamic-market.md`。
- `tests/test_dynamic_market.py`（20 项）。

### P1

- 多源采集与历史事件重建。
- 增量更新、重复证据抑制、新证据触发复审。
- 竞争事件监控与通知。

### P2

- 消费者价值地图的属性重要性模型。
- 定价敏感度、替代关系验证、市场空档验证。
- 反事实与因果识别接口。

### P3

- 需求趋势与竞争响应情景推演。
- SVG/Web 交互视图。
- 持续运行的 Market Intelligence。

预测必须带假设、依据和不确定性；没有足够历史数据时，不把情景推演写成事实。
