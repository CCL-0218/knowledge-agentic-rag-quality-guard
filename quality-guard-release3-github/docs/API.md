# Release 1 API 调用说明

> 历史 R1 说明。当前新增接口见 Release2_API.md，实际 Schema 以 openapi.json 为准。

本地根地址 `http://127.0.0.1:8020`。完整 Schema 见本目录 `openapi.json` 或运行后的 `/docs`。所有业务接口使用 `Authorization: Bearer <质量卫士登录令牌>`；该令牌不同于第二组独立评测令牌。

## 权限

| 角色 | 数据集 | 连接配置 | 执行任务 | 报告 | 用户和审计 |
| --- | --- | --- | --- | --- | --- |
| admin | 读写 | 读写和测试 | 可以 | 只读与导出 | 可以 |
| engineer | 只读 | 脱敏读取和测试 | 可以 | 只读与导出 | 不可以 |
| business | 不可以 | 不可以 | 不可以 | 只读与导出 | 不可以 |

## 认证与配置

- `POST /api/auth/login`：`{"username":"admin","password":"设置的密码"}`，返回 access_token 和用户角色。失败 401。
- `GET /api/auth/me`：读取当前用户。
- `POST /api/users`：管理员创建账号，字段 username、password（至少 10 位）、role。
- `GET /api/config`：脱敏读取配置。
- `PUT /api/config`：管理员保存 mode（fixture/http）、base_url、api_key、timeout_seconds、concurrency、requests_per_second、knowledge_base_url。api_key=null 或省略表示不修改，空字符串表示清除。响应不包含明文或密文。
- `POST /api/config/test`：字段同第二组请求，可测试当前保存配置；返回 ok、request、response 或 error，不发送金标。
- `GET /api/config/last-test`：读取最近测试结果。

## 数据集与标注

- `GET/POST /api/datasets`：列表或新增。新增字段 name、kb_id、description、corpus_revision。
- `PUT /api/datasets/{id}`：编辑。存在样例时不能更换 kb_id，避免金标跨库混用。
- `DELETE /api/datasets/{id}?confirm=true`：二次确认后删除，返回保留的历史任务数；未确认返回 409。
- `GET/POST /api/datasets/{id}/cases`：列表或新增三元组样例。
- `PUT/DELETE /api/datasets/{id}/cases/{case_id}`：编辑或删除样例。

样例请求：

```json
{
  "external_id": "E01",
  "question": "年休假需要提前几天申请？",
  "ground_truth": "原则上提前 5 个工作日。",
  "references": [{"doc_id":"GL-HR-2024-006","chunk_id":"hr-19"}],
  "reference_chunk_ids": ["hr-19"],
  "scenario": "positive",
  "expected_refusal": false,
  "previous_question": "",
  "evidence_preview": []
}
```

references 是带文档 ID 的主证据字段。非拒答题必须有证据；正向题 1—3 条；拒答题可为空；指代题需要 previous_question。片段标识支持第一组 UUID 和教学 ID，不限定为纯 UUID。ID 格式检查不等于已确认片段在上游存在，正式金标需要人工核对。

- `GET /api/knowledge/bases`：代理第一组库列表。
- `GET /api/knowledge/bases/{uuid}/documents`：代理文档列表。
- `GET /api/knowledge/documents/{uuid}/chunks`：代理子块列表。教学别名不能直接替代 UUID。
- `POST /api/demo/load`：仅 fixture 模式显式加载交接包教学样例，按库分组，不是通用批量导入接口。

## 评测与报告

`POST /api/evaluations`：返回 HTTP 202、task_id 和 queued。示例：

```json
{
  "dataset_id": 1,
  "top_k": 5,
  "rerank_enabled": true,
  "brain_version": "group2-v0.3",
  "index_revision": "已确认的索引版本",
  "chunk_size": 400,
  "chunk_size_unit": "characters",
  "acknowledge_fixture": true
}
```

chunk_size 是元数据，不触发索引变更。当前 judge_model、judge_prompt 仅允许 not_enabled_release_1；不传则使用这一默认值。

- `GET /api/evaluations`：任务列表。
- `GET /api/evaluations/{id}`：状态、进度、完整输入快照与汇总。
- `GET /api/evaluations/{id}/results`：单题 request、response、case、metrics、cited_chunk_ids 和异常原因。
- `GET /api/evaluations/{id}/report?format=json|docx`：已完成任务报告下载，未完成返回 409。
- `GET /api/audit`：管理员查看最近 200 条审计。

状态：queued → running → completed / completed_with_errors；不可恢复执行错误为 failed；服务重启发现未完成任务为 interrupted。

结果 metrics 中 recall、precision 为 0—1 或 null，hits/misses 为复合证据 ID；fault 或拒答不适用不能转换成 0 分。faithfulness/relevancy 在 R1 为 null。原始响应中的 attempts 和 contexts 为后续裁判保留。

## 统一失败约定

401 未登录或登录失效；403 角色无权；404 记录不存在；409 名称冲突、未确认删除或状态冲突；422 参数校验失败；502 知识中枢代理调用失败。

单题上游故障在任务结果中记录并继续后续样例，不把整轮请求改成 HTTP 500。错误详情不保存模型密钥。
