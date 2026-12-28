# 质量卫士 · 第一次迭代

> 本文件夹是独立的 GitHub 仓库根目录。上传时上传其中的文件与子文件夹即可，不需要原工作区中的其他小组目录。
> 保留了源码、教学样例、接口文档、测试和小型已构建前端；未包含真实账号密码、数据库、密钥或依赖目录。

### 下载后的快速运行（Python 3.12）

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe run.py
```

首次运行自行设置 admin 密码，然后访问 http://127.0.0.1:8020/ 。因为已包含 frontend/dist，上述路径不需要 Node.js；只有修改或重新构建前端时才需要 npm ci 和 npm run build。

上传步骤见 [GitHub上传说明](docs/GitHub上传说明.md)。网页上传失败时，可双击 upload-release1.cmd，通过 Git 上传至预设的 CCL-0218/knowledge-agentic-rag-quality-guard 仓库；只有运行该脚本才会发起上传。


根据《T3故事地图-质量卫士》和《T3任务发布概述》，实现 Release 1 的 US01/02/04/05/07/11/12/13/16，形成「数据集 → 问答采集 → 检索指标 → 报告」闭环。

## 本地启动

已构建的页面在 `frontend/dist`，由 FastAPI 同源提供，不需要单独启动前端。

在本目录执行 `./start.ps1`。脚本优先使用本项目虚拟环境，也支持当前工作区父目录已安装好的 `.venv`。首次启动会提示设置 admin 密码，不内置通用管理员密码。打开 http://127.0.0.1:8020，接口文档 http://127.0.0.1:8020/docs。

如果希望关闭终端后网页仍可访问，可执行 `./start-background.ps1`。该方式在后台启动服务；数据库没有账号时自动生成随机 admin 密码，写入本机 `data/initial-login.txt`。已有账号时不会重置密码。电脑重启后需再次执行启动脚本。后台日志位于 `data/service.stderr.log` 和 `data/service.stdout.log`。

新环境安装：

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
.venv/Scripts/python.exe run.py
```

开发界面可在 frontend 运行 `npm run dev`（5176 端口），将 `/api` 代理到 8020。后端静态页面是在进程启动时检测的，首次构建页面后需重启后端。

## MySQL 部署

交付数据库方案是 MySQL 8.4 + SQLAlchemy。为无需外部服务即可演示，本地未设置 DATABASE_URL 时使用 SQLite；网页健康接口可查看实际数据库类型。SQLite 不等同于已完成 MySQL 实机验证。

复制 `.env.example` 为 `.env`，替换所有示例密码与 JWT 密钥，启动 Docker Desktop 后执行：

```powershell
docker compose up -d --build
```

业务数据保存在 quality-mysql 数据卷，连接密钥的加密密钥保存在 quality-config 数据卷，两者需一起备份。不要删除数据卷后期望保留历史记录。直接连接已有 MySQL 时先创建 utf8mb4 数据库，再在启动终端设置 DATABASE_URL（mysql+pymysql://...）。数据库结构在首次启动创建，不扫描或修改其他系统数据库。

本版本采用单进程服务与进程内任务队列，启动参数必须 workers=1。服务重启会把未完成任务标为 interrupted；不会静默当作已完成，也不自动重放。多实例、可靠队列和失败样例重试属于后续迭代。

## 操作演示

1. 设置 admin 密码并登录。点击「加载教学样例」，将第二组 50 条金标按 hr / fixture 分为两个数据集。
2. 在「服务接入」发送默认测试问题，查看最近请求与完整响应。内置回放不需要另起 replay.py 服务。
3. 查看数据集，编辑标准答案或录入新样例。可手工添加文档/片段 ID，也可配置知识中枢地址，从知识库、文档、子块列表检索并选择证据。
4. 创建评测，记录问答大脑版本、实际索引版本、top-k 和重排开关。离线模式须确认教学数据说明。
5. 查看任务进度、两项检索均值、场景分组以及逐题回答、命中与遗漏证据。
6. 完成后导出 JSON 或 Word 报告。修改或删除原数据集，不会改变已提交任务的输入快照和历史报告。
7. 管理员可创建评测工程师和业务方账号。工程师可查看数据集、测试连接和执行评测；业务方只读任务及报告；二者不能修改数据集或服务配置。

## 对接第二组

实际调用契约为第二组交付包 v0.3，而不是故事地图中的简化字段草案。

- POST `{base_url}/api/evaluation/query`，JSON 仅发送 kb_id、question、top_k（1—20）、rerank_enabled、previous_question；使用独立评测 Bearer 令牌。
- 不发送标准答案、参考片段或 chunk_size。chunk_size 仅作为已有索引配置记录，修改它不会创建新切分索引；实际调整需第一组配合。
- cited_chunk_ids 从 citations 提取用于展示；检索评分严格使用首轮 attempts[0].retrieved，按 rank 排序，以 (doc_id, chunk_id) 去重后取前 K 条。Recall 分母为金标数，Precision 分母固定为 K，不足 K 条也不改分母。
- 拒答题检索指标为 null，故障为 null；故障单独统计，不污染均值。有金标但被系统拒答的题仍可评价实际首轮检索。预期拒答样例与正常样例分开记录。
- 多轮补查不并入首轮检索成绩。原始 attempts、最终 contexts、citations、耗时与状态完整保存，以供第二迭代裁判使用。
- 教学库 ID（hr-19 等）不能与第一组 UUID 混用；实际服务的 kb_id 为授权别名，知识中枢片段选择使用其真实知识库 UUID。双方需先确认映射关系。
- 离线回放只支持已经录制的问题、知识库和参数组合；未录制请求记录为单题失败。现有 K×重排样例只覆盖 E01，不能据此推断全量数据集调参结论。
- HTTP 模式兼容外部 replay.py；实际接口开关、地址、令牌、授权库和新增参数是否已合入，需第二组现场确认。

## 指标与报告边界

Release 1 不调用 LLM 裁判，不生成 Faithfulness / Relevancy 伪分数，不判断上线通过与否。报告相应字段为 null，Word 显示未启用。temperature=0 本身也不能保证云端 LLM 严格确定性，后续需记录裁判版本与原始输出。

每个任务提交时保存完整数据集内容、SHA-256 输入快照标识、版本说明、参数、调用配置。该快照用于 R1 可追溯，不能替代 Release 2 的用户可操作冻结/复制版本功能。记录模型与索引版本由使用者如实填写，系统不能自动验证上游版本没有变化。

完成任务重复导出 JSON / DOCX 内容稳定；报告不含上游令牌。凭据加密存储；本地 JWT 与加密密钥首次启动随机生成，存放在 data 目录。管理员登录密码使用加盐 PBKDF2；JWT 有效期 8 小时。

本地界面默认仅监听 127.0.0.1，不支持公开用户注册。部署到公网还需 HTTPS、反向代理限流与运维配置。

## 验证

```powershell
.venv/Scripts/python.exe -m pytest -q
cd frontend
npm run build
```

测试覆盖权限、输入校验、配置密钥脱敏、首轮指标与复合证据 ID、50 条离线结果、单条故障隔离、任务输入快照、删除后报告保留及重复导出一致性。测试数据库与正式数据隔离。

## 后续迭代

- Release 2：通用 CSV/JSON 导入导出、多跳与多轮标注完善、失败重试、数据集冻结版本、LLM 裁判、坏例归因、ECharts 看板。
- Release 3：控制变量实验、参数推荐、质量门禁、定时评测和报告分享。

详见 `docs/Release1验收清单.md` 与自动生成 OpenAPI `/openapi.json`。
