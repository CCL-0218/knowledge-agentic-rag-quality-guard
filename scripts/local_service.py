"""Start a local background service without an interactive terminal."""
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

if __name__ == "__main__":
    from sqlalchemy import select
    from app.db import Base, DATA, Session, User, engine
    from app.security import password_hash

    Base.metadata.create_all(engine)
    credentials = DATA / "initial-login.txt"
    with Session.begin() as db:
        if db.scalar(select(User.id).limit(1)) is None:
            password = secrets.token_urlsafe(18)
            db.add(User(username="admin", password=password_hash(password), role="admin"))
            credentials.write_text(
                "质量卫士本机登录信息\n"
                "网址：http://127.0.0.1:8020\n"
                "账号：admin\n"
                f"密码：{password}\n\n"
                "此文件只在首次创建账号时生成；再次启动不会更改已有账号密码。\n",
                encoding="utf-8-sig",
            )
    import uvicorn
    uvicorn.run("app.main:app", host=os.getenv("QG_HOST", "127.0.0.1"), port=8020, workers=1)
