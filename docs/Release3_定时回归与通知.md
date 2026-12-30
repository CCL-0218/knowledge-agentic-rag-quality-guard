# Release 3 US22 · 定时回归与站内通知

本文档记录在质量卫士 Release 2 源码上增量实现 US22 的设计、接口、验证结果和待联调事项。定时任务复用既有 `Evaluation` 创建、执行、指标计算和报告流程，没有另写一套指标逻辑。

## 1. 范围

- 回归计划绑定明确的 `DatasetVersion`，保存版本 digest、参数、裁判配置快照和数据来源快照。
- 支持每日/每周 UTC 时分、启停、立即运行、最近执行时间、下一次执行时间、最近 task ID、最近状态和暂停原因。
- 单进程调度器随 FastAPI lifespan 启动，shutdown 时取消协程；数据库保存可恢复状态。
- 回归完成、完成有异常、失败、中断和门禁状态变化生成站内通知；支持列表、未读数、按未读筛选和标记已读。
- 前端新增“定时回归”和“站内通知”页面及计划创建表单。

不在本次范围：控制变量调参、推荐参数、质量门禁算法本身、报告归档检索、PDF/PNG 生成和只读分享。

## 2. 数据模型

新增两张表，不修改既有 R1/R2 表结构；应用启动时通过 `Base.metadata.create_all(engine)` 按需创建。

### regression_schedules

主要字段：`id`、`name`、`dataset_id`、`dataset_name`、`version_id`、`version_label`、`version_digest`、`case_count`、`frequency`、`day_of_week`、`hour`、`minute`、`enabled`、`created_by`、`created_at`、`updated_at`、`last_run_at`、`next_run_at`、`last_window`、`last_task_id`、`last_status`、`last_gate_status`、`disabled_reason`、`parameters`、`judge_snapshot`、`source_snapshot`、`fixture_acknowledged`。

- `frequency` 为 `daily` 或 `weekly`。
- `day_of_week` 仅在每周计划使用，`0=周一` … `6=周日`；每日计划必须为 `null`。
- 数据库中的时间字段均为 naive UTC。
- `parameters`、`judge_snapshot`、`source_snapshot` 是创建计划时冻结的配置；计划 API 返回时分别使用脱敏后的参数、`judge.safe_config()` 和 `safe_connection()`，不返回 `api_key_encrypted`。

### notifications

字段：`id`、`recipient`、`kind`、`title`、`payload`、`event_key`、`created_at`、`read_at`。

- `recipient` 为质量卫士用户名；每个收件人一条独立记录。
- `event_key` 唯一，用于完成/失败/门禁变化/计划暂停通知去重。
- `payload` 只保存最小汇总，不复制 `snapshot.cases`、题目原文、回答、connection 或裁判凭证。

## 3. 调度周期算法

入口：`app/scheduler.py::compute_next_run(frequency, hour, minute, after, day_of_week=None)`。

1. 若 `after` 带时区，先转换并去掉时区得到 naive UTC；否则直接视为 naive UTC。
2. 每日计划：候选为 `after` 当天的 `hour:minute`；若候选 `<= after`，加 1 天。
3. 每周计划：候选日期为 `after` 当天起偏移 `(day_of_week - after.weekday()) % 7` 天；若候选时间 `<= after`，加 7 天。
4. 返回严格晚于 `after` 的第一个配置时点。

所有时间均按 UTC 固定时分计算，不随部署机器本地时区或夏令时切换调整。测试包含 UTC 跨年边界、周一/周日边界，以及海外夏令时切换日期仍按 UTC 计算。

## 4. 去重机制、单进程假设与重启行为

### 同周期只触发一次

`poll_once(clock=None)` 在进程内 `_poll_lock` 下开启单个数据库事务：

1. 查询 `enabled=true` 且 `next_run_at <= current` 的计划，按 `next_run_at, id` 排序。
2. 在同一事务中校验计划快照、创建 `Evaluation`、更新 `last_run_at/last_task_id/last_status/last_window`，并把 `next_run_at` 推进到 `current` 之后的下一个周期。
3. 事务提交后再调用 `runner.schedule(task_id)` 派发执行器并写审计。

因为任务创建和 `next_run_at` 推进在同一事务内，提交成功后再次轮询或重启不会为同一窗口再创建一个 `Evaluation`。若应用在提交后、派发前崩溃，任务会保留为 `queued`，重启时被标为 `interrupted` 并发送中断通知，但不会重复创建同周期任务。

