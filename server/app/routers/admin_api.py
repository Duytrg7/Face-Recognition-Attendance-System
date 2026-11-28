"""API cho web quản trị (thiết kế M1, mục 3.6b; phân quyền mục 3.9b)."""
import io
import json
import os
import uuid

import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import config, embedding
from ..core import (audit, iso, now_iso, now_utc, parse_ts, repair_day, touch_employee, work_date,
                    work_day_range_utc)
from ..db import get_db
from ..models import Attendance, AuditLog, Device, Employee, EnrollRequest, FaceSample, SpoofEvent, User
from ..security import admin_user, current_user, hash_password, hash_token, new_device_token

router = APIRouter(prefix="/api", tags=["web quản trị"])


def to_local(ts):
    return parse_ts(ts).astimezone(config.TZ).strftime("%Y-%m-%d %H:%M:%S") if ts else None


# ================================================================== tổng quan
@router.get("/dashboard")
def dashboard(user: User = Depends(admin_user), db: Session = Depends(get_db)):
    today = work_date(now_utc())
    emps = db.scalars(select(Employee).where(Employee.deleted.is_(False))).all()
    att = db.scalars(select(Attendance).where(Attendance.work_date == today, Attendance.deleted.is_(False))
                     .order_by(Attendance.ts)).all()
    last = {}
    for a in att:
        last[a.employee_id] = a.type_final
    start, _ = work_day_range_utc(today)
    spoof_today = db.scalar(select(func.count()).select_from(SpoofEvent).where(SpoofEvent.ts >= iso(start)))
    unack = db.scalar(select(func.count()).select_from(SpoofEvent).where(SpoofEvent.acknowledged.is_(False)))
    devs = db.scalars(select(Device)).all()
    online = sum(1 for d in devs if d.last_seen and (now_utc() - parse_ts(d.last_seen)).total_seconds()
                 < config.DEVICE_OFFLINE_S)
    enrolled = sum(1 for e in emps if any(s.model_version == config.MODEL_VERSION for s in e.samples))
    return {"work_date": today, "employees": len(emps), "enrolled": enrolled, "present": len(last),
            "inside": sum(1 for v in last.values() if v == "in"), "events_today": len(att),
            "spoof_today": spoof_today, "spoof_unack": unack, "devices": len(devs), "devices_online": online,
            "recent": [att_out(a) for a in reversed(att[-8:])], "embedder": embedding.status()}


# ================================================================== nhân viên
class EmployeeIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    full_name: str = Field(min_length=1, max_length=128)
    department: str | None = None
    active: bool = True


def emp_out(e: Employee):
    samples = [s for s in e.samples if s.model_version == config.MODEL_VERSION]
    return {"id": e.id, "code": e.code, "full_name": e.full_name, "department": e.department, "active": e.active,
            "samples": len(samples), "samples_device": sum(1 for s in samples if s.source == "device"),
            "samples_upload": sum(1 for s in samples if s.source == "upload"),
            "updated_at": to_local(e.updated_at)}


@router.get("/employees")
def list_employees(user: User = Depends(admin_user), db: Session = Depends(get_db)):
    return [emp_out(e) for e in db.scalars(select(Employee).where(Employee.deleted.is_(False)).order_by(Employee.code))]


