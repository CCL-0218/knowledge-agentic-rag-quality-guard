# Release 2 API

根地址 http://127.0.0.1:8020，Bearer 为质量卫士登录令牌。admin 管理数据与配置；admin/engineer 执行评测、读取配置和归因；business 只读任务/看板/报告。完整 Schema 在 openapi.json 和 /docs。

## 数据集与版本

- POST /api/datasets/{id}/versions，body {"label":"v1-验收集"}：冻结，返回编号、digest、数量/占比及快照。
- GET /api/datasets/{id}/versions：版本列表；原草稿删除后仍保留。
- GET /api/versions/{id}：不可编辑的详情。
- POST /api/versions/{id}/copy，body {"name":"新草稿"}：复制为可编辑数据集。
- GET /api/cases/template?format=csv|json：下载模板。
- POST /api/datasets/{id}/import，body {"format":"csv|json|jsonl","content":"完整文件内容"}：返回 success_count、failed_count、inserted_ids、errors[{row,error}]。JSON 数组行号为项序号，CSV 为记录起始物理行号（含表头），JSONL 为物理行号。单次最多 5000 条。
- GET /api/datasets/{id}/export?format=csv|json&scenario=...&version_id=...：导出草稿或冻结版本，可按四场景筛选。
- 样例增加 history:[{role:user|assistant,content:...}]、rationale。前一问须与 history 最后一条用户消息一致，或自动推导。
- POST /api/demo/release2：显式加载原创六题教学集，仅 fixture 模式。

## 裁判与任务

- GET /api/judge/config：脱敏配置和固定模板。
- PUT /api/judge/config：admin 保存 enabled、base_url、model、api_key、prompt_version、provider_revision、timeout_seconds、max_tokens、temperature（仅 0）。api_key=null 保持旧值，空字符串清除。
- POST /api/evaluations：增加 version_id、judge_enabled。版本省略时自动冻结草稿；裁判启用但未保存有效配置返回 422。模型和模板从保存配置冻结，不接受冒充已生效的参数。
- 结果新增 judge:{status,faithfulness:{score,reason},relevancy:{score,reason},raw_response,...} 和 metrics 中两项分数、judge_status。
- 状态包括 scored、unknown、not_configured、not_applicable_refusal、not_applicable_fault。缺分为 null，拒答单独统计。

## 重试与分析

- POST /api/evaluations/{id}/retry，body {"kind":"query|judge","result_ids":[]}：空数组重试所有对应失败项，非空只能选择本任务该类失败结果。202 返回新 task_id、parent_task_id 和样例数。原记录不改写；裁判重试复用答案/上下文。
- GET /api/evaluations/{id}/bad-cases：支持 scenario、metric=any|recall|precision|faithfulness|relevancy、threshold=0—1、category。
- PUT /api/evaluations/{id}/results/{result_id}/annotation，body {"category":"missed_retrieval|misranking|hallucination|over_refusal|false_answer|other|unclassified","note":"人工说明"}。
- GET /api/dashboard：支持 dataset_id、version_id、start/end（YYYY-MM-DD），返回完整任务点、最新点、参数与裁判身份、指标有效数量、quality_score 和 R3 门禁状态（pass/fail/inconclusive/disabled）。自动排除重试子集，缺分保留 null；旧 R2 任务显示 disabled/legacy，不补判历史门禁。

重试固定原始参数与裁判快照。如需变更模型或索引，请创建新任务。趋势按相同输入版本、参数、裁判和来源比较；参数分组仅展示，不自动推荐最优参数。