如果应用停机跨过多个周期，恢复后只按已到期的 `next_run_at` 创建一次任务，并把 `next_run_at` 推进到当前时刻之后的下一个时点，不补跑积压窗口。

### 单进程限制

当前部署必须是单进程、单 worker（`uvicorn --workers 1`，Compose 中仅一个应用实例）。代码中虽然保留了 `with_for_update()` 语句，但 SQLite 不提供行级锁，且当前实现没有跨进程 claim 字段或分布式锁；防重依赖进程内 `_poll_lock` 和单 worker 约束。禁止通过增加 worker 或多实例横向扩展。若未来需要多进程/多实例，必须先与集成人员确认新的 claim/锁 schema 和迁移方案。

### 重启/崩溃恢复

- `app/main.py` lifespan 先把启动前状态为 `queued/running` 的任务改为 `interrupted` 并记录完成时间。
- `scheduler.recover_after_restart()` 查找 `regression_schedules.last_task_id` 指向 `interrupted` 任务的计划，把计划 `last_status` 更新为 `interrupted`，并调用通知服务补发中断通知。
- 中断任务不自动续跑；下一次执行按已推进的 `next_run_at` 进行。
- 调度器采用后台 `asyncio` 协程并通过 `asyncio.to_thread(poll_once)` 执行数据库轮询，避免阻塞 FastAPI 事件循环；`stop()` 取消协程并等待退出。

### 手动立即运行

`POST /api/schedules/{id}/run-now` 走与定时触发相同的版本校验和快照构建路径，创建任务后返回 202；它更新 `last_run_at/last_task_id/last_status`，但不消耗或推进 `next_run_at` 周期。计划已停用或校验失败时返回 409。

## 5. 冻结版本与失效暂停

创建计划时（`POST /api/schedules`）复用既有任务验证逻辑，要求：

- 明确提供 `version_id`，且冻结版本属于所选数据集；不会自动冻结当前草稿。
- 冻结版本 payload 的 SHA-256 与 `DatasetVersion.digest` 一致，样例非空，不含待对齐的 `source_only` 引用，`kb_id` 非空。
- fixture 模式必须显式 `acknowledge_fixture=true`；`guanglian-v1` 业务资料题集不能使用 fixture 回放。
- 启用裁判时，裁判配置必须已启用且通过 `judge_for_task()` 校验（模型名、提示词版本、提示词 SHA-256/全文一致）。
- 参数校验复用 `TaskIn`；`chunk_size` 仅记录，不发送给问答接口或重建索引。

每次定时/手动触发前，`validate_schedule_snapshot()` 重新检查：

- 数据集和冻结版本仍存在，且 `version.digest == schedule.version_digest`。
- 冻结版本仍通过 `validate_frozen_version()`（归属、样例、待对齐、fixture 限制、`kb_id`）。
- 数据来源快照 `mode` 为 `fixture` 或 `http`；fixture 模式已确认。
- 裁判快照仍有效，且计划参数中的 `judge_model` / `judge_prompt` 与裁判快照一致。
- 快照生成过程中出现任何校验异常或意外异常时，计划会在同一事务中设为停用、清空 `next_run_at`、记录脱敏后的 `disabled_reason`，事务提交后发送 `schedule_paused` 通知；不会改用最新草稿或静默替换配置。

被暂停的计划不能直接运行；修复绑定的版本/配置后，通过启用接口重新校验，失败返回 409，成功才重新计算 `next_run_at`。

## 6. API

根地址默认 `http://127.0.0.1:8020`，除健康检查和登录外均需 `Authorization: Bearer <质量卫士登录令牌>`。完整 Schema 可在运行后访问 `/docs` 或查看 `docs/openapi.json`。

### 权限

| 接口 | admin | engineer | business | 未登录 |
|---|---|---|---|---|
| `GET /api/schedules`、`GET /api/schedules/{id}` | 允许 | 允许 | 允许 | 401 |
| `POST /api/schedules` | 允许 | 允许 | 403 | 401 |
| `PATCH/PUT /api/schedules/{id}`、enable、disable、run-now | 允许 | 允许 | 403 | 401 |
| 通知列表/详情/未读数/标记已读 | 仅自己的通知 | 仅自己的通知 | 仅自己的通知 | 401 |

通知的显式产品规则：列表只返回当前登录用户 `recipient` 的记录；访问他人通知返回 403，管理员也不能查看他人通知。所有计划写操作写操作审计。

### 计划接口

