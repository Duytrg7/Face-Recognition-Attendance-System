"""CSDL server (thiết kế M1, mục 3.7a). Thời gian lưu dạng chuỗi ISO-8601 UTC ('...Z') để sắp xếp được."""
from sqlalchemy import Boolean, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Meta(Base):
    __tablename__ = "meta"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(128))
    department: Mapped[str | None] = mapped_column(String(128), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)       # tombstone, để Pi biết mà xoá
    data_version: Mapped[int] = mapped_column(Integer, default=0, index=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    samples: Mapped[list["FaceSample"]] = relationship(back_populates="employee")


class FaceSample(Base):
    """Ảnh mẫu đăng ký (chụp tại Pi hoặc tải lên) + embedding tính trên server."""
    __tablename__ = "face_samples"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))                  # device | upload
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    image_path: Mapped[str] = mapped_column(String(256))
    pose: Mapped[str | None] = mapped_column(String(128), nullable=True)
    liveness_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_version: Mapped[str] = mapped_column(String(32))
    vector: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[str] = mapped_column(String(32))
    employee: Mapped[Employee] = relationship(back_populates="samples")


class EnrollRequest(Base):
    __tablename__ = "enroll_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|capturing|done|failed|cancelled
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    n_samples: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[str] = mapped_column(String(32))
    employee: Mapped[Employee] = relationship()


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    token_hash: Mapped[str] = mapped_column(String(128))
    last_seen: Mapped[str | None] = mapped_column(String(32), nullable=True)
    clock_skew_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    status_json: Mapped[str | None] = mapped_column(Text, nullable=True)   # heartbeat gần nhất
    created_at: Mapped[str] = mapped_column(String(32))


class Attendance(Base):
    __tablename__ = "attendance"
    event_uuid: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ts: Mapped[str] = mapped_column(String(32), index=True)               # UTC
    work_date: Mapped[str] = mapped_column(String(10), index=True)        # ngày làm việc (giờ VN, từ DAY_START)
    type_provisional: Mapped[str | None] = mapped_column(String(8), nullable=True)
    type_final: Mapped[str | None] = mapped_column(String(8), nullable=True)
    liveness_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    votes: Mapped[str | None] = mapped_column(String(32), nullable=True)
    time_synced: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="device")      # device | manual
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_at: Mapped[str] = mapped_column(String(32))
    employee: Mapped[Employee] = relationship()


class SpoofEvent(Base):
    __tablename__ = "spoof_events"
    event_uuid: Mapped[str] = mapped_column(String(64), primary_key=True)
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ts: Mapped[str] = mapped_column(String(32), index=True)
    liveness_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    suspected_employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    attempts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_path: Mapped[str | None] = mapped_column(String(256), nullable=True)
    time_synced: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_at: Mapped[str] = mapped_column(String(32))
    suspected: Mapped[Employee | None] = relationship()


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))                         # admin | employee
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[str] = mapped_column(String(32))
    employee: Mapped[Employee | None] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[str] = mapped_column(String(32), index=True)
    username: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str | None] = mapped_column(String(128), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
