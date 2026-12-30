# Agent 任务书 3：质量门禁与报告归档

## 给 Agent 的任务

你负责 R3 US21/US23：四项指标门禁、把判定快照加入任务详情/报告，以及归档报告检索审计。先读本任务书、`03-接口与数据约定.md`、`04-R3功能与验收清单.md`、`app/metrics.py`、`app/release2.py` 的看板逻辑、`app/report.py` 和 `docs/Release2_API.md`。

## 判定语义

- 指标集合固定为 `recall`、`precision`、`faithfulness`、`relevancy`，阈值为 0–1。
- 配置状态未启用 → `disabled`。
- 已启用但任务非完整全量、有效样本不足、任一必需指标缺失/裁判 unknown、问答/裁判故障影响可判定性 → `inconclusive`（任务故障符合明确失败规则时可以 fail，但要写明原因）。
- 数据足够且各项均达到阈值 → `pass`。
- 数据足够且任一指标低于阈值 → `fail`。
- 缺失值永远不能转成 0 或参与均值。仅有“查询失败”本身不能被误解成质量通过。

## 实现目标

1. 管理员可配置/更新四个阈值、最低有效样本数和启用状态；执行任务时把配置复制到快照。
2. 每个完整评测任务完成后能得到可复现的门禁计算，保留状态、阈值、指标、分母、失败/未知原因和判定时间。
3. 任务详情、看板与 JSON/Word 报告呈现同一门禁结论。旧 R2 任务没有门禁快照时显示 `disabled`/旧版未评估，不能伪造历史结论。
4. 提供归档检索，支持数据集/版本、日期范围、门禁状态、任务状态等可解释过滤；分页有上限，结果按创建时间排序。
5. 对归档查看/导出写审计记录；不将授权原文复制到检索索引或公开摘要。

## 代码入口与协作

- 主任务创建/报告：`app/main.py`
- R2 dashboard：`app/release2.py`
- ORM/schema：`app/db.py`、`app/schemas.py`
- 指标聚合：`app/metrics.py`
- DOCX：`app/report.py`
- 页面：`frontend/src/main.js`、`frontend/src/release2.js`

与负责人 1/2/4/5 约定门禁快照字段和路由。若需要主任务完成钩子，优先增加独立服务函数并由 runner 调用，避免出现 report API 请求时才计算门禁，或每次请求结果不同。数据库变更向后兼容。

## API/UI 建议

- 管理 API：读取/更新 gate config（写入需 admin，读取沿用现有角色）。
- 任务 API：返回 gate object，例如 `{status, thresholds, metrics, denominators, minimum_scored_samples, reasons, evaluated_at}`。
- 归档 API：过滤参数显式校验、支持 bounded pagination；结果只返回列表所需摘要和 drill-down task ID。
- UI 显示每项数值/阈值/有效分母/状态原因；门禁 disabled、inconclusive 与 pass 使用不同标签和说明。

以上路径只是建议，实施前确认是否已有其他成员的 `app/r3.py` 路由，以免冲突。

## 验收测试

- 全项达标+样本充足=pass；任一项低于阈值=fail；未启用=disabled。
- 任一 null/unknown、分母不足、运行故障或重试子集不能 pass；未知值保留 null。
- 使用任务创建时的 gate config snapshot；事后修改全局配置不改变历史结果。
- 归档筛选边界日期、无结果、错误状态值、分页边界正确；只读角色不能改配置。
- 导出的 JSON/DOCX 与任务 API 状态一致；测试旧任务兼容。
- 操作审计不包含密钥或完整原文。

## 不在此任务范围

不负责实验运行、定时计划创建/执行、分享 token/公开页、图表图片渲染。只向这些模块提供门禁计算接口/稳定响应字段。

## 完成时交接

交接字段定义、门禁真值表、迁移/兼容说明、API 请求示例、对应测试命令与结果、报告展示样例和未确认事项。
