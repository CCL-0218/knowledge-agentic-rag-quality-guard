# Agent 任务书 2：控制变量实验

## 给 Agent 的任务

你负责质量卫士 R3 的 US19/US20：创建并执行控制变量实验、比较实验组、保存结论与推荐。先阅读本任务书、`03-接口与数据约定.md`、`04-R3功能与验收清单.md`、R2 的 `docs/Release2_API.md`。在现有冻结版本、评测任务和报告基础上扩展，不重写 runner 或数据集功能。

## 用户工作流

1. 选一个已完成的完整基线评测任务。
2. 选择一个待测变量：`top_k`、`rerank_enabled` 或在真实条件具备时 `chunk_size`。
3. 配置一个或多个实验变体；系统校验公平性后为每个变体创建关联完整评测任务。
4. 查看每组四项指标、各自有效样本数、故障数和差值；数据不足时展示未知/样本不足。
5. 人工填写结论、推荐配置、限制说明并保存。不能仅因均值最大就自动宣称“最优”。

## 检查入口

- 任务和冻结版本 API：`app/main.py`、`app/release2.py`
- 快照、实验 ORM 与 schema：`app/db.py`、`app/schemas.py`
- 指标：`app/metrics.py`、`app/runner.py`
- 前端主页面和 R2 模块：`frontend/src/main.js`、`frontend/src/release2.js`
- 测试：`tests/` 与 `frontend/*smoke*.mjs`

## 数据和公平性约束

- 基线任务必须是 completed 或 completed_with_errors 的完整任务，不得带 `snapshot.retry`；不允许从失败重试子集开始实验。
- 所有组必须使用相同 `dataset_version` digest、完全相同的 case ID 集合、KB、问答服务来源、裁判模型/模板/温度快照和非实验参数。
- 一次实验只能改变一个变量；top_k 值不同或 rerank bool 不同；重复值、空组、越界值、缺少结论说明要校验。
- 变体要记录基线任务 ID、各执行任务 ID、参数快照、运行状态、结果摘要、指标分母、失败数和创建者。
- 任务异步执行时实验总体状态应能表达 queued/running/completed/completed_with_errors/failed，并能从任务刷新。
- `chunk_size` 不是第二组问答 API 参数。只有用户提供已重建索引的真实 `index_revision`、正确 kb alias、每条样例的真实 `(doc_id, chunk_id)` 映射后才能运行；映射应覆盖完整冻结数据集。拒答题必须映射为空。不能只改 snapshot 数字或把 chunk_size 发给 query。
- 保存结论是人工解释与推荐，不得篡改原始 task/result；保留限制和证据链接。

## API 建议

与负责人 1 确认路由后再编码。建议语义：

- `POST /api/experiments`：创建/校验实验并启动变体任务，返回 experiment ID 与子任务 ID。
- `GET /api/experiments`、`GET /api/experiments/{id}`：列表、状态和比较数据。
- `PUT /api/experiments/{id}/conclusion`：保存人工结论、推荐、限制。
- 如果拆分创建与运行，另设明确的 run API，重复请求需幂等或冲突返回。

请求校验优先复用项目 Pydantic 输入模型；响应避免携带完整逐题原文，详情需要逐题时复用现有权限保护的评测结果 API。

## UI 要求

提供实验列表、创建表单、实验详情/对照表、结论编辑区。必须显著显示“公平性检查通过/阻止原因”、冻结版本 digest、变化变量、基线参数、运行状态、每项分母和“mock/真实”数据来源。chunk_size 不具备条件时展示“待联调”和缺少材料，不显示可直接运行的按钮。

## 测试要求

- 基线未完成、重试子集、不同冻结 digest、裁判快照不同、case 集合不同、变量多改、重复值均拒绝。
- top_k/rerank 变体调用实际参数并生成独立任务，结果任务可追溯到实验。
- chunk_size 完整映射可按每题替换 references；缺映射、拒答题非空映射、非真实 UUID 或不同 KB 被拒绝。
- 某组失败、裁判未知或样本不足时，对照展示 unknown/错误状态，不把 None 归零。
- 结论可保存/再次读取，但不能改写任务快照/结果。
- 页面 smoke 覆盖创建、查看、错误提示和结论保存；前端构建通过。

## 不在此任务范围

不负责定时调度、通知、门禁配置本身、共享链接 token、安全汇总、PDF/PNG 生成。需要复用的 API 先与相应负责人确认字段，不直接调整其数据库模型。

## 完成时交接

列出路由和样例请求响应、实验公平性校验、chunk_size 前置条件、测试结果、手工演示步骤和待其他组确认项。明确哪些结果来自 mock/fixture，避免把它们解释为真实参数收益。


## 与任务一共享实现的接入要求

任务一增量合入后，变体任务必须复用 pp.r3_experiments.create_evaluation(body, actor, connection_snapshot, judge_snapshot)，不要在实验路由里自行插入 Evaluation 或直接调用 runner。普通参数实验使用基线任务冻结的 connection/judge 快照；索引映射实验还要通过共享创建函数的 uthorized_kb_ids、index_bindings 和全题 UUID 校验。任务一新增的 POST /api/r3/evaluations 是冻结版本的通用入口，实验变体也必须保持同样的验证语义。
