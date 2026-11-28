"""API cho Raspberry Pi (thiết kế M1, mục 3.6). Xác thực bằng header X-Device-Token."""
import base64
import json
import os
import uuid

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..core import audit, current_version, iso, now_iso, now_utc, parse_ts, repair_day, touch_employee, work_date
from ..db import get_db
from ..embedding import EmbedError, get_embedder
from ..models import Attendance, Device, Employee, EnrollRequest, FaceSample, SpoofEvent
from ..security import current_device

router = APIRouter(prefix="/api", tags=["thiết bị"])


# ------------------------------------------------------------------ sự kiện chấm công / giả mạo
class EventIn(BaseModel):
    event_uuid: str
    device_id: str | None = None
    type: str                      # attendance | spoof
    ts: str
    time_synced: bool | None = None
    payload: dict = Field(default_factory=dict)


class EventsIn(BaseModel):
    events: list[EventIn] = Field(max_length=50)


def _resolve_employee(db, p):
    code = p.get("employee_code")
    if code:
        e = db.scalar(select(Employee).where(Employee.code == code))
        if e:
            return e
    eid = p.get("employee_server_id") or (p.get("employee_id") if not code else None)
    return db.get(Employee, int(eid)) if eid else None


def _save_snapshot(ev_uuid, b64):
    try:
        raw = base64.b64decode(b64)
    except Exception:  # noqa: BLE001
        return None
    rel = os.path.join("snapshots", f"{ev_uuid}.jpg")
    with open(os.path.join(config.DATA_DIR, rel), "wb") as f:
        f.write(raw)
    return rel


@router.post("/events")
def post_events(body: EventsIn, dev: Device = Depends(current_device), db: Session = Depends(get_db)):
    results, touched = [], set()
    for ev in body.events:
        try:
            uuid.UUID(ev.event_uuid)
            ts = parse_ts(ev.ts)
        except ValueError:
            results.append({"event_uuid": ev.event_uuid, "status": "rejected", "reason": "uuid/ts sai định dạng"})
            continue
        p = ev.payload or {}
        if ev.type == "attendance":
            if db.get(Attendance, ev.event_uuid):
                results.append({"event_uuid": ev.event_uuid, "status": "duplicate"})
                continue
            emp = _resolve_employee(db, p)
            if emp is None:
                results.append({"event_uuid": ev.event_uuid, "status": "rejected", "reason": "không có nhân viên"})
                continue
            wd = work_date(ts)
            db.add(Attendance(event_uuid=ev.event_uuid, employee_id=emp.id, device_id=dev.id, ts=iso(ts), work_date=wd,
                              type_provisional=p.get("type_provisional"), liveness_score=p.get("liveness_score"),
                              match_score=p.get("match_distance"), model_version=p.get("model_version"),
                              votes=str(p.get("votes")) if p.get("votes") is not None else None,
                              time_synced=ev.time_synced, source="device", received_at=now_iso()))
            db.flush()
            touched.add((emp.id, wd))
            results.append({"event_uuid": ev.event_uuid, "status": "created"})
        elif ev.type == "spoof":
            if db.get(SpoofEvent, ev.event_uuid):
                results.append({"event_uuid": ev.event_uuid, "status": "duplicate"})
                continue
            sus = None
            if p.get("suspected_employee_code") or p.get("suspected_employee_server_id"):
                sus = _resolve_employee(db, {"employee_code": p.get("suspected_employee_code"),
                                             "employee_server_id": p.get("suspected_employee_server_id")})
            snap = _save_snapshot(ev.event_uuid, p["snapshot_b64"]) if p.get("snapshot_b64") else None
            db.add(SpoofEvent(event_uuid=ev.event_uuid, device_id=dev.id, ts=iso(ts),
                              liveness_score=p.get("liveness_score"), suspected_employee_id=sus.id if sus else None,
                              attempts=p.get("attempts"), snapshot_path=snap, time_synced=ev.time_synced,
                              received_at=now_iso()))
            results.append({"event_uuid": ev.event_uuid, "status": "created"})
        else:
            results.append({"event_uuid": ev.event_uuid, "status": "rejected", "reason": "type không hợp lệ"})
    for emp_id, wd in touched:
        repair_day(db, emp_id, wd)
    dev.last_seen = now_iso()
    db.commit()
    return {"results": results, "server_time": now_iso()}


# ------------------------------------------------------------------ đồng bộ nhân viên + embedding
@router.get("/employees/sync")
def employees_sync(since: int = 0, model: str = config.MODEL_VERSION, dev: Device = Depends(current_device),
                   db: Session = Depends(get_db)):
    """Các nhân viên thay đổi sau phiên bản `since` (kể cả tombstone). Pi lưu `version` để lần sau hỏi tiếp."""
    if model != config.MODEL_VERSION:
        raise HTTPException(409, f"Server dùng {config.MODEL_VERSION}, thiết bị dùng {model}")
    emps = db.scalars(select(Employee).where(Employee.data_version > since).order_by(Employee.data_version)).all()
    out = []
    for e in emps:
        vecs = [] if e.deleted or not e.active else [
            base64.b64encode(s.vector).decode() for s in e.samples if s.model_version == model]
        out.append({"id": e.id, "code": e.code, "full_name": e.full_name,
                    "deleted": bool(e.deleted or not e.active), "embeddings": vecs})
    return {"version": current_version(db), "model_version": model, "employees": out}


