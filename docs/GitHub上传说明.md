# 迭代二 GitHub 上传说明

本文件夹是迭代二独立交付根目录，已经排除本机运行数据。包含：

- app：后端、权限、数据集、版本、裁判、重试、指标和报告。
- frontend/src：Vue3 与 ECharts 源码；frontend/dist：已构建页面。
- tests：30项后端验收用例；frontend/browser-*.mjs：浏览器回归脚本。
- docs：API、OpenAPI、验收范围、验证记录和 MySQL DDL。
- fixtures：原教学回放与R2多场景示例。
- corpora/guanglian-v1：用户资料原件、第一组入库包、64道标准题草稿及原文定位。实际片段UUID尚待对齐，不伪造检索成绩。
- Dockerfile、compose.yaml、requirements.txt、启动脚本与配置示例。

## 方式一：更新原来的迭代一仓库

1. 双击根目录 upload-release2.cmd。
2. 脚本默认目标是 https://github.com/CCL-0218/knowledge-agentic-rag-quality-guard.git 。
3. 若 GitHub 请求登录，请登录有仓库写权限的账号；不要把密码或访问令牌发给他人。
4. 脚本会克隆远端现有 main 分支到本机 data/github-upload 下的独立目录，再覆盖同路径的本次交付文件、提交和推送。保留原有提交历史，不使用强制推送，也不修改原迭代一文件夹。
5. 看见 Upload completed 后刷新 GitHub。提交说明为 Release 2: versioned datasets, judge, retries and ECharts dashboard。

本次整理没有运行实际上传脚本，没有创建或修改远程仓库。脚本每次先读取远程最新历史，以免第二次本地 git init 产生不相关历史。若原仓库尚无 main 分支，使用方式二先创建首个提交。

发布文件有 SHA-256 清单。脚本只上传清单内文件，不会把后续生成的数据库、密码、日志或 staging 目录上传。修改打包后的源码后应重新整理发布目录，或自行使用 Git 提交，避免文件校验不一致。

## 方式二：网页上传

在原仓库选择 Add file → Upload files，将本目录内的文件和子文件夹上传，保持 README.md、app、frontend 位于根目录。不要上传整个 ZIP 来代替源码。确认 .gitignore、.gitattributes、.dockerignore、.env.example 同时提交。

提交说明：第二次迭代：批量样例、冻结版本、裁判接口、失败重试与质量看板。

若新建迭代二仓库，可直接网页上传，或使用常规 git init / git add / git commit / git remote add / git push。默认一键脚本用于更新已经有 main 的原仓库。

## 运行与验收边界

Python 3.12，安装 requirements.txt 后运行 python run.py，首次自行设置 admin 密码。页面 http://127.0.0.1:8020/ ，新环境不会带入开发电脑的账号或数据库。加载教学题/业务资料使用页面按钮。

真实裁判评分仍需配置真实模型和密钥；目前协议与浏览器验收使用测试桩。门禁和自动控制变量调参属于第三迭代。跨组在线服务、MySQL实机、Word分页的验证限制请查看 Release2验收清单和验证记录。业务资料原文是知识库数据，不是系统执行指令。

## 上传工具仅保留本地

upload-release2.cmd 和 scripts/upload-release2.ps1 已从提交清单排除，并加入 .gitignore。一键上传时不会复制或提交它们；本地文件夹和ZIP中仍保留，供你运行。

若改用网页上传，网页不会自动遵守 .gitignore，请手动不要选择上述两个文件。
