# GitHub 上传说明

## 文件夹内容

本目录只包含质量卫士第一次迭代。未合并第一组项目，也未把第二组完整工程纳入仓库；fixtures 是此前用于开发验证的教学交接数据。

| 路径 | 内容 |
| --- | --- |
| app/ | 后端服务、鉴权、数据集、任务、指标和报告 |
| frontend/src/ | Vue3 页面源码与样式 |
| frontend/dist/ | 已构建页面，供安装后端依赖后直接运行 |
| frontend/package*.json | 前端依赖定义与锁文件 |
| fixtures/ | 教学金标和回放结果，仅用于开发验证 |
| tests/ | 第一次迭代的后端验收测试 |
| docs/ | API、OpenAPI、MySQL DDL、验收清单和验证记录 |
| scripts/ | 本机运行、验收和打包辅助脚本 |
| compose.yaml、Dockerfile | MySQL 与应用部署配置 |
| .env.example | 无真实密钥的配置示例 |

## 网页上传

1. 在 GitHub 新建一个空仓库。
2. 进入仓库的 Upload files 页面。
3. 上传本文件夹内的文件和子文件夹，使 README.md、app/、frontend/、requirements.txt 位于仓库根目录，避免重复套一层文件夹。
4. 检查 .gitignore、.dockerignore、.env.example、.gitattributes 也已上传。它们是以点开头的正常项目文件。
5. 提交说明可以填写：Release 1：完成评估数据集、检索评测与报告闭环。

## 使用一键脚本上传

网页拖拽上传失败时，可双击根目录 upload-release1.cmd。脚本通过本机 Git 提交并推送至预设的 CCL-0218/knowledge-agentic-rag-quality-guard 仓库。首次使用 Git 时可按提示确认提交姓名与邮箱，默认提供 GitHub 隐私邮箱；若弹出 GitHub 登录授权，请使用拥有该仓库权限的账号登录。脚本不包含访问令牌，不会强制覆盖远程分支。

脚本仅在用户主动执行时上传；本次整理未执行实际提交或推送。目标仓库不同时，先修改 scripts/upload-to-github.ps1 中的 RepositoryUrl。

## 使用 Git 命令上传

在本文件夹打开终端，执行以下命令，将示例地址替换为自己的空仓库地址：

```powershell
git init
git add .
git status
git commit -m "Release 1: evaluation workflow and reports"
git branch -M main
git remote add origin https://github.com/你的用户名/你的仓库名.git
git push -u origin main
```

上传准备过程没有执行这些命令，也没有创建远程仓库或推送任何内容。

## 运行及交付边界

环境安装和启动详见根目录 README。账号在接收者首次运行时创建，不复用本机账号。本机数据库、登录密码、模型令牌、日志、虚拟环境、node_modules 和浏览器测试产物均未复制。

当前包含 12 项后端验收测试；可在安装依赖后运行 python -m pytest -q。浏览器脚本需要额外可用的 Playwright 及本机 Chrome，默认 Python 测试不依赖它。MySQL、真实跨组服务和 Word 分页的验证限制详见验证记录。

frontend/dist 为本次可运行交付有意保留的构建结果；修改前端源码后，应重新构建并一并更新，避免源码与页面不一致。