@router.post("/employees")
def create_employee(body: EmployeeIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    code = body.code.strip().upper()
    old = db.scalar(select(Employee).where(Employee.code == code))
    if old and not old.deleted:
        raise HTTPException(409, f"Mã {code} đã tồn tại")
    if old:  # mã từng bị xoá -> dùng lại bản ghi, xoá mẫu cũ
        e = old
        for s in list(e.samples):
            db.delete(s)
        e.deleted, e.full_name, e.department, e.active = False, body.full_name.strip(), body.department, body.active
    else:
        e = Employee(code=code, full_name=body.full_name.strip(), department=body.department, active=body.active,
                     created_at=now_iso(), updated_at=now_iso())
        db.add(e)
        db.flush()
    touch_employee(db, e)
    audit(db, user.username, "employee_create", code, body.model_dump())
    db.commit()
    return emp_out(e)


@router.put("/employees/{eid}")
def update_employee(eid: int, body: EmployeeIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    e = db.get(Employee, eid)
    if not e or e.deleted:
        raise HTTPException(404, "Không có nhân viên")
    code = body.code.strip().upper()
    if code != e.code and db.scalar(select(Employee).where(Employee.code == code)):
        raise HTTPException(409, f"Mã {code} đã tồn tại")
    before = {"code": e.code, "full_name": e.full_name, "department": e.department, "active": e.active}
    e.code, e.full_name, e.department, e.active = code, body.full_name.strip(), body.department, body.active
    touch_employee(db, e)
    audit(db, user.username, "employee_update", code, {"before": before, "after": body.model_dump()})
    db.commit()
    return emp_out(e)


@router.delete("/employees/{eid}")
def delete_employee(eid: int, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    e = db.get(Employee, eid)
    if not e or e.deleted:
        raise HTTPException(404, "Không có nhân viên")
    e.deleted = True          # tombstone: Pi xoá khỏi gallery ở lần đồng bộ sau; lịch sử chấm công giữ nguyên
    touch_employee(db, e)
    for u in db.scalars(select(User).where(User.employee_id == e.id)):
        u.active = False
    audit(db, user.username, "employee_delete", e.code)
    db.commit()
    return {"ok": True}


@router.get("/employees/{eid}/samples")
def list_samples(eid: int, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(FaceSample).where(FaceSample.employee_id == eid).order_by(FaceSample.id)).all()
    return [{"id": s.id, "source": s.source, "pose": s.pose, "liveness": s.liveness_score,
             "device_id": s.device_id, "created_at": to_local(s.created_at)} for s in rows]


@router.get("/samples/{sid}/image")
def sample_image(sid: int, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(FaceSample, sid)
    if not s:
        raise HTTPException(404)
    return FileResponse(os.path.join(config.DATA_DIR, s.image_path), media_type="image/jpeg")


@router.delete("/samples/{sid}")
def delete_sample(sid: int, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(FaceSample, sid)
    if not s:
        raise HTTPException(404)
    emp = s.employee
    db.delete(s)
    touch_employee(db, emp)
    audit(db, user.username, "sample_delete", emp.code, {"sample": sid})
    db.commit()
    return {"ok": True}


@router.post("/employees/{eid}/photos")
async def upload_photos(eid: int, files: list[UploadFile] = File(...), user: User = Depends(admin_user),
                        db: Session = Depends(get_db)):
    """Đăng ký bằng ảnh tải lên (bổ sung cho cách chụp tại Pi)."""
    e = db.get(Employee, eid)
    if not e or e.deleted:
        raise HTTPException(404, "Không có nhân viên")
    try:
        emb = embedding.get_embedder()
    except embedding.EmbedError as ex:
        raise HTTPException(503, str(ex)) from ex
    folder = os.path.join("samples", e.code)
    os.makedirs(os.path.join(config.DATA_DIR, folder), exist_ok=True)
    results, ok = [], 0
    for f in files:
        data = await f.read()
        if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
            results.append({"file": f.filename, "ok": False, "reason": f"Ảnh lớn hơn {config.MAX_UPLOAD_MB}MB"})
            continue
        try:
            vec, info = emb.embed_detect(data)
        except embedding.EmbedError as ex:
            results.append({"file": f.filename, "ok": False, "reason": str(ex)})
            continue
        rel = os.path.join(folder, f"up_{uuid.uuid4().hex[:10]}.jpg")
        with open(os.path.join(config.DATA_DIR, rel), "wb") as out:
            out.write(data)
        db.add(FaceSample(employee_id=e.id, source="upload", image_path=rel, pose="Ảnh tải lên",
                          model_version=emb.model_version, vector=np.asarray(vec, np.float32).tobytes(),
                          created_at=now_iso()))
        ok += 1
        note = " (ảnh có nhiều khuôn mặt, đã lấy mặt lớn nhất)" if info["faces"] > 1 else ""
        results.append({"file": f.filename, "ok": True, "reason": f"Mặt {info['face_px']}px{note}"})
    if ok:
        touch_employee(db, e)
        audit(db, user.username, "photos_upload", e.code, {"ok": ok, "total": len(files)})
    db.commit()
    return {"added": ok, "results": results}


# ================================================================== yêu cầu đăng ký tại thiết bị
class EnrollReqIn(BaseModel):
    device_id: str


def req_out(r: EnrollRequest):
    return {"id": r.id, "employee_id": r.employee_id, "employee_code": r.employee.code,
            "employee_name": r.employee.full_name, "device_id": r.device_id, "status": r.status,
            "message": r.message, "n_samples": r.n_samples, "created_by": r.created_by,
            "created_at": to_local(r.created_at), "updated_at": to_local(r.updated_at)}


@router.post("/employees/{eid}/enroll-requests")
def create_enroll_request(eid: int, body: EnrollReqIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    e = db.get(Employee, eid)
    if not e or e.deleted:
        raise HTTPException(404, "Không có nhân viên")
    if not db.get(Device, body.device_id):
        raise HTTPException(404, "Không có thiết bị")
    for old in db.scalars(select(EnrollRequest).where(EnrollRequest.employee_id == eid,
                                                       EnrollRequest.status == "pending")):
        old.status, old.message, old.updated_at = "cancelled", "Thay bằng yêu cầu mới", now_iso()
    r = EnrollRequest(employee_id=eid, device_id=body.device_id, status="pending", created_by=user.username,
                      created_at=now_iso(), updated_at=now_iso())
    db.add(r)
    audit(db, user.username, "enroll_request", e.code, {"device": body.device_id})
    db.commit()
    return req_out(r)


@router.get("/enroll-requests")
def list_enroll_requests(employee_id: int | None = None, user: User = Depends(admin_user),
                         db: Session = Depends(get_db)):
    q = select(EnrollRequest).order_by(EnrollRequest.id.desc()).limit(50)
    if employee_id:
        q = q.where(EnrollRequest.employee_id == employee_id)
    return [req_out(r) for r in db.scalars(q)]


@router.post("/enroll-requests/{rid}/cancel")
def cancel_enroll_request(rid: int, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    r = db.get(EnrollRequest, rid)
    if not r:
        raise HTTPException(404)
    if r.status in ("pending", "capturing"):
        r.status, r.message, r.updated_at = "cancelled", f"Huỷ bởi {user.username}", now_iso()
        audit(db, user.username, "enroll_cancel", r.employee.code, {"request": rid})
        db.commit()
    return req_out(r)


# ================================================================== chấm công
def att_out(a: Attendance):
    return {"event_uuid": a.event_uuid, "employee_id": a.employee_id, "employee_code": a.employee.code,
            "employee_name": a.employee.full_name, "device_id": a.device_id, "ts": a.ts, "time": to_local(a.ts),
            "work_date": a.work_date, "type_provisional": a.type_provisional, "type_final": a.type_final,
            "mismatch": bool(a.type_provisional and a.type_final and a.type_provisional != a.type_final),
            "liveness_score": a.liveness_score, "match_score": a.match_score, "time_synced": a.time_synced,
            "source": a.source, "note": a.note, "edited_by": a.edited_by, "deleted": a.deleted}


def _att_query(user, date_from, date_to, employee_id, device_id, include_deleted=False):
    q = select(Attendance).order_by(Attendance.ts.desc())
    if user.role != "admin":                       # nhân viên chỉ xem của mình
        q = q.where(Attendance.employee_id == (user.employee_id or -1))
    elif employee_id:
        q = q.where(Attendance.employee_id == employee_id)
    if date_from:
        q = q.where(Attendance.work_date >= date_from)
    if date_to:
        q = q.where(Attendance.work_date <= date_to)
    if device_id:
        q = q.where(Attendance.device_id == device_id)
    if not include_deleted:
        q = q.where(Attendance.deleted.is_(False))
    return q


@router.get("/attendance")
def list_attendance(date_from: str | None = None, date_to: str | None = None, employee_id: int | None = None,
                    device_id: str | None = None, include_deleted: bool = False, limit: int = Query(500, le=5000),
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = _att_query(user, date_from, date_to, employee_id, device_id, include_deleted and user.role == "admin")
    return [att_out(a) for a in db.scalars(q.limit(limit))]


class ManualIn(BaseModel):
    employee_id: int
    time: str                 # "2026-11-28 08:01" (giờ VN) hoặc ISO có múi giờ
    note: str = Field(min_length=3)


@router.post("/attendance/manual")
def add_manual(body: ManualIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    e = db.get(Employee, body.employee_id)
    if not e or e.deleted:
        raise HTTPException(404, "Không có nhân viên")
    try:
        ts = parse_ts(body.time.replace(" ", "T"))
    except ValueError as ex:
        raise HTTPException(400, "Thời gian không hợp lệ") from ex
    a = Attendance(event_uuid=str(uuid.uuid4()), employee_id=e.id, device_id=None, ts=iso(ts), work_date=work_date(ts),
                   source="manual", note=body.note, edited_by=user.username, received_at=now_iso())
    db.add(a)
    db.flush()
    repair_day(db, e.id, a.work_date)
    audit(db, user.username, "attendance_add", e.code, {"event_uuid": a.event_uuid, "time": to_local(a.ts),
                                                         "note": body.note})
    db.commit()
    return att_out(a)


class EditIn(BaseModel):
    time: str | None = None
    deleted: bool | None = None
    note: str = Field(min_length=3)


@router.put("/attendance/{ev}")
def edit_attendance(ev: str, body: EditIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    a = db.get(Attendance, ev)
    if not a:
        raise HTTPException(404)
    before = {"time": to_local(a.ts), "deleted": a.deleted, "note": a.note}
    old_day = a.work_date
    if body.time:
        try:
            ts = parse_ts(body.time.replace(" ", "T"))
        except ValueError as ex:
            raise HTTPException(400, "Thời gian không hợp lệ") from ex
        a.ts, a.work_date = iso(ts), work_date(ts)
    if body.deleted is not None:
        a.deleted = body.deleted
    a.note, a.edited_by = body.note, user.username
    db.flush()
    repair_day(db, a.employee_id, old_day)
    if a.work_date != old_day:
        repair_day(db, a.employee_id, a.work_date)
    audit(db, user.username, "attendance_edit", a.employee.code,
          {"event_uuid": ev, "before": before, "after": {"time": to_local(a.ts), "deleted": a.deleted, "note": a.note}})
    db.commit()
    return att_out(a)


@router.get("/attendance/export.xlsx")
def export_xlsx(date_from: str | None = None, date_to: str | None = None, employee_id: int | None = None,
                device_id: str | None = None, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    rows = list(db.scalars(_att_query(user, date_from, date_to, employee_id, device_id)))
    rows.sort(key=lambda a: (a.employee.code, a.ts))
    wb = Workbook()
    ws = wb.active
    ws.title = "Tong hop theo ngay"
    head = ["Ngày", "Mã NV", "Họ tên", "Giờ vào đầu", "Giờ ra cuối", "Số lượt", "Thời gian (giờ)", "Ghi chú"]
    ws.append(head)
    groups = {}
    for a in rows:
        groups.setdefault((a.work_date, a.employee.code, a.employee.full_name), []).append(a)
    for (d, code, name), lst in sorted(groups.items()):
        ins = [x for x in lst if x.type_final == "in"]
        outs = [x for x in lst if x.type_final == "out"]
        hours = 0.0
        for i in range(0, len(lst) - 1, 2):     # cộng từng cặp Vào–Ra
            hours += (parse_ts(lst[i + 1].ts) - parse_ts(lst[i].ts)).total_seconds() / 3600
        note = "Thiếu lượt Ra" if len(lst) % 2 else ""
        ws.append([d, code, name, to_local(ins[0].ts)[11:] if ins else "", to_local(outs[-1].ts)[11:] if outs else "",
                   len(lst), round(hours, 2), note])
    ws2 = wb.create_sheet("Chi tiet")
    ws2.append(["Thời gian", "Ngày làm việc", "Mã NV", "Họ tên", "Loại (chính thức)", "Loại (thiết bị)", "Thiết bị",
                "Liveness", "Độ giống", "Nguồn", "Giờ đã đồng bộ", "Ghi chú", "Người sửa", "event_uuid"])
    vn = {"in": "Vào", "out": "Ra"}
    for a in rows:
        ws2.append([to_local(a.ts), a.work_date, a.employee.code, a.employee.full_name, vn.get(a.type_final, ""),
                    vn.get(a.type_provisional, ""), a.device_id or "", a.liveness_score, a.match_score,
                    "Thiết bị" if a.source == "device" else "Nhập tay",
                    {True: "Có", False: "Không"}.get(a.time_synced, ""), a.note or "", a.edited_by or "", a.event_uuid])
    for w in (ws, ws2):
        for c in w[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E79")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for col in w.columns:
            w.column_dimensions[col[0].column_letter].width = max(10, min(40, max(len(str(c.value or "")) for c in col) + 2))
        w.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    audit(db, user.username, "export_xlsx", None, {"from": date_from, "to": date_to, "rows": len(rows)})
    db.commit()
    name = f"cham_cong_{date_from or 'all'}_{date_to or 'all'}.xlsx"
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ================================================================== giả mạo + cảnh báo
def spoof_out(s: SpoofEvent):
    return {"event_uuid": s.event_uuid, "device_id": s.device_id, "ts": s.ts, "time": to_local(s.ts),
            "liveness_score": s.liveness_score, "attempts": s.attempts, "has_snapshot": bool(s.snapshot_path),
            "suspected": ({"id": s.suspected.id, "code": s.suspected.code, "full_name": s.suspected.full_name}
                          if s.suspected else None),
            "acknowledged": s.acknowledged, "acknowledged_by": s.acknowledged_by, "time_synced": s.time_synced}


@router.get("/spoof-events")
def list_spoof(date_from: str | None = None, date_to: str | None = None, only_unack: bool = False,
               user: User = Depends(admin_user), db: Session = Depends(get_db)):
    q = select(SpoofEvent).order_by(SpoofEvent.ts.desc()).limit(300)
    if date_from:
        q = q.where(SpoofEvent.ts >= iso(work_day_range_utc(date_from)[0]))
    if date_to:
        q = q.where(SpoofEvent.ts < iso(work_day_range_utc(date_to)[1]))
    if only_unack:
        q = q.where(SpoofEvent.acknowledged.is_(False))
    return [spoof_out(s) for s in db.scalars(q)]


@router.get("/spoof-events/{ev}/snapshot")
def spoof_snapshot(ev: str, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(SpoofEvent, ev)
    if not s or not s.snapshot_path:
        raise HTTPException(404)
    return FileResponse(os.path.join(config.DATA_DIR, s.snapshot_path), media_type="image/jpeg")


@router.post("/spoof-events/{ev}/ack")
def ack_spoof(ev: str, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(SpoofEvent, ev)
    if not s:
        raise HTTPException(404)
    s.acknowledged, s.acknowledged_by = True, user.username
    audit(db, user.username, "spoof_ack", ev)
    db.commit()
    return spoof_out(s)


@router.post("/spoof-events/ack-all")
def ack_all(user: User = Depends(admin_user), db: Session = Depends(get_db)):
    n = 0
    for s in db.scalars(select(SpoofEvent).where(SpoofEvent.acknowledged.is_(False))):
        s.acknowledged, s.acknowledged_by = True, user.username
        n += 1
    audit(db, user.username, "spoof_ack_all", None, {"n": n})
    db.commit()
    return {"acknowledged": n}


@router.get("/alerts")
def alerts(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Web hỏi định kỳ (10s) để hiện cảnh báo giả mạo mới và thiết bị mất kết nối."""
    if user.role != "admin":
        return {"spoof_unack": 0, "latest": None, "devices_offline": []}
    latest = db.scalar(select(SpoofEvent).where(SpoofEvent.acknowledged.is_(False)).order_by(SpoofEvent.ts.desc()))
    unack = db.scalar(select(func.count()).select_from(SpoofEvent).where(SpoofEvent.acknowledged.is_(False)))
    off = [d.id for d in db.scalars(select(Device)) if not d.last_seen or
           (now_utc() - parse_ts(d.last_seen)).total_seconds() >= config.DEVICE_OFFLINE_S]
    return {"spoof_unack": unack, "latest": spoof_out(latest) if latest else None, "devices_offline": off}


# ================================================================== thiết bị
def dev_out(d: Device):
    st = json.loads(d.status_json) if d.status_json else {}
    age = (now_utc() - parse_ts(d.last_seen)).total_seconds() if d.last_seen else None
    return {"id": d.id, "name": d.name, "online": age is not None and age < config.DEVICE_OFFLINE_S,
            "last_seen": to_local(d.last_seen), "last_seen_age_s": round(age, 1) if age is not None else None,
            "clock_skew_s": d.clock_skew_s,
            "skew_warn": d.clock_skew_s is not None and abs(d.clock_skew_s) > config.CLOCK_SKEW_WARN_S,
            "status": st, "created_at": to_local(d.created_at)}


@router.get("/devices")
def list_devices(user: User = Depends(admin_user), db: Session = Depends(get_db)):
    return [dev_out(d) for d in db.scalars(select(Device).order_by(Device.id))]


class DeviceIn(BaseModel):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=128)


@router.post("/devices")
def create_device(body: DeviceIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    if db.get(Device, body.id):
        raise HTTPException(409, "Mã thiết bị đã tồn tại")
    tok = new_device_token()
    d = Device(id=body.id, name=body.name, token_hash=hash_token(tok), created_at=now_iso())
    db.add(d)
    audit(db, user.username, "device_create", body.id)
    db.commit()
    return {**dev_out(d), "token": tok}


@router.post("/devices/{did}/rotate-token")
def rotate_token(did: str, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    d = db.get(Device, did)
    if not d:
        raise HTTPException(404)
    tok = new_device_token()
    d.token_hash = hash_token(tok)
    audit(db, user.username, "device_rotate_token", did)
    db.commit()
    return {**dev_out(d), "token": tok}


@router.delete("/devices/{did}")
def delete_device(did: str, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    d = db.get(Device, did)
    if not d:
        raise HTTPException(404)
    db.delete(d)
    audit(db, user.username, "device_delete", did)
    db.commit()
    return {"ok": True}


# ================================================================== tài khoản
class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str | None = None
    role: str = Field(pattern="^(admin|employee)$")
    employee_id: int | None = None
    active: bool = True


def usr_out(u: User):
    return {"id": u.id, "username": u.username, "role": u.role, "employee_id": u.employee_id,
            "employee_name": u.employee.full_name if u.employee else None, "active": u.active,
            "created_at": to_local(u.created_at)}


@router.get("/users")
def list_users(user: User = Depends(admin_user), db: Session = Depends(get_db)):
    return [usr_out(u) for u in db.scalars(select(User).order_by(User.username))]


@router.post("/users")
def create_user(body: UserIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(409, "Tên đăng nhập đã tồn tại")
    if not body.password or len(body.password) < 6:
        raise HTTPException(400, "Mật khẩu cần ít nhất 6 ký tự")
    if body.role == "employee" and not body.employee_id:
        raise HTTPException(400, "Tài khoản nhân viên phải gắn với một nhân viên")
    u = User(username=body.username, password_hash=hash_password(body.password), role=body.role,
             employee_id=body.employee_id, active=body.active, created_at=now_iso())
    db.add(u)
    audit(db, user.username, "user_create", body.username, {"role": body.role, "employee_id": body.employee_id})
    db.commit()
    return usr_out(u)


@router.put("/users/{uid}")
def update_user(uid: int, body: UserIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404)
    if u.id == user.id and (body.role != "admin" or not body.active):
        raise HTTPException(400, "Không thể tự hạ quyền hoặc khoá chính mình")
    u.role, u.employee_id, u.active = body.role, body.employee_id, body.active
    if body.password:
        if len(body.password) < 6:
            raise HTTPException(400, "Mật khẩu cần ít nhất 6 ký tự")
        u.password_hash = hash_password(body.password)
    audit(db, user.username, "user_update", u.username, {"role": body.role, "active": body.active,
                                                          "password_changed": bool(body.password)})
    db.commit()
    return usr_out(u)


@router.delete("/users/{uid}")
def delete_user(uid: int, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404)
    if u.id == user.id:
        raise HTTPException(400, "Không thể xoá chính mình")
    db.delete(u)
    audit(db, user.username, "user_delete", u.username)
    db.commit()
    return {"ok": True}


# ================================================================== lưu vết
@router.get("/audit")
def list_audit(limit: int = Query(200, le=2000), user: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit))
    return [{"id": r.id, "time": to_local(r.ts), "username": r.username, "action": r.action, "target": r.target,
             "detail": json.loads(r.detail) if r.detail else None} for r in rows]


# ================================================================== hệ thống
@router.get("/system")
def system(user: User = Depends(admin_user)):
    return {"embedder": embedding.status(), "model_version": config.MODEL_VERSION, "day_start": config.DAY_START,
            "timezone": str(config.TZ), "server_time": now_iso()}