- `POST /api/schedules`（201）：创建计划。请求字段继承 `TaskIn`，另加 `name`、必填 `version_id`、`frequency`、`day_of_week`、`hour`、`minute`、`enabled`。
- `GET /api/schedules`：返回全部计划（按 id 倒序）。
- `GET /api/schedules/{id}`：返回单个计划。
- `PATCH /api/schedules/{id}` / `PUT /api/schedules/{id}`：body 为 `{"enabled": true|false}`，幂等启停。
- `POST /api/schedules/{id}/enable`、`POST /api/schedules/{id}/disable`：显式启停。
- `POST /api/schedules/{id}/run-now`（202）：立即运行，返回 `{"task_id":..., "status":"queued"}`。

创建请求示例（尖括号内容为待联调占位符，不是真实配置，不可直接使用）：

```json
{
  "name": "每日基线回归",
  "dataset_id": 1,
  "version_id": 1,
  "frequency": "daily",
  "day_of_week": null,
  "hour": 3,
  "minute": 15,
  "enabled": true,
  "top_k": 5,
  "rerank_enabled": true,
  "brain_version": "<待联调：第二组确认的问答大脑版本>",
  "index_revision": "<待联调：知识中枢确认的真实索引版本>",
  "chunk_size": null,
  "chunk_size_unit": "unknown",
  "judge_enabled": false,
  "judge_model": "not_enabled_release_1",
  "judge_prompt": "not_enabled_release_1",
  "acknowledge_fixture": false
}
```

每周计划把 `frequency` 设为 `"weekly"`，并填写 `day_of_week`（0=周一 … 6=周日）；每日计划必须为 `null`。

计划响应示例（字段固定，时间均为 UTC ISO 字符串）：

```json
{
  "id": 12,
  "name": "每日基线回归",
  "dataset_id": 1,
  "dataset_name": "<数据集名称>",
  "version_id": 1,
  "version_label": "v1-frozen",
  "version_digest": "<64位SHA-256>",
  "case_count": 6,
  "frequency": "daily",
  "day_of_week": null,
  "hour": 3,
  "minute": 15,
  "timezone": "UTC",
  "enabled": true,
  "created_by": "admin",
  "created_at": "2026-01-01T00:00:00",
  "updated_at": "2026-01-01T00:00:00",
  "last_run_at": null,
  "next_run_at": "2026-01-01T03:15:00",
  "last_window": null,
  "last_task_id": null,
  "last_status": null,
  "last_gate_status": null,
  "disabled_reason": "",
  "parameters": {
    "top_k": 5,
    "rerank_enabled": true,
    "brain_version": "<待联调>",
    "index_revision": "<待联调>",
    "chunk_size": null,
    "chunk_size_unit": "unknown",
    "judge_model": "not_enabled_release_1",
    "judge_prompt": "not_enabled_release_1",
    "judge_enabled": false
  },
  "judge": {"enabled": false},
  "source": {"mode": "http", "api_key_configured": true},
  "fixture_acknowledged": false
}
```

### 通知接口

- `GET /api/notifications?unread_only=false&limit=50&offset=0`：当前用户通知列表；`limit` 范围 1—200。
- `GET /api/notifications/unread-count`：返回 `{"unread_count": N, "unread": N}`。
- `POST /api/notifications/read-all`：仅把当前用户未读通知标为已读，返回更新数量。
- `GET /api/notifications/{id}`：查看自己的单条通知；不存在 404，非本人 403。
- `POST /api/notifications/{id}/read` / `PUT /api/notifications/{id}/read`：标记已读；重复调用幂等，已读记录的 `read_at` 不变。

通知响应字段：`id`、`recipient`、`kind`、`title`、`payload`、`created_at`、`read_at`、`read`。

`kind` 取值：

- `regression_completed`：定时/手动回归完成。
- `regression_completed_with_errors`：完成但有故障或裁判未知。
- `regression_failed`：执行失败。
- `regression_interrupted`：重启恢复时发现计划最近任务中断。
- `gate_status_changed`：任务门禁状态与计划上次记录不同。
- `schedule_paused`：计划因版本/配置失效暂停。

完成类通知的 `payload` 仅包含：`schedule_id`、`task_id`、`status`、`scheduled_for`、`manual_trigger`、`metrics`（仅白名单汇总键）、`gate_status`、`gate_status_display`、`timezone`。门禁变化另含 `previous_gate_status`；暂停通知含 `status`、`reason`、`next_run_at`、`timezone`。不包含题目原文、`ground_truth`、回答、`connection`、`api_key` 或裁判密钥。

