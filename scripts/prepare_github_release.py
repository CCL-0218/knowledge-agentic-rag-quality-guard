"""Prepare a standalone Release 1 upload directory without local runtime data."""
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT.parent / "quality-guard-release1-github"
if DEST == ROOT:
    raise SystemExit("请在原始开发目录运行整理脚本，不要覆盖当前发布目录")
if DEST.exists() and "--resume" not in sys.argv:
    raise SystemExit(f"目标目录已存在，未覆盖：{DEST}")

top_files = (
    ".dockerignore", ".env.example", ".gitignore", "README.md", "Dockerfile",
    "compose.yaml", "requirements.txt", "pytest.ini", "run.py", "start.ps1", "start-background.ps1", "upload-release1.cmd",
)
trees = ("app", "docs", "fixtures", "scripts", "tests", "frontend/src", "frontend/dist")
frontend_files = ("index.html", "package.json", "package-lock.json", "vite.config.js", "browser-smoke.mjs")
forbidden_parts = {"node_modules", "__pycache__", ".pytest_cache", ".venv", "data", "artifacts", ".git"}
copied = []


def copy_file(source):
    rel = source.relative_to(ROOT)
    if (set(rel.parts) & forbidden_parts or any(p.startswith("pytest-cache-files-") for p in rel.parts)
            or source.name == ".env" or source.suffix in {".pyc", ".log", ".db", ".sqlite", ".sqlite3"}):
        return
    target = DEST / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    copied.append(rel.as_posix())


for name in top_files:
    copy_file(ROOT / name)
for name in frontend_files:
    copy_file(ROOT / "frontend" / name)
for tree in trees:
    for source in sorted((ROOT / tree).rglob("*")):
        if source.is_file() and not (set(source.relative_to(ROOT).parts) & forbidden_parts):
            copy_file(source)

(DEST / ".gitignore").write_text('''# Local environments and dependency installs
.venv/
venv/
node_modules/

# Local secrets; the placeholder example is safe to commit
.env
.env.*
!.env.example
*.pem
*.key
initial-login.txt

# Runtime databases, tokens, generated reports, logs and caches
/data/
/artifacts/
__pycache__/
*.py[cod]
.pytest_cache/
pytest-cache-files-*/
*.db
*.db-journal
*.db-wal
*.db-shm
*.sqlite
*.sqlite3
*.log
*.pid

# Editor and operating-system files
.idea/
.vscode/
.DS_Store
Thumbs.db

# frontend/dist is intentionally included for the Release 1 runnable delivery.
''', encoding="utf8")
(DEST / ".gitattributes").write_text("* text=auto\n*.py text eol=lf\n*.js text eol=lf\n*.mjs text eol=lf\n*.css text eol=lf\n*.md text eol=lf\n*.json text eol=lf\n*.yml text eol=lf\n*.yaml text eol=lf\n*.ps1 text eol=crlf\n", encoding="utf8")

readme = (DEST / "README.md").read_text(encoding="utf8")
intro = '''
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

'''
first_line, rest = readme.split("\n", 1)
(DEST / "README.md").write_text(first_line + "\n" + intro + rest, encoding="utf8")

(DEST / "docs" / "GitHub上传说明.md").write_text('''# GitHub 上传说明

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
''', encoding="utf8")

# Check that copied implementation and fixtures match the working Release 1.
changed = []
for rel in copied:
    if rel in {"README.md", ".gitignore"}:
        continue
    if hashlib.sha256((ROOT / rel).read_bytes()).digest() != hashlib.sha256((DEST / rel).read_bytes()).digest():
        changed.append(rel)
if changed:
    raise SystemExit("复制内容不一致：" + repr(changed))

files = sorted(p for p in DEST.rglob("*") if p.is_file())
for p in files:
    rel = p.relative_to(DEST)
    if set(rel.parts) & forbidden_parts or p.name == ".env" or p.suffix in {".db", ".log", ".pyc"}:
        raise SystemExit("发现不应上传的运行文件：" + str(rel))
    if p.suffix in {".py", ".json", ".jsonl", ".md", ".js", ".mjs", ".yaml", ".txt"}:
        text = p.read_text(encoding="utf-8-sig")
        if re.search(r"\bsk-[A-Za-z0-9_-]{24,}|\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", text):
            raise SystemExit("发现疑似真实凭据，需人工复核：" + str(rel))

archive = DEST.with_suffix(".zip")
with ZipFile(archive, "w", ZIP_DEFLATED) as z:
    for p in files:
        z.write(p, Path(DEST.name) / p.relative_to(DEST))
with ZipFile(archive) as z:
    assert z.testzip() is None
print(json.dumps({"folder": str(DEST), "archive": str(archive), "files": len(files),
                  "source_matches": True, "excluded_runtime_data": True,
                  "built_ui_included": (DEST / "frontend/dist/index.html").exists(),
                  "bytes": sum(p.stat().st_size for p in files)}, ensure_ascii=False, indent=2))
