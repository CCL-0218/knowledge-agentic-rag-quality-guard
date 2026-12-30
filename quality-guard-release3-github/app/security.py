import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from .db import Audit, DATA, Session, User


def local_secret(name, value):
    target = DATA / name
    try:
        with target.open("x", encoding="utf8") as f:
            f.write(value)
    except FileExistsError:
        pass
    return target.read_text(encoding="utf8").strip()


JWT_SECRET = os.getenv("JWT_SECRET") or local_secret(".jwt-key", secrets.token_urlsafe(48))
CIPHER = Fernet(os.getenv("CONFIG_ENCRYPTION_KEY") or local_secret(".config-key", Fernet.generate_key().decode()))
bearer = HTTPBearer(auto_error=False)


def password_hash(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)
    return f"pbkdf2_sha256$600000${salt.hex()}${digest.hex()}"


def check_password(password, stored):
    try:
        _, rounds, salt, expected = stored.split("$")
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


def audit(actor, action, detail=""):
    with Session.begin() as db:
        db.add(Audit(actor=actor, action=action, detail=detail[:2000]))


def token_for(user):
    return jwt.encode({"sub": str(user.id), "exp": datetime.now(timezone.utc) + timedelta(hours=8), "iss": "quality-guard"}, JWT_SECRET, algorithm="HS256")


def current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    try:
        if credentials is None:
            raise ValueError()
        claims = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"], issuer="quality-guard", options={"require": ["sub", "exp", "iss"]})
        with Session() as db:
            user = db.get(User, int(claims["sub"]))
        if user is None:
            raise ValueError()
        return user
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError):
        audit("anonymous", "access.401", request.url.path)
        raise HTTPException(401, "请先登录", headers={"WWW-Authenticate": "Bearer"})


def roles(*allowed):
    def dependency(request: Request, user=Depends(current_user)):
        if user.role not in allowed:
            audit(user.username, "access.403", request.url.path)
            raise HTTPException(403, "当前角色无此权限")
        return user
    return dependency
