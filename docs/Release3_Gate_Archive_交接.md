# R3 交接说明 · 质量门禁与报告归档（US21 / US23）

本文件对应「Agent 任务书 3：质量门禁与报告归档」，基于同一份质量卫士 R2 源码开发。
第二组 `brain-of-ask-and-answer-full` 仅作接口参考，未引入其任何配置或原文。

## 1. 新增/变更文件

| 文件 | 说明 |
|---|---|
| `app/gate.py` | 门禁配置、配置快照、纯判定函数 `evaluate()`、runner 完成钩子 `finalize_gate()`、向后兼容迁移 `ensure_schema()`、`GET/PUT /api/gate/config` |
| `app/archive.py` | `GET /api/archive`、`GET /api/archive/{task_id}`，显式过滤 + 上限分页 + 摘要白名单 + 审计 |
| `app/schemas.py` | 新增 `GateConfigIn`、`ArchiveQueryIn` |
| `app/db.py` | `Evaluation` 新增可空列 `gate`（JSON） |
| `app/main.py` | lifespan 调用 `ensure_schema`；创建任务时写入 `snapshot["gate"]`；`task_dict` 返回 `gate`；报告导出写 `archive.export` 审计；注册新路由 |
| `app/runner.py` | 任务完成 / 失败时在同一事务内原子写入门禁判定（保留 `finalize_gate` 独立服务函数） |
| `app/release2.py` | 看板 `gate_status` 与 `gate` 由快照驱动，取代硬编码 `not_enabled_release_2` |
| `app/report.py` | DOCX 报告新增「质量门禁结论」表，与任务 API / JSON 报告一致 |
| `frontend/src/gate.js` | 独立门禁 UI 模块（状态标签、说明、逐项明细），供负责人 5 集成，未改共享入口结构 |
| `frontend/src/release2.js` | 看板门禁徽标改为快照驱动（一处替换） |
| `tests/test_gate_archive.py` | 门禁真值表、快照隔离、端到端一致性、归档过滤分页与审计测试 |

路由占用：`/api/gate/config`、`/api/archive`、`/api/archive/{task_id}`。未创建 `app/r3.py`，不与负责人 1/2/4/5 的路由冲突；如后续集中到 `app/r3.py`，可整体 include 这两个 router。

## 2. 字段定义

### 2.1 门禁配置 `GET/PUT /api/gate/config`
```json
{
  "enabled": true,
  "thresholds": {"recall": 0.8, "precision": 0.8, "faithfulness": 0.8, "relevancy": 0.8},
  "minimum_scored_samples": 10,
  "config_version": 1,
  "updated_at": "2026-12-30T...Z",
  "updated_by": "admin"
}
```
- 默认 `enabled=false`、`thresholds={}`（`Setting` id=4）。不预置任何「示例阈值」。
- `PUT` 仅 admin；`GET` 沿用现有只读角色（admin/engineer/business）。
- 启用时必须显式给出四项 0–1 阈值；阈值之外的指标名、越界值、非法最低样本数一律 422。

### 2.2 门禁快照对象 `gate`（任务 API、看板、JSON/DOCX 报告同一结构）
```json
{
  "status": "pass|fail|inconclusive|disabled",
  "enabled": true,
  "thresholds": {"recall": 0.8, "precision": 0.8, "faithfulness": 0.8, "relevancy": 0.8},
  "metrics": {"recall": 0.9, "precision": 0.85, "faithfulness": 0.9, "relevancy": 0.88},
  "denominators": {"recall": 20, "precision": 20, "faithfulness": 18, "relevancy": 18},
  "minimum_scored_samples": 10,
  "reasons": ["四项指标均达到阈值且有效样本充足"],
  "evaluated_at": "2026-12-30T...Z",
  "config_version": 1,
  "legacy": false,
  "config_source": "snapshot"
}
```
- `metrics` 中缺失值保留 `null`，永不转 0、不参与均值。
- `denominators`：Recall/Precision = `summary.scored_count`，Faithfulness/Relevancy = `summary.judge_scored_count`。
- `config_source="snapshot"` 表示依据任务创建时复制的 `snapshot["gate"]`；`legacy=true` 表示旧 R2 任务无快照。

