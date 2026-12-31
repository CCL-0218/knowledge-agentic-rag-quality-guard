"""Build a source-and-built-UI package without runtime data or credentials."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
output = root.parent / "quality-guard-release2.zip"
excluded = {"node_modules", ".venv", "data", "artifacts", "__pycache__", ".pytest_cache", ".git"}
with ZipFile(output, "w", ZIP_DEFLATED) as archive:
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if not p.is_file() or set(rel.parts) & excluded or any(part.startswith('pytest-cache-files-') for part in rel.parts) or p.name in {".env", "upload-release1.cmd", "upload-to-github.ps1", "prepare_github_release.py", "upgrade_ui_r2.py"} or p.suffix in {".log", ".pyc", ".db"}:
            continue
        archive.write(p, Path(root.name) / rel)
print(output)
