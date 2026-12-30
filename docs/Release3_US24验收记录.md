# R3 页面整合、分享导出与验收记录

验收环境使用隔离 SQLite、临时随机测试凭证、离线教学 fixture 和指定端口。没有连接或声称连接第一组/第二组正式服务；没有使用正式知识库、正式索引版本、真实业务原文、数据库文件或真实密钥。

## 2026-12-30 实测结果

- 后端全量：`33 passed, 1 warning in 10.07s`。唯一 warning 来自 Starlette TestClient 对 `anyio.abc.BlockingPortal` 的弃用提示，不影响测试结果。
- 专项：`tests/test_release3.py` 为 `3 passed`。
- 前端：`npm run build` 成功，Vite 6.3.5 转换 567 个模块；CSS 16.61 kB（gzip 4.74 kB）、应用 JS 260.59 kB（gzip 93.62 kB）、图表 JS 513.65 kB（gzip 172.05 kB）。仅有 ECharts chunk 超过 500 kB 的构建提示。
- 浏览器：`browser-r3-smoke.mjs` 通过，运行时错误 0；使用离线教学 fixture，任务编号来自隔离测试库。
- 下载文件：PNG 253,828 bytes，文件头为有效 PNG；PDF 216,057 bytes，文件头为 `%PDF-1.4`。
- PDF 结构：1 页、842×595 pt、有效 1 张内嵌图像；Poppler 渲染为 1404×992 PNG 且包含非空图表/文字区域。PDF/v1.4 未加密、无表单、无 JavaScript。
- 公开安全页：浏览器确认未出现登录入口、裁判理由、配置字段或一次性 token；撤销后统一进入不可用页。

## 自动测试

后端：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

专项覆盖页位于 `tests/test_release3.py`：

- 导出快照保留筛选、从训练重试子集中排除规则复用的 `/api/dashboard` 结果，并写入审计；
- `admin`、`engineer`、`business` 的导出、创建、撤销权限；
- 分享 token 明文只在创建响应出现，数据库仅保存 SHA-256；
- 有效、错误、过期和撤销链接的公开读取结果；
- 公开响应顶层、嵌套字段和禁止字段白名单；
- 看板范围筛选、任务范围计数和冻结版本标识。

前端构建：

```powershell
cd frontend
npm run build
```

浏览器验收：

```powershell
cd frontend
npm run build
cd ..
.\.venv\Scripts\python.exe scripts\verify_r3_server.py
```

在另一个终端、仍在 `frontend` 目录设置本机 Playwright 和浏览器路径后执行：

```powershell
$env:PLAYWRIGHT_MODULE='file:///.../playwright/index.mjs'
$env:PLAYWRIGHT_EXECUTABLE='C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
node browser-r3-smoke.mjs
```

脚本结果写入 `artifacts/release3-browser-validation.json`（运行产物，不提交），并生成：

- `artifacts/r3-01-dashboard.png`
- `artifacts/r3-dashboard.png`
- `artifacts/r3-dashboard.pdf`
- `artifacts/r3-02-public-share.png`
- `artifacts/r3-03-pending-integration.png`

浏览器检查项：

1. 管理员登录和 R3 导航；
2. 数据集/日期筛选后进入看板；
3. Faithfulness、Relevancy 缺失显示“未知 / 未评分”，不显示 0；
4. PNG 文件头、大小和完整下载；
5. PDF 文件头、大小、1 页 A4 横向和单张高分辨率图像；
6. 一次性 token 关闭弹窗后不再出现在页面；
7. 公开页无需登录，且不出现登录入口、逐题内容、配置字段或 token；
8. 撤销后公开页统一显示“无法查看此分享”；
9. 未收到接口契约的 R3 页面显示“待联调”，不显示示例配置。

PDF 另用 Poppler 渲染为 `artifacts/r3-dashboard-render.png` 检查：页面可非空渲染，尺寸 1404×992，无黑屏；PDF 结构为 1 页、842×595 pt，内嵌 1600×1460 图像。内容由浏览器验收中的页面文本与字段断言共同验证，人工演示前仍建议在答辩设备上放大检查一次图表文字。

## 跨模块验收结果

| 场景 | 结果 | 证据 |
|---|---|---|
| 看板按筛选导出 PNG/PDF | 功能通过（离线 fixture） | 浏览器脚本与下载文件 |
| 指标缺失不填 0 | 功能通过 | 页面断言、API 测试、导出代码 |
| 分享创建一次性 token | 功能通过 | 专项 API 测试、浏览器脚本 |
| token 数据库仅存哈希 | 功能通过 | 单元测试直接检查数据库 |
| 公开响应安全白名单 | 功能通过 | 递归字段集合断言 |
| 过期/撤销/错误统一不可用 | 功能通过 | API 与浏览器测试 |
| 角色权限与导出审计 | 功能通过 | API 测试 |
| R2 登录、任务、看板回归 | 由全量后端 pytest 和现有浏览器流程覆盖 | 全量测试结果 |
| R3 控制变量实验/门禁/归档/回归/通知真实联调 | 待联调 | 对应路由和字段尚未提供 |

## 待联调登记

| 模块 | 负责人 | 缺失内容 | 当前处理 |
|---|---|---|---|
| 控制变量实验 | 2 | 路由、请求/响应、比较与推荐字段 | 侧栏入口显示待联调，不填示例值 |
| 四项质量门禁 | 3 | 配置、判定字段和四个状态的冻结结构 | 看板和公开分享显示 `pending_integration`，不判 pass |
| 报告归档检索 | 3 | 归档筛选、详情和导出审计字段 | 侧栏入口显示待联调 |
| 定时回归 | 4 | 计划 CRUD、调度状态、时区和去重字段 | 侧栏入口显示待联调 |
| 通知 | 4 | 收件箱、已读、类型和关联任务字段 | 侧栏入口显示待联调 |
| 正式知识库/索引/金标 | 1、2 | 授权 `kb_id`、索引版本、真实 `(doc_id, chunk_id)` | 不写入源码；继续使用明确标注的离线 fixture |

## 提交前检查

- 不提交 `.env`、数据库、日志、缓存、依赖目录和运行 artifacts；
- 不提交真实 token、模型密钥、真实账号或业务原文；
- 不覆盖 R1/R2 发布目录；
- 前端 `frontend/dist` 由 `npm run build` 生成后提交；
- API 变更已同步 `docs/Release3_API.md` 与 `docs/openapi.json`。


## 当前合并工作区复验

以上 33 项和浏览器数据是任务五增量包作者在其隔离基线上的交接记录，不作为当前合并工作区的最新复验结果。当前合并后：US24 专项 API/migration 测试 4 项通过；R1/R2/R3 全量后端测试 93 项通过；Vite 前端构建成功。由于当前环境未安装 Playwright，浏览器 smoke 本轮未执行。公开摘要当前读取 US21 的真实冻结门禁状态（pass/fail/inconclusive/disabled），缺失或旧版任务不会伪造为通过。
