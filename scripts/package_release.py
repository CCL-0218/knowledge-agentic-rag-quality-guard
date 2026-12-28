"""Build a source-and-built-UI package without runtime data or credentials."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
output = root.parent / "quality-guard-release1.zip"
excluded = {"node_modules", ".venv", "data", "artifacts", "__pycache__", ".pytest_cache", ".git"}
with ZipFile(output, "w", ZIP_DEFLATED) as archive:
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if not p.is_file() or set(rel.parts) & excluded or p.name == ".env" or p.suffix == ".log":
            continue
        archive.write(p, Path(root.name) / rel)
print(output)
