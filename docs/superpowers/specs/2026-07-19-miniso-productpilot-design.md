# MINISO ProductPilot 商品智能决策引擎设计规格

创建日期：2026-07-19  
状态：比赛技术路线设计稿  
命题：名创优品 AI 驱动的产品开发智能决策引擎

## 1. 目标与边界

ProductPilot 面向名创商品、设计、采购、IP、运营和门店团队，覆盖“趋势洞察 -> 商品机会 -> 创意企划 -> 小范围验证 -> 上市决策 -> 结果回写”。系统的职责是把证据组织成可审查的决策建议，不替业务负责人自动批准立项或扩量。

比赛版采用真实公开趋势数据、可脱敏的标准化 SKU 样例和可复现的模拟试销数据；企业接入版只替换数据连接器和权限配置，不改变领域对象、工作流状态或评估方法。

不在比赛版承诺：接入名创内部生产系统、真实海外社媒付费接口、自动下单/采购、无人审批扩量、未经授权的个人数据采集。

## 2. 评委可验证的主链路

输入一个品类、目标国家/城市、价格带和可用 IP，系统完成：

1. 采集并清洗公开趋势、竞品和用户反馈样本。
2. 输出带来源、时间、地域和置信度的趋势信号。
3. 生成 3-5 张商品机会卡，并显示证据链。
4. 生成多个可制造的商品概念，标注成本、版权、同质化和文化风险。
5. 用可解释评分模型排序，人工确认进入试销。
6. 对模拟门店/线上流量进行 A/B 试销，输出扩量、改款、复测或终止建议。
7. 回放完整 run，展示每个 Agent 的输入、输出、工具调用和人工决策。

## 3. 总体架构

```mermaid
flowchart LR
  X[公开趋势/竞品/评论] --> I[数据接入与证据层]
  Y[SKU/销售/库存样例] --> I
  I --> K[商品知识层]
  K --> W[LangGraph 有界工作流]
  W --> D[FastAPI 决策服务]
  D --> U[飞书/网页工作台]
  U --> H[人工审批与试销]
  H --> E[评估与反馈回写]
  E --> K
```

推荐实现：Python 3.11；LangGraph 作为状态图和恢复内核；FastAPI + Pydantic 作为结构化 API；PostgreSQL 保存领域数据、运行记录和审计日志，向量检索可使用 pgvector；对象存储保存原始页面快照和生成物；Redis 作为缓存/任务通知层。比赛版可用 Docker Compose 启动全部依赖，避免把演示绑定到某个云服务。

LangGraph 工作流使用 `StateGraph` 定义节点与条件边；每次运行使用唯一 `thread_id`，通过 checkpointer 保存状态；趋势审核、创意审核和上市审核使用 `interrupt()` 暂停，并通过 `Command(resume=...)` 恢复。FastAPI 按 `projects`、`runs`、`signals`、`opportunities`、`concepts`、`experiments`、`reviews` 拆分 APIRouter，所有输入输出使用 Pydantic 模型校验。

## 4. Agent 与确定性服务

### 4.1 专业 Agent

| Agent | 只读输入 | 允许工具 | 结构化输出 |
|---|---|---|---|
| TrendScout | 证据文档、时间窗、地域 | 搜索结果读取、语义聚类、趋势统计 | `TrendSignal[]` |
| OpportunityAnalyst | 趋势信号、历史 SKU、品类规则 | 相似 SKU 查询、竞争空白查询 | `OpportunityCard[]` |
| ProductPlanner | 机会卡、IP/品牌/供应链约束 | 商品模板、成本估算、图片/文案生成 | `ProductConcept[]` |
| RiskReviewer | 商品概念、合规规则、历史风险 | 版权/敏感词/成本/相似度检查 | `RiskReport` |
| LaunchDecisioner | 试销指标、评分版本、阈值 | 指标计算、情景模拟、阈值查询 | `LaunchDecision` |

### 4.2 不交给 LLM 的服务

- 采集、去重、时间和地域归一化。
- 特征计算、爆品评分、置信区间和 A/B 指标。
- 权限、敏感数据脱敏、版权/合规规则。
- 状态迁移、幂等、重试、超时、审计和版本锁定。

## 5. 核心领域对象

