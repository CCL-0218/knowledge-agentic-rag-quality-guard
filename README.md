# 质量卫士 · 第三次迭代（Release 3）

第三组的独立质量评测子系统，在 R1/R2 基础上合并任务一至五的 R3 源码。

## 本次包含

- 冻结评测 API 与第二组 v0.3 契约适配、授权 KB/独立索引映射校验。
- top_k、重排开关控制变量实验、指标对比与人工结论推荐。
- 四项质量门禁、冻结判定及报告归档检索。
- 每日/每周 UTC 定时回归、启停/立即执行、站内通知和已读管理。
- 看板 PNG/PDF 导出、限时只读分享、过期和撤销。
- 保留原有账号权限、数据集/冻结版本、批量评测、裁判、坏例和 JSON/Word 报告。

## 本机启动

需要 Python 3.12；已包含 frontend/dist，首次启动无需 Node.js。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe run.py
```

首次运行自行设置管理员密码；访问 http://127.0.0.1:8020/ 。不提供预置账号密码。
必须单进程、单 worker；回归计划只在服务运行期间轮询，不补跑停机跨过的全部历史周期。
升级旧环境前备份自己的 data/；本目录不包含数据库、登录凭证或加密密钥。

## 不连接第二组也可演示

在服务接入选择 fixture，加载内置教学题集、冻结版本并确认教学数据来源，再创建评测。
fixture 只回放已录制的问题/参数；不支持的请求会记录失败，不伪造响应。
真实模型评分需自己配置裁判；未启用时两项生成分数保持未知，门禁可能无法判定。
chunk_size 不是问答接口参数，需真实独立索引和逐题 UUID 金标映射，材料未齐时禁止实验。

推荐流程：教学题集 → 冻结 → 评测 → 实验/门禁 → 归档/回归通知 → 看板导出或只读分享。

## 源码与测试

```powershell
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
```

改前端时进入 frontend 执行 npm ci、npm run build。上传目录包含当前构建产物，修改源码后需重建。
OpenAPI：运行后 /docs，或 docs/openapi.json。现有少量 R2 品牌/健康检查版本标签保留为 2，功能范围以本说明和 API 为准。

## 资料与验证边界

- 包含内置教学样例，不含 corpora/ 下业务原件、原文引文和真实评测金标；相关 4 项可选测试缺材料时明确跳过。
- 页面中业务资料题集入口需要本机另备授权资料；此发布目录不携带这些资料。
- 不包含 .venv、node_modules、data、artifacts、.env、任何本机密钥/账号或上传脚本。
- 真实第一、二组服务与授权数据仍待联调；fixture/mock 测试不证明真实模型质量。
- 旧的各任务交接文档保留原作者验收记录；当前合并版实测以 docs/Release3上传版说明.md 为准。
- MySQL 容器和合并版浏览器端到端验收尚未完成，不声称通过。

## 手动上传 GitHub

在仓库根目录选择 Add file → Upload files，上传本文件夹里的内容，保持 app、frontend、tests、docs 等目录结构。
不要把整个文件夹外壳再套一层，也不要只上传 ZIP。GitHub 页面一次通常最多接收 100 个文件，可分批按目录上传。
根目录 README.md、requirements.txt、run.py、Dockerfile、compose.yaml 等文件也要上传，不能只传 app。
提交说明可填写：Release 3：实验、门禁、定时回归与分享导出。
