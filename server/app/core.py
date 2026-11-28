"""Hàm dùng chung: thời gian, phiên bản dữ liệu nhân viên, lưu vết, ghép cặp Vào/Ra."""
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .models import Attendance, AuditLog, Employee, Meta


# ------------------------------------------------------------------ thời gian
def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def now_iso():
    return iso(now_utc())


def parse_ts(s):
    """Nhận ISO-8601 (có Z / offset). Không có múi giờ -> hiểu là giờ Việt Nam (dữ liệu nhập tay)."""
    dt = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.TZ)
    return dt.astimezone(timezone.utc)


def work_date(ts_utc):
    """Ngày làm việc theo giờ địa phương, bắt đầu từ DAY_START (vd 04:00)."""
    hh, mm = [int(x) for x in config.DAY_START.split(":")]
    loc = ts_utc.astimezone(config.TZ) - timedelta(hours=hh, minutes=mm)
    return loc.date().isoformat()


def work_day_range_utc(date_str):
    """(bắt đầu, kết thúc) UTC của một ngày làm việc."""
    hh, mm = [int(x) for x in config.DAY_START.split(":")]
    d = datetime.fromisoformat(date_str).replace(hour=hh, minute=mm, tzinfo=config.TZ)
    return d.astimezone(timezone.utc), (d + timedelta(days=1)).astimezone(timezone.utc)


# ------------------------------------------------------------------ phiên bản dữ liệu nhân viên
def bump_version(db: Session) -> int:
    m = db.get(Meta, "employee_version")
    v = int(m.value) + 1 if m else 1
    if m:
        m.value = str(v)
    else:
        db.add(Meta(key="employee_version", value=str(v)))
    return v


def current_version(db: Session) -> int:
    m = db.get(Meta, "employee_version")
    return int(m.value) if m else 0


def touch_employee(db: Session, emp: Employee):
    """Đánh dấu nhân viên đã thay đổi để Pi kéo về ở lần đồng bộ sau."""
    emp.data_version = bump_version(db)
    emp.updated_at = now_iso()


# ------------------------------------------------------------------ lưu vết
def audit(db: Session, username, action, target=None, detail=None):
    db.add(AuditLog(ts=now_iso(), username=username, action=action, target=target,
                    detail=json.dumps(detail, ensure_ascii=False) if detail is not None else None))


# ------------------------------------------------------------------ ghép cặp Vào/Ra chính thức
def repair_day(db: Session, employee_id: int, wdate: str):
    """Sắp xếp toàn bộ bản ghi (gồm bản ghi tay, sự kiện offline đến trễ) theo thời gian rồi gán lẻ=Vào, chẵn=Ra."""
    rows = db.scalars(select(Attendance).where(Attendance.employee_id == employee_id, Attendance.work_date == wdate,
                                               Attendance.deleted.is_(False)).order_by(Attendance.ts)).all()
    for i, r in enumerate(rows):
        r.type_final = "in" if i % 2 == 0 else "out"