## 3. 门禁真值表（判定顺序，自上而下短路）

| 顺序 | 条件 | `status` | 说明 |
|---|---|---|---|
| 1 | 无 `snapshot["gate"]` | `disabled` (`legacy=true`) | 旧 R2 任务，显示「旧版未评估」，不伪造历史结论 |
| 2 | `enabled=false` | `disabled` | 门禁未启用，永不呈现为 pass |
| 3 | `snapshot.retry` 存在 | `inconclusive` | 失败重试子集，非完整全量 |
| 4 | 任务状态非 `completed`/`completed_with_errors` | `inconclusive` | 未完成 / 失败 / 中断 |
| 5 | `fault_count>0` 或 `judge_unknown_count>0` 或 `completed_with_errors` | `inconclusive` | 问答/裁判故障影响可判定性；仅有查询失败不是质量通过 |
| 6 | 任一必需指标为 `null` | `inconclusive` | 未知保留 `null`，例：裁判 unknown / 缺失 |
| 7 | 任一指标有效分母 < `minimum_scored_samples` | `inconclusive` | 有效样本不足 |
| 8 | 四项均有值且达标、无阻断故障 | `pass` | — |
| 9 | 四项均有值，至少一项 < 阈值 | `fail` | 写明低于阈值的项 |

> 任务书允许「任务故障符合明确失败规则时可 fail 并写明原因」。本实现统一按保守策略将故障归入 `inconclusive`，不自动判 fail，避免把运行异常误作质量结论。如需明确失败规则，可在后续版本增加独立策略字段。

## 4. 快照不可变与迁移兼容

- **配置快照**：`POST /api/evaluations` 创建任务时调用 `gate.config_snapshot()` 复制启用状态、四项阈值、最低样本数、配置版本到 `snapshot["gate"]`。事后修改全局配置不影响历史任务。
- **判定快照**：`runner.execute` 在将 `task.status` 更新为终态的**同一事务内**计算并写入 `task.gate`（异常路径同理），保证读方看到终态状态时必定读到已持久化的门禁结论，避免「状态已完成但门禁尚未写入」的竞态；多次读取结果稳定。`gate.finalize_gate(task_id)` 作为独立服务函数保留，供其他模块（如定时回归）调用。`gate_of()` 对旧 R2 任务回退为 `disabled`/旧版未评估。
- **数据库兼容**：仅新增可空列 `evaluations.gate`；`ensure_schema()` 用 `inspect` 检测缺列后 `ALTER TABLE ... ADD COLUMN gate JSON`，对已有 R1/R2 SQLite/MySQL 库向后兼容。不删改旧账号、样例、任务和冻结版本。

## 5. API 请求示例（均为离线教学验证值，非真实配置）

```bash
# 读取配置
curl -H "Authorization: Bearer <质量卫士令牌>" http://127.0.0.1:8020/api/gate/config

# 更新配置（admin）
curl -X PUT -H "Authorization: Bearer <质量卫士令牌>" -H "Content-Type: application/json" \
  -d '{"enabled":true,"thresholds":{"recall":0.8,"precision":0.8,"faithfulness":0.8,"relevancy":0.8},"minimum_scored_samples":10}' \
  http://127.0.0.1:8020/api/gate/config

# 归档检索（显式过滤 + 上限分页，limit 1–100）
curl -H "Authorization: Bearer <质量卫士令牌>" \
  "http://127.0.0.1:8020/api/archive?dataset_id=3&gate_status=pass&start=2026-12-01&end=2026-12-31&limit=20&offset=0"

# 归档下钻摘要（仅列表级摘要 + gate，不含逐题原文）
curl -H "Authorization: Bearer <质量卫士令牌>" http://127.0.0.1:8020/api/archive/12
```