```text
Evidence(id, source_url, source_type, captured_at, locale, text_hash, snapshot_uri)
TrendSignal(id, topic, category, audience, region, momentum, evidence_ids, confidence)
OpportunityCard(id, trend_id, need, scenario, price_band, whitespace, evidence_ids)
ProductConcept(id, opportunity_id, name, feature_set, ip, cost_range, channels, risks)
ScoreCard(id, concept_id, feature_scores, risk_penalty, total, model_version)
Experiment(id, concept_id, cohort, control, variant, start_at, end_at)
LaunchDecision(id, experiment_id, action, rationale, metric_snapshot, reviewer_id)
Run(id, project_id, state, thread_id, prompt_version, model_version, score_version)
Review(id, run_id, gate, decision, comment, reviewer, created_at)
```

所有引用使用 `evidence_ids`，所有评分使用 `model_version`，所有 Agent 使用 `prompt_version`。任何缺失字段返回 `unknown`，不得由模型猜测补齐。

## 6. 状态机与错误恢复

```text
CREATED -> INGESTING -> EVIDENCE_READY -> TREND_CANDIDATES
-> TREND_REVIEW -> OPPORTUNITY_READY -> CONCEPTS_READY
-> CONCEPT_REVIEW -> SCORING -> TRIAL_READY -> TRIAL_RUNNING
-> LAUNCH_REVIEW -> SCALE | REVISE | STOP
```

每个节点必须满足：输入 schema 校验、工具白名单、最大循环次数、超时、指数退避重试、幂等键和输出证据检查。错误分类为可重试（网络/限流）、需修复数据（schema/缺字段）、需人工处理（来源冲突/版权风险）和不可恢复（权限/配置）。失败只标记当前节点，不删除前置状态；恢复时复用相同 `thread_id`，已完成节点不重复计费。

## 7. 评分与验证

第一版评分公式：

```text
total = 0.25 trend_momentum + 0.20 need_strength
      + 0.15 brand_fit + 0.15 margin_feasibility
      + 0.10 channel_fit + 0.10 whitespace
      + 0.05 supply_response - risk_penalty
```

LLM 负责语义特征抽取和理由生成，确定性模型负责数值计算。初始权重来自业务假设；使用历史 SKU 回放和模拟试销结果进行校准。评估集至少包含 30 个趋势样本、50 个历史 SKU、10 个正例/10 个负例机会卡和 5 个冲突证据案例。

必须报告：

- 趋势分类的 precision/recall 和来源覆盖率。
- 机会卡与专家标注的 Top-K 命中率。
- 评分与历史销量的排序相关性、校准误差。
- 证据引用完整率、缺失字段幻觉率、重复推荐率。
- 试销决策相对基线的转化、售罄、毛利和滞销库存变化。

目标是试点验收指标，不是预先承诺的企业事实：趋势到立项周期缩短 30%；试销决策周期缩短 50%；Top-20 机会的专家认可率达到 70%；证据引用完整率达到 95%；缺失字段编造率低于 2%。

## 8. 分阶段实施路线

### Sprint 0：可复现基础（2-3 天）

- 建立 `src/`、`tests/`、`data/fixtures/`、`prompts/`、`evals/`、`infra/` 目录。
- 定义 Pydantic 领域 schema、状态枚举和 JSON 示例。
- Docker Compose 启动 API、数据库和对象存储。
- 固定一套脱敏样例与端到端 smoke test。

验收：一条空数据链路能创建项目、生成 run、持久化状态并恢复。

### Sprint 1：趋势与证据（4-5 天）

- 实现公开数据连接器和页面快照。
- 实现去重、地域/时间归一化、证据表和来源评分。
- 实现 TrendScout 与人工趋势审核。

验收：输入一个品类和地域，得到可追溯的 `TrendSignal[]`，每条信号至少有一个证据。

### Sprint 2：机会卡与商品企划（4-5 天）

- 实现历史 SKU 检索、机会卡模板和相似度查询。
- 实现 ProductPlanner、成本/价格带约束和风险审查。
- 完成创意审核页面。

验收：每张商品概念卡包含目标人群、场景、卖点、价格带、制造假设、风险与证据。

### Sprint 3：评分与模拟试销（4-5 天）

- 实现版本化 ScoreCard 和基线模型。
- 实现实验分组、指标计算和 LaunchDecisioner。
- 支持 SCALE/REVISE/STOP 分支。

验收：同一输入可重复得到同一评分；改变试销指标能触发不同决策。

### Sprint 4：评估、演示与上线准备（3-4 天）

- 建立离线评估集、回归测试和失败案例集。
- 增加 run replay、证据链和节点耗时展示。
- 输出演示脚本、架构图、指标前后对比和推广路线。

