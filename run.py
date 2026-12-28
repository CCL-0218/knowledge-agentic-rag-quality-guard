"""Single-process local launcher; first run prompts for an administrator password."""
import getpass
import os
from pathlib import Path

if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    from sqlalchemy import select
    from app.db import Base, Session, User, engine
    Base.metadata.create_all(engine)
    with Session() as db:
        empty = db.scalar(select(User.id).limit(1)) is None
    if empty and not os.getenv("BOOTSTRAP_ADMIN_PASSWORD"):
        password = getpass.getpass("首次启动，请设置 admin 密码（至少 10 位）: ")
        confirm = getpass.getpass("再次输入密码: ")
        if password != confirm or len(password) < 10:
            raise SystemExit("两次密码不一致或长度不足，未创建账号。")
        os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = password
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.getenv("PORT", "8020")), workers=1)