归档筛选参数：`dataset_id`、`version_id`、`start`/`end`（YYYY-MM-DD，含边界）、`gate_status`、`task_status`、`limit`(1–100)、`offset`(≥0)，按创建时间升序。非法状态值、非法日期、起止倒置、越界分页返回 422。

审计动作：`gate.config.update`、`archive.search`、`archive.view`、`archive.export`、`report.export`。审计 detail 仅含过滤参数/任务编号/门禁状态，不含密钥、逐题问答、裁判理由或授权原文。

## 6. 报告展示样例

DOCX 报告顶部新增「质量门禁结论」章节：
- 门禁状态：`通过（pass）` / `未通过（fail）` / `无法判定（inconclusive）` / `未启用（disabled）` / `旧版未评估（disabled）`
- 判定时间、配置版本、最低有效样本数、判定说明（reasons）
- 五项列表：指标、实测值（缺失显示「不适用 / 未启用」）、阈值、有效分母、判定（未知/低于阈值/达标）

`gate.js` 提供 `GATE_LABELS`、`GATE_HINTS`、`gatePanel` 供负责人 5 融入任务详情与归档下钻；`disabled`、`inconclusive`、`pass` 使用不同颜色徽标与说明。

## 7. 测试命令与结果

```bash
# 后端（隔离 SQLite + 离线教学夹具 + 协议桩裁判）
python -m pytest -q
# 结果：38 passed, 4 skipped（4 个跳过项为依赖真实授权业务原文的 R2 test_source_corpus，
#        因安全要求原文不纳入提交包；完整语料环境下自动启用）

# 前端构建
cd frontend && npm ci && npm run build
```

门禁验收覆盖：全项达标+样本充足=pass；任一低于阈值=fail；未启用=disabled；任一 null/unknown、分母不足、运行故障、重试子集不能 pass 且未知保留 null；任务创建时配置快照、事后改全局配置不改变历史；看板/JSON/DOCX/任务 API 状态一致；旧 R2 任务 disabled 不补判；归档边界日期、无结果、错误状态值、分页边界、结果不含原文与密钥；只读角色不能改配置；审计不含密钥或完整原文。

## 8. 未确认事项（登记待联调，不用示例值代替真实配置）

以下均未在本次实现中假定真实值，等待上下游确认后由联调负责人通过受控方式配置：

1. **知识库范围**：真实 `kb_id`、`EVALUATION_KBS` 授权清单、第一组知识库 UUID 与别名映射（第 3 节参考文档中的 `fixture`、`207`、`hr` 仅为教学/示例值）。
2. **索引版本**：`index_revision` / `corpus_revision` 的真实版本号，以及金标 `(doc_id, chunk_id)` 是否属于同一索引版本；`chunk_size` 独立索引与全题 UUID 映射尚未提供。
3. **字段口径**：第二组契约版本、身份/租户映射、同题多金标规则、裁判金标粒度、`contexts` 与 `attempts[0].retrieved` 的最终字段确认（见第二组 `docs/任务三对接.md` 末段「尚需确认」）。
4. **门禁阈值与最低样本数**：四项阈值与 `minimum_scored_samples` 的真实上线值需由管理员/质量负责人确认；默认关闭，不预置示例阈值。
5. **凭证与密钥**：`EVALUATION_TOKEN`、裁判 API Key、生产账号均由受控渠道提供，不写入源码、夹具、文档或 Git。
6. **真实跨组联调**：本次仅为协议/mock 验收通过，真实服务不可用时明确标注「真实联调待完成」，不把 fixture 结果宣称为真实模型质量。

## 9. 交接给其他负责人

- **负责人 1/2/4**：门禁判定通过 `gate.evaluate(snapshot, summary, status)` 独立提供；任务完成钩子 `gate.finalize_gate(task_id)` 由 runner 调用，可直接复用稳定响应字段 `task["gate"]` 与 `dashboard.points[].gate_status`。
- **负责人 5**：`frontend/src/gate.js` 提供门禁标签、说明与明细模板，任务详情/报告/归档下钻统一读取 `task.gate`；看板徽标已接入 `dashPoint.gate_status`。