# ------------------------------------------------------------------ heartbeat
class HeartbeatIn(BaseModel):
    device_id: str | None = None
    device_time: str
    model_version: str | None = None
    camera_fps: float | None = None
    inference_per_s: float | None = None
    temp_c: float | None = None
    outbox_pending: int | None = None
    gallery: int | None = None
    time_synced: bool | None = None
    uptime_s: float | None = None
    app_version: str | None = None


@router.post("/devices/heartbeat")
def heartbeat(hb: HeartbeatIn, dev: Device = Depends(current_device), db: Session = Depends(get_db)):
    now = now_utc()
    try:
        skew = (parse_ts(hb.device_time) - now).total_seconds()
    except ValueError:
        skew = None
    dev.last_seen = iso(now)
    dev.clock_skew_s = skew
    dev.status_json = hb.model_dump_json()
    db.commit()
    return {"server_time": iso(now), "clock_skew_s": skew, "skew_warn": skew is not None and abs(skew) > config.CLOCK_SKEW_WARN_S}


# ------------------------------------------------------------------ đăng ký khuôn mặt khởi tạo từ web
@router.get("/enroll-requests/pending")
def enroll_pending(dev: Device = Depends(current_device), db: Session = Depends(get_db)):
    rows = db.scalars(select(EnrollRequest).where(EnrollRequest.device_id == dev.id, EnrollRequest.status == "pending")
                      .order_by(EnrollRequest.id)).all()
    return [{"id": r.id, "employee": {"id": r.employee.id, "code": r.employee.code, "full_name": r.employee.full_name}}
            for r in rows if not r.employee.deleted]


class EnrollStatusIn(BaseModel):
    status: str      # capturing | failed
    message: str | None = None


@router.post("/enroll-requests/{rid}/status")
def enroll_status(rid: int, body: EnrollStatusIn, dev: Device = Depends(current_device), db: Session = Depends(get_db)):
    r = db.get(EnrollRequest, rid)
    if not r or r.device_id != dev.id:
        raise HTTPException(404, "Không có yêu cầu")
    if body.status not in ("capturing", "failed"):
        raise HTTPException(400, "Trạng thái không hợp lệ")
    if r.status in ("done", "cancelled"):
        return {"status": r.status}
    r.status, r.message, r.updated_at = body.status, body.message, now_iso()
    db.commit()
    return {"status": r.status}


@router.post("/enroll-requests/{rid}/samples")
async def enroll_samples(rid: int, meta: str = Form(...), files: list[UploadFile] = File(...),
                         dev: Device = Depends(current_device), db: Session = Depends(get_db)):
    """meta = JSON [{"file": "01.jpg", "row": [15 số], "pose": "...", "liveness": 0.99}, ...]"""
    r = db.get(EnrollRequest, rid)
    if not r or r.device_id != dev.id:
        raise HTTPException(404, "Không có yêu cầu")
    if r.status in ("done", "cancelled"):
        return {"status": r.status, "n_samples": r.n_samples}
    try:
        emb = get_embedder()
    except EmbedError as e:
        raise HTTPException(503, str(e)) from e
    info = {m["file"]: m for m in json.loads(meta)}
    emp, ok, errors = r.employee, 0, []
    folder = os.path.join("samples", emp.code)
    os.makedirs(os.path.join(config.DATA_DIR, folder), exist_ok=True)
    new_samples = []
    for f in files:
        data = await f.read()
        m = info.get(f.filename, {})
        try:
            vec = emb.embed_with_row(data, m.get("row"))
        except EmbedError as e:
            errors.append(f"{f.filename}: {e}")
            continue
        rel = os.path.join(folder, f"req{rid}_{uuid.uuid4().hex[:8]}.jpg")
        with open(os.path.join(config.DATA_DIR, rel), "wb") as out:
            out.write(data)
        new_samples.append(FaceSample(employee_id=emp.id, source="device", device_id=dev.id, image_path=rel,
                                      pose=m.get("pose"), liveness_score=m.get("liveness"),
                                      model_version=emb.model_version,
                                      vector=np.asarray(vec, np.float32).tobytes(), created_at=now_iso()))
        ok += 1
    if ok < config.MIN_ENROLL_SAMPLES:
        r.status, r.message = "failed", f"Chỉ {ok} mẫu hợp lệ (cần ≥ {config.MIN_ENROLL_SAMPLES}). " + "; ".join(errors[:3])
    else:
        # Đăng ký lại tại thiết bị thay thế mẫu cũ cùng nguồn; ảnh tải lên vẫn giữ.
        for s in list(emp.samples):
            if s.source == "device":
                db.delete(s)
        db.add_all(new_samples)
        r.status, r.message = "done", (f"{ok} mẫu" + (f"; bỏ {len(errors)} mẫu lỗi" if errors else ""))
        touch_employee(db, emp)
        audit(db, f"device:{dev.id}", "enroll_done", emp.code, {"request": rid, "samples": ok})
    r.n_samples, r.updated_at = ok, now_iso()
    db.commit()
    return {"status": r.status, "n_samples": ok, "errors": errors}