重试子任务（snapshot 含 `retry`）属于诊断子集，不会生成计划级完成/门禁通知。

### 门禁状态展示

`notifications.py::_extract_gate_status()` 依次读取任务 `summary.gate_status`、`snapshot.gate_status` 以及 `summary/snapshot` 下的 `gate` / `gate_result` 字典中的 `status`，仅接受 `pass`、`fail`、`inconclusive`、`disabled`。没有明确门禁结果时 `gate_status` 为 `null`，`gate_status_display` 显示 `待联调`，不会将缺失或未知显示为 `pass`。本模块不计算门禁。具体字段名、展示文案和摘要口径需与负责人 3 联调确认。

## 7. 配置与运行

- `SCHEDULER_ENABLED`：默认 `1`；`0/false/off/no` 关闭调度协程。测试通过 `tests/conftest.py` 设为 `0`。
- `SCHEDULER_POLL_SECONDS`：默认 `30`，最小 `0.1`；非法值回退为 `30`。

本机启动后，使用 admin 或 engineer 登录，在“评估数据集”冻结版本，再进入“定时回归”创建计划并“立即运行”；完成后进入“站内通知”查看并标记已读。

## 8. 本机验证与结果

以下结果在隔离 SQLite、fixture/本地协议桩下取得，未调用真实第二组服务或真实 LLM。

```powershell
# 后端测试（项目根目录）
& 'C:\Users\50872\Documents\Codex\2026-10-25\ni-h\work\venv\Scripts\python.exe' -m pytest -q

# 前端构建（frontend 目录）
npm run build

# 浏览器验收（先启动 scripts/verify_r3_server.py，再运行 frontend/browser-r3-smoke.mjs）
python scripts/verify_r3_server.py
node frontend/browser-r3-smoke.mjs
```

- 后端：37 passed, 1 warning（Starlette TestClient 的 anyio 弃用警告，不影响功能）。
- 前端：`npm run build` 成功，产物在 `frontend/dist`。
- 浏览器 smoke：fixture 数据下通过创建计划、UTC 每日显示、立即运行、完成通知、标记已读、停用/启用计划；见 `artifacts/release3-browser-validation.json`。

上述 37 项结果在保留 R2 既有语料的工作区取得。交付压缩包由 `scripts/package_release3.py` 生成，按禁止提交真实业务原文的要求排除 `corpora/guanglian-v1`（含业务原件、原文文本和派生题目引文）；仅有压缩包时 `tests/test_source_corpus.py` 会因缺少语料失败，其余测试不依赖该目录。`artifacts/`、`data/`、`*.db`、`.env` 同样不随代码提交。

## 9. 待联调清单（不得用示例值代替真实配置）

以下事项尚未获得上下游确认，统一登记为“待联调”：

1. 第二组真实评测服务地址、`EVALUATION_TOKEN`、授权 `EVALUATION_KBS` 范围和真实 `kb_id` 映射。
2. 知识中枢真实索引版本 `index_revision`、`chunk_size`/单位、以及每个 `DatasetVersion` 与真实索引版本的绑定关系。
3. 第二组当前问答契约版本与部署环境；真实 `brain_version` 取值。
4. 真实裁判模型名、OpenAI 兼容 `base_url`、密钥、提示词版本和启用状态。
5. 负责人 3 的门禁判定字段、状态值、通知摘要展示文案与 `gate_status_display` 规则。
6. MySQL 容器实机验证；若未来需要多 worker/多实例，需确认数据库 claim/锁字段和迁移方案。
7. 通知保留期限、分页上限和是否需要站外渠道；当前仅站内收件箱，默认返回最近 50 条、最多 200 条。
8. 是否调整“管理员不能查看他人通知”的规则；当前按显式规则返回 403。

## 10. 已知限制

- 仅支持单进程、单 worker；不宣称多 worker 安全。
- 只保证同周期不重复创建任务；不补跑停机期间错过的多个历史周期。
- 重启后未完成任务标记为 `interrupted`，不自动续跑，依赖下一次计划时点。
- 门禁结果需由其他模块写入任务快照/汇总；本模块只读取并通知，缺失时显示“待联调”。
- 通知为轮询式站内收件箱，前端未接入 WebSocket 实时推送；未读数在导航和任务完成后刷新。
- SQLite 与 MySQL 的 DDL 由 SQLAlchemy `create_all` 维护；`docs/schema.mysql.sql` 仅作参考，尚未在 Docker MySQL 中实机验证。
