"""Dedicated browser smoke-test server; never opens the user's business database."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
artifacts = ROOT / "artifacts"
artifacts.mkdir(exist_ok=True)
os.environ["DATABASE_URL"] = "sqlite:///" + (artifacts / "browser-smoke.db").as_posix()
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "Browser-test-only-3948"
os.environ["JWT_SECRET"] = "browser-test-only-" + "x" * 48

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8021)