验收：现场断网时可用 fixture 完成演示；任何节点失败可展示恢复；评委可追问任一结论的证据来源。

### 阶段 Go/No-Go 门槛

| 阶段 | Go 条件 | No-Go 条件 |
|---|---|---|
| 数据可用 | 样本覆盖至少 2 类来源、2 个时间窗口，去重和快照可复现 | 来源无法追溯或地域/时间字段大面积缺失 |
| 趋势可用 | 专家标注集上 precision/recall 达到预设基线，引用完整率不低于 95% | 仅凭单一来源或无法解释趋势增速 |
| 商品可用 | 每个概念通过 schema、成本区间和风险校验 | 缺少价格带、制造假设或 IP 风险结论 |
| 决策可用 | 同输入同版本评分可复现，阈值变化能产生预期分支 | LLM 直接输出最终分数或评分不可回放 |
| 演示可用 | 在线与离线 fixture 两条路径均通过端到端测试 | 任一人工闸门无法暂停/恢复或证据链断裂 |

## 9. API 最小集合

```text
POST /projects
POST /projects/{id}/runs
GET  /runs/{id}
POST /runs/{id}/resume
GET  /runs/{id}/evidence
GET  /runs/{id}/opportunities
GET  /runs/{id}/concepts
POST /runs/{id}/reviews/{gate}
POST /experiments
GET  /experiments/{id}/decision
GET  /runs/{id}/replay
```

API 只负责鉴权、校验、入队和查询；长流程不在 HTTP 请求中同步阻塞。响应返回 `run_id` 和当前状态，前端通过轮询或事件流读取进度。

## 10. 评委演示脚本

1. 选择“桌面收纳 + 中国一线城市 + 39 元以内 + 指定 IP”。
2. 展示 3 个趋势簇和证据时间线，故意打开一个低可信来源。
3. 进入趋势审核，拒绝一个证据不足的信号。
4. 对通过信号生成 3 张机会卡和 6 个概念。
5. 展示评分分解和风险扣分，人工批准其中 2 个。
6. 运行模拟 A/B 试销，改变售罄和退货指标。
7. 展示系统从 SCALE 自动转为 REVISE 或 STOP，并打开完整 replay。
8. 最后展示比赛版与企业接入版的连接器替换关系。

## 11. 主要风险与控制

| 风险 | 控制 |
|---|---|
| 趋势数据偏见或过期 | 时间窗、来源分层、地域覆盖率和人工审核 |
| LLM 幻觉 | JSON schema、证据强制引用、规则校验、回归集 |
| 多 Agent 复杂难调 | 固定状态机、有限工具、节点级 tracing |
| 评分看似精确但无业务意义 | 专家标注、历史回放、基线比较和校准指标 |
| 版权/IP/文化风险 | 风险 Agent + 黑名单/规则库 + 人工闸门 |
| 内部数据接入困难 | 先以脱敏 fixture 验证契约，连接器可替换 |
| 现场演示失败 | Docker Compose、fixture 回退、run replay 和离线模式 |

## 12. 赛区评审映射

| 评审维度 | 本方案回答 | 现场证据 |
|---|---|---|
| 命题理解 | 解决的不是生成更多创意，而是万级 SKU 下的可验证选品决策 | 从趋势证据到试销决策的完整 run |
| 架构完整性 | 数据、知识、Agent、评分、协同、验证与反馈六层闭环 | 状态图、领域对象和 API 契约 |
| 技术创新 | 有界多 Agent、证据约束、语义与数值模型分离、人工可恢复闸门 | 拒绝低可信趋势、节点暂停/恢复、评分分解 |
| 可落地性 | 比赛版和企业版共用领域模型与工作流，仅替换连接器 | Docker Compose、fixture、连接器接口 |
| 业务价值 | 周期、认可率、引用完整率和幻觉率均有验收口径 | 离线评估报告与基线对比 |
| 可推广性 | 品类、国家、IP 和渠道是配置维度而非硬编码流程 | 切换输入配置后复用同一工作流 |

## 13. 评审结论表达

本方案的创新不在于“用一个大模型生成商品文案”，而在于把外部弱信号、名创商品知识、可解释评分、小流量验证和人工决策编排成可恢复、可审计、可度量的产品开发系统。比赛交付的是可运行的核心闭环，企业落地时只需替换数据连接器、权限和阈值配置，即可逐步接入真实商品与门店系统。
