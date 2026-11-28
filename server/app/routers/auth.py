from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..core import audit
from ..db import get_db
from ..models import User
from ..security import COOKIE, current_user, hash_password, make_session, verify_password

router = APIRouter(prefix="/auth", tags=["đăng nhập"])


class LoginIn(BaseModel):
    username: str
    password: str


def user_out(u: User):
    return {"id": u.id, "username": u.username, "role": u.role, "employee_id": u.employee_id,
            "employee_name": u.employee.full_name if u.employee else None}


@router.post("/login")
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    u = db.scalar(select(User).where(User.username == body.username.strip()))
    if not u or not u.active or not verify_password(body.password, u.password_hash):
        raise HTTPException(401, "Sai tên đăng nhập hoặc mật khẩu")
    response.set_cookie(COOKIE, make_session(u), httponly=True, samesite="lax", secure=config.COOKIE_SECURE,
                        max_age=config.SESSION_HOURS * 3600)
    audit(db, u.username, "login")
    db.commit()
    return user_out(u)


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


class ChangePwIn(BaseModel):
    old_password: str
    new_password: str


@router.post("/change-password")
def change_password(body: ChangePwIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.old_password, user.password_hash):
        raise HTTPException(400, "Mật khẩu cũ không đúng")
    if len(body.new_password) < 6:
        raise HTTPException(400, "Mật khẩu mới cần ít nhất 6 ký tự")
    user.password_hash = hash_password(body.new_password)
    audit(db, user.username, "change_password")
    db.commit()
    return {"ok": True}
