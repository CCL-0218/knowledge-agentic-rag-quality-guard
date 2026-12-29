# 质量卫士 · 第二次迭代（Release 2）

> 迭代二 GitHub 上传版。此目录可作为仓库根目录，包含源码、测试、文档、64题资料草稿和已构建前端，不包含本机账号密码、密钥、数据库或依赖目录。
>
> **更新已有迭代一仓库**：在本地交付文件夹中双击 upload-release2.cmd。上传工具仅保留在本地，不包含在Git提交清单中。详情见 [GitHub上传说明](docs/GitHub上传说明.md)。


企业 Agentic RAG 平台的第三子系统，核心调用关系为质量卫士 → 问答大脑 → 知识中枢。本版本保留第一次迭代闭环，新增批量导入导出、多场景标注、数据集冻结版本、失败重试、独立 LLM 裁判、坏例归因和 ECharts 看板。

## 启动

需要 Python 3.12。发布包内包含已构建前端，新环境在项目根目录执行：

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe run.py
```

首次运行设置 admin 密码，打开 http://127.0.0.1:8020/ 。当前工作区已安装依赖，可执行 ./start.ps1 或 ./start-background.ps1。后台方式首次随机生成密码，保存在本机 data/initial-login.txt；已有账号不会重置。

本地默认 SQLite；启动仅新增 R2 表，不删除旧账号、样例和任务。升级前建议备份 data。MySQL 部署复制 .env.example 为 .env、替换示例密码与 JWT 密钥后，在 Docker Desktop 已运行时执行 docker compose up -d --build。本次未实机验证 MySQL 容器。必须单进程 workers=1，重启后未完成任务记为 interrupted，不自动续跑。

## 使用流程

用户提供的 files.rar 已整理成64条业务资料标准题草稿，可点击“载入业务资料标准题集（64题）”。11份业务原件、兼容第一组的入库包、原文证据和对齐表位于 corpora/guanglian-v1。每条可回答题保留可复核引文，真实检索片段 UUID 尚待第一组入库后对齐；未对齐不会产生虚假的检索评分。详情见 corpora/guanglian-v1/README.md。

1. 新建数据集，下载 CSV/JSON 模板，批量导入样例。非法行不入库，返回错误行号；重复编号或问题与前一问组合不覆盖。也支持 JSONL。
2. 标注正向、多跳、边界拒答和指代消解；多跳可关联跨文档证据；保存完整 history、前一问和标注依据。
3. 冻结数据集版本。冻结内容只读，可以复制成新草稿；任务绑定具体版本，不选择时自动冻结当前草稿。
4. 在服务接入中按需配置独立 LLM 裁判，填写真实模型名、OpenAI 兼容基础地址和可选密钥，选择固定模板并启用。创建任务时勾选裁判即可。
5. 查看四项指标、有效样本数、拒答统计和单题证据；按场景/指标阈值筛选坏例，保存人工归因。
6. 问答执行或裁判失败可单独重试，生成关联子任务，原失败记录不变。裁判重试复用原回答和上下文，不重新调用问答。
7. 看板展示四项雷达、同口径历史趋势、场景或参数快照对比，点击下钻任务；导出 JSON/Word 报告。

## 不接第二组也能开发验证

内置回放支持原 50 条教学题，另有 R2 六题四场景原创教学集，含故意的漏答、误答和超时。所有教学结果只验证功能，不代表线上质量；未录制请求记录失败，不伪造答案。R2 不同 K/重排组合也只是接口样例，不能当作调参收益。

问答契约仍是第二组 v0.3，POST /api/evaluation/query 只发送 kb_id、question、top_k、rerank_enabled、previous_question。该接口只支持前一问；完整 history 可以标注和导出，但超过一条消息或含助手消息时，执行明确记录 upstream_history_unsupported，不静默丢失上下文。真正多轮执行需第二组扩展契约。

## 裁判与指标口径

- 调用 {base_url}/chat/completions，固定模型、模板全文、模板 SHA-256、temperature=0 和版本说明；固定参数不保证云端严格确定性。
- Faithfulness 依据最后一轮实际 contexts 检查证据支持；Relevancy 结合问题和历史判断切题。参考答案辅助理解问题，不替代实际生成上下文。
- 严格校验两项 0—1 分及中文理由，保存原始输出。格式错误、超时、截断、无上下文等记 unknown；拒答和故障单列；缺分不写为零、不进入正常均值。
- 裁判默认未启用。没有真实模型配置时生成指标保持未评分，雷达图不把缺失值画成 0。四项等权均值仅供分析，不作上线门禁判断。
- 检索用首轮 retrieved，按 rank 排序，以 (doc_id, chunk_id) 去重取前 K 条。Precision 分母固定 K，contexts 和 citations 单独保留。
- 拒答率依据 expected_refusal 与 response.status，是契约级统计，仍需人工复核文本。低 Precision 不能直接证明错排，自动标签仅为排查线索。
- 重试子集不进入全量趋势；不同指标显示各自有效分母。参数分组只是展示历史快照，不等于控制变量实验。
- 密钥加密保存，响应和报告脱敏。data、artifacts、.env 不应提交 GitHub。

## 验证与限制

后端运行 python -m pytest -q；前端在 frontend 中 npm ci、npm run build。浏览器验收 scripts/verify_r2_server.py + frontend/browser-r2-smoke.mjs 使用独立测试库、本机 Chrome 与协议桩。桩分数明确标注为固定测试值，不是 LLM 评分，也不写入正式库。

尚未提供真实裁判凭证和第二组正式服务，因此仅验证程序功能与协议，不声称完成真实模型效果验收。DOCX 已验证结构、下载与重复导出一致性；环境缺少 LibreOffice，分页和字体仍需人工复核。

R3 保留范围：控制变量调参、推荐参数、质量门禁、定时回归、通知和只读分享。

接口与故事验收见 docs/Release2_API.md、docs/Release2验收清单.md；运行后 /docs 可查看完整 OpenAPI。R1 GitHub 上传目录保留不变，本次未自动推送代码。
