"""Server chấm công (Đồ án 2 – M3): API cho Pi, API cho web, phục vụ luôn web React đã build."""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from . import config, embedding
from .core import now_iso
from .db import Base, SessionLocal, engine
from .models import Device, User
from .routers import admin_api, auth, device_api
from .security import hash_password, hash_token

log = logging.getLogger("server")


def startup():
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if not db.scalar(select(User).limit(1)):
            db.add(User(username=config.ADMIN_USERNAME, password_hash=hash_password(config.ADMIN_PASSWORD),
                        role="admin", created_at=now_iso()))
            log.warning("Đã tạo tài khoản quản trị '%s' – hãy đổi mật khẩu sau khi đăng nhập", config.ADMIN_USERNAME)
        if config.BOOTSTRAP_DEVICE_ID and config.BOOTSTRAP_DEVICE_TOKEN:
            d = db.get(Device, config.BOOTSTRAP_DEVICE_ID)
            if d is None:
                db.add(Device(id=config.BOOTSTRAP_DEVICE_ID, name=config.BOOTSTRAP_DEVICE_NAME,
                              token_hash=hash_token(config.BOOTSTRAP_DEVICE_TOKEN), created_at=now_iso()))
            else:
                d.token_hash = hash_token(config.BOOTSTRAP_DEVICE_TOKEN)
        db.commit()
    st = embedding.status()
    log.warning("Embedder: %s", st)


@asynccontextmanager
async def lifespan(_app):
    startup()
    yield


app = FastAPI(title="Hệ thống chấm công khuôn mặt – Server", version="m3", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(device_api.router)
app.include_router(admin_api.router)


@app.get("/api/ping")
def ping():
    return {"ok": True, "server_time": now_iso()}


# ---------------------------------------------------------------- web React (SPA)
if os.path.isdir(config.WEB_DIST):
    assets = os.path.join(config.WEB_DIST, "assets")
    if os.path.isdir(assets):
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str, request: Request):
        if path.startswith(("api/", "auth/")):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        f = os.path.join(config.WEB_DIST, path)
        if path and os.path.isfile(f):
            return FileResponse(f)
        return FileResponse(os.path.join(config.WEB_DIST, "index.html"))
