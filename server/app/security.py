"""Xác thực: web dùng phiên đăng nhập (JWT trong cookie HttpOnly), Pi dùng header X-Device-Token."""
import hashlib
import hmac
import secrets
from datetime import timedelta

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from . import config
from .core import now_utc
from .db import get_db
from .models import Device, User

COOKIE = "att_session"


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), h.encode())
    except ValueError:
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_device_token() -> str:
    return secrets.token_urlsafe(24)


def make_session(user: User) -> str:
    exp = now_utc() + timedelta(hours=config.SESSION_HOURS)
    return jwt.encode({"sub": str(user.id), "role": user.role, "exp": exp}, config.SECRET_KEY, algorithm="HS256")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    tok = request.cookies.get(COOKIE)
    if not tok:
        raise HTTPException(401, "Chưa đăng nhập")
    try:
        data = jwt.decode(tok, config.SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Phiên đăng nhập hết hạn") from None
    user = db.get(User, int(data["sub"]))
    if not user or not user.active:
        raise HTTPException(401, "Tài khoản không còn hiệu lực")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Chỉ quản trị viên được thực hiện")
    return user


def current_device(x_device_token: str = Header(default=""), db: Session = Depends(get_db)) -> Device:
    if not x_device_token:
        raise HTTPException(401, "Thiếu token thiết bị")
    h = hash_token(x_device_token)
    for dev in db.query(Device).all():
        if hmac.compare_digest(dev.token_hash, h):
            return dev
    raise HTTPException(401, "Token thiết bị sai")
