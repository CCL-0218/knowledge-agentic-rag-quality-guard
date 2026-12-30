# Release 3 API

Release 3 复用 Release 1/2 的登录令牌、角色依赖、任务与看板数据，不改变第二组问答接口。R3 分享和导出接口只读取已完成的本地评测快照。

根地址默认为 `http://127.0.0.1:8020`。`Authorization: Bearer <登录令牌>` 沿用现有规则：`admin`、`engineer` 可创建和撤销分享；`admin`、`engineer`、`business` 可导出看板。公开分享读取接口不需要登录。

## 看板导出快照

`POST /api/dashboard/export-snapshot`

请求：

```json
{
  "format": "png",
  "filters": {
    "dataset_id": 12,
    "version_id": null,
    "start": "2026-12-01",
    "end": "2026-12-31",
    "task_id": 34,
    "group_by": "scenario"
  }
}
```

- `format` 为 `png` 或 `pdf`。
- `filters` 与 `/api/dashboard` 的筛选口径一致；`task_id` 必须属于当前筛选后的完整任务集合。
- 服务端重新应用筛选、排除失败重试子集，并写入操作审计 `dashboard.export`。
- 返回 `quality-dashboard-export-v1` 快照，包含 `generated_at`、已应用筛选项、`dashboard` 和 `selected_task_id`。响应不包含逐题结果。
- 当前筛选为空时返回 `409`；所选任务不在范围内时返回 `422`；日期规则沿用 `/api/dashboard`。

PNG/PDF 二进制由浏览器根据该快照和当前 ECharts 图像在本机生成，不上传第三方。导出图标题写入生成时间、筛选范围、冻结版本、任务时间、数据来源和指标缺失说明。

## 分享管理

### 创建分享

`POST /api/shares`

按任务：

```json
{
  "scope": "task",
  "evaluation_id": 34,
  "expires_hours": 24
}
```

按当前筛选看板：

```json
{
  "scope": "dashboard",
  "expires_hours": 24,
  "filters": {
    "dataset_id": 12,
    "start": "2026-12-01",
    "end": "2026-12-31",
    "task_id": 34,
    "group_by": "scenario"
  }
}
```

- `expires_hours` 范围为 1—120。
- `task` 范围要求任务状态为 `completed` 或 `completed_with_errors`。
- `dashboard` 范围要求筛选后有完整任务；未传 `task_id` 时使用筛选中最新任务。
- 服务端保存创建时的安全摘要，不随后续看板变化；数据库只保存 token 的 SHA-256 摘要。
- 明文 `token` 和 `url` 只在本创建响应中返回一次。列表和审计日志均不含明文 token 或摘要。
- 返回分享编号、范围、创建人、创建时间、到期时间、状态、一次性 `token` 与 `/#share=<token>` 相对 URL。

### 列出分享

`GET /api/shares?evaluation_id=34`

- `admin` 可查看全部；`engineer` 只可查看本人创建的记录；`business` 返回 `403`。
- 返回 `active`、`expired` 或 `revoked` 状态，不返回 token 明文或 token 摘要。

### 撤销分享

`POST /api/shares/{id}/revoke`

- 创建人或 `admin` 可撤销；其他 `engineer` 对不属于自己的记录统一得到 `404`。
- 撤销操作可重复调用；首次写入撤销时间和操作人，并进入 `share.revoke` 审计。
- 撤销后原链接、过期链接、错误链接和不存在链接统一返回 `404 {"detail":"分享链接不可用"}`。

## 公开只读分享

`GET /api/public/shares/{token}`

- 无需登录，不读取 Authorization。
- 响应使用 `Cache-Control: no-store`、`X-Robots-Tag: noindex, nofollow` 和 `Referrer-Policy: no-referrer`。
- 明文 token 只用于本次摘要查找，不写入数据库、审计或响应。
- 响应严格使用 `quality-share-v1` 字段白名单：

| 层级 | 允许返回 |
|---|---|
| 顶层 | `schema_version`、`scope`、`published_at`、`expires_at`、`summary`、`scope_details` |
| `summary` | `task_id`、`status`、`created_at`、`completed_at`、`source`、`dataset_version`、`metrics`、`valid_counts`、`quality_score`、`gate` |
| `dataset_version` | 冻结版本编号、脱敏标签、数据集 digest |
| `metrics` | Recall、Precision、Faithfulness、Relevancy；缺失保持 `null` |
| `gate` | 读取任务冻结门禁状态 `pass|fail|inconclusive|disabled`；旧任务显示 `disabled` / 旧版未评估，不在分享层重新计算 |
| `scope_details` | 任务范围数量、首末任务时间、允许的筛选编号/日期/分组 |

响应禁止包含：逐题问题、标准答案、模型回答、上下文、引用、裁判理由、人工归因、用户名、任务创建人、请求参数、完整任务快照、API 地址、API Key、token 明文、token 哈希和其他配置凭证。

## 角色与兼容性

| 操作 | admin | engineer | business | 未登录 |
|---|---:|---:|---:|---:|
| 导出看板快照及审计 | 允许 | 允许 | 允许 | 401 |
| 创建/列出/撤销分享 | 允许 | 允许，仅本人记录 | 403 | 401 |
| 读取有效公开分享 | 无需令牌 | 无需令牌 | 无需令牌 | 允许 |

Release 3 复用现有 `share_links` 表并在启动时仅补充 `scope`、`revoked_by`、`payload` 列；不会改写 R1/R2 任务、结果或冻结版本，也不会保存 token 明文。


当前接口实现见 OpenAPI /docs 与 docs/openapi.json。US24 公开摘要中的门禁状态由 US21 任务冻结结果提供；浏览器导出显示同一状态。
