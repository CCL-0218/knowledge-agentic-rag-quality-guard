"""Standalone delivery launcher; personal admin password, no upstream required."""
import getpass,os
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
if __name__=='__main__':
    from sqlalchemy import select
    from app.db import Base,Session,User,engine
    from app.security import password_hash
    Base.metadata.create_all(engine)
    with Session.begin() as db:
        if db.scalar(select(User.id).limit(1)) is None:
            password=getpass.getpass('首次启动，请设置 admin 密码（至少10位）: ')
            confirm=getpass.getpass('再次输入密码: ')
            if len(password)<10 or password!=confirm:raise SystemExit('密码不一致或长度不足，未创建账号。')
            db.add(User(username='admin',password=password_hash(password),role='admin'))
    from scripts.install_delivery_demo import install
    print(install())
    import uvicorn
    uvicorn.run('app.main:app',host='127.0.0.1',port=int(os.getenv('PORT','8020')),workers=1)
