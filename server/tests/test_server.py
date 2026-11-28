"""Kiểm thử server bằng Pi giả lập (EMBEDDER=fake, không cần file mô hình).

Chạy:  cd server && python -m pytest -q
"""
import base64
import io
import json
import os
import sys
import tempfile
import uuid

import pytest

TMP = tempfile.mkdtemp(prefix="att_test_")
os.environ.update(DATA_DIR=TMP, EMBEDDER="fake", DEVICE_ID="pi-01", DEVICE_TOKEN="tok-pi-01",
                  ADMIN_USERNAME="admin", ADMIN_PASSWORD="admin123", MIN_ENROLL_SAMPLES="3")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

DEV = {"X-Device-Token": "tok-pi-01"}


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        r = client.post("/auth/login", json={"username": "admin", "password": "admin123"})
        assert r.status_code == 200
        yield client


def ev_att(code, ts, typ="in"):
    return {"event_uuid": str(uuid.uuid4()), "device_id": "pi-01", "type": "attendance", "ts": ts, "time_synced": True,
            "payload": {"employee_code": code, "type_provisional": typ, "liveness_score": 0.99,
                        "match_distance": 0.7, "model_version": "sface-2021dec", "votes": "9/10"}}


def test_auth_required(c):
    anon = TestClient(app)
    assert anon.get("/api/employees").status_code == 401
    assert anon.post("/api/events", json={"events": []}).status_code == 401
    assert anon.post("/api/events", json={"events": []}, headers={"X-Device-Token": "sai"}).status_code == 401


def test_employee_crud_and_sync(c):
    r = c.post("/api/employees", json={"code": "nv001", "full_name": "Trương Sĩ Duy"})
    assert r.status_code == 200 and r.json()["code"] == "NV001"
    assert c.post("/api/employees", json={"code": "NV001", "full_name": "X"}).status_code == 409
    c.post("/api/employees", json={"code": "NV002", "full_name": "Nguyễn Đào Duy"})
    s = c.get("/api/employees/sync?since=0", headers=DEV).json()
    assert {e["code"] for e in s["employees"]} == {"NV001", "NV002"}
    v = s["version"]
    assert c.get(f"/api/employees/sync?since={v}", headers=DEV).json()["employees"] == []
    assert c.get("/api/employees/sync?since=0&model=dlib-resnet-v1", headers=DEV).status_code == 409


def test_enroll_flow_from_web(c):
    emp = next(e for e in c.get("/api/employees").json() if e["code"] == "NV001")
    req = c.post(f"/api/employees/{emp['id']}/enroll-requests", json={"device_id": "pi-01"}).json()
    pend = c.get("/api/enroll-requests/pending", headers=DEV).json()
    assert pend and pend[0]["id"] == req["id"] and pend[0]["employee"]["code"] == "NV001"
    v0 = c.get("/api/employees/sync?since=0", headers=DEV).json()["version"]
    assert c.post(f"/api/enroll-requests/{req['id']}/status", json={"status": "capturing"}, headers=DEV).json()[
        "status"] == "capturing"
    meta, files = [], []
    for i in range(4):
        name = f"{i:02d}.jpg"
        meta.append({"file": name, "row": [10, 10, 100, 100] + [50] * 10 + [0.9], "pose": f"P{i}", "liveness": 0.99})
        files.append(("files", (name, io.BytesIO(f"img{i}".encode() * 10), "image/jpeg")))
    r = c.post(f"/api/enroll-requests/{req['id']}/samples", data={"meta": json.dumps(meta)}, files=files, headers=DEV)
    assert r.status_code == 200 and r.json()["status"] == "done" and r.json()["n_samples"] == 4
    s = c.get(f"/api/employees/sync?since={v0}", headers=DEV).json()
    nv1 = next(e for e in s["employees"] if e["code"] == "NV001")
    assert len(nv1["embeddings"]) == 4
    assert len(base64.b64decode(nv1["embeddings"][0])) == 128 * 4
    assert c.get(f"/api/employees/{emp['id']}/samples").json()[0]["source"] == "device"


def test_enroll_too_few_samples(c):
    emp = next(e for e in c.get("/api/employees").json() if e["code"] == "NV002")
    req = c.post(f"/api/employees/{emp['id']}/enroll-requests", json={"device_id": "pi-01"}).json()
    meta = [{"file": "a.jpg", "row": [1] * 15}]
    r = c.post(f"/api/enroll-requests/{req['id']}/samples", data={"meta": json.dumps(meta)},
               files=[("files", ("a.jpg", io.BytesIO(b"x" * 50), "image/jpeg"))], headers=DEV)
    assert r.json()["status"] == "failed"


def test_upload_photos(c):
    emp = next(e for e in c.get("/api/employees").json() if e["code"] == "NV002")
    r = c.post(f"/api/employees/{emp['id']}/photos",
               files=[("files", ("a.jpg", io.BytesIO(b"photo-a" * 20), "image/jpeg")),
                      ("files", ("b.jpg", io.BytesIO(b"x"), "image/jpeg"))]).json()
    assert r["added"] == 1 and r["results"][1]["ok"] is False


def test_events_idempotent_and_pairing(c):
    e1 = ev_att("NV001", "2026-11-28T01:00:00.000Z", "in")
    e2 = ev_att("NV001", "2026-11-28T10:00:00.000Z", "in")   # Pi tạm tính sai (vd. mất dữ liệu cục bộ)
    bad = ev_att("NV999", "2026-11-28T01:00:00.000Z")
    r = c.post("/api/events", json={"events": [e1, e2, bad]}, headers=DEV).json()
    assert [x["status"] for x in r["results"]] == ["created", "created", "rejected"]
    r = c.post("/api/events", json={"events": [e1]}, headers=DEV).json()
    assert r["results"][0]["status"] == "duplicate"
    rows = c.get("/api/attendance?date_from=2026-11-28&date_to=2026-11-28").json()
    byid = {x["event_uuid"]: x for x in rows}
    assert byid[e1["event_uuid"]]["type_final"] == "in"
    assert byid[e2["event_uuid"]]["type_final"] == "out" and byid[e2["event_uuid"]]["mismatch"] is True
    # sự kiện offline đến trễ, nằm giữa -> ghép cặp lại
    late = ev_att("NV001", "2026-11-28T05:00:00.000Z", "out")
    c.post("/api/events", json={"events": [late]}, headers=DEV)
    rows = {x["event_uuid"]: x for x in c.get("/api/attendance?date_from=2026-11-28").json()}
    assert rows[late["event_uuid"]]["type_final"] == "out" and rows[e2["event_uuid"]]["type_final"] == "in"


def test_work_day_boundary(c):
    # 02:30 giờ VN (19:30Z hôm trước) thuộc ngày làm việc trước vì DAY_START = 04:00
    e = ev_att("NV002", "2026-11-28T19:30:00.000Z")
    c.post("/api/events", json={"events": [e]}, headers=DEV)
    row = next(x for x in c.get("/api/attendance").json() if x["event_uuid"] == e["event_uuid"])
    assert row["work_date"] == "2026-11-28" and row["time"] == "2026-11-29 02:30:00"


def test_manual_edit_with_audit(c):
    emp = next(e for e in c.get("/api/employees").json() if e["code"] == "NV002")
    assert c.post("/api/attendance/manual", json={"employee_id": emp["id"], "time": "2026-11-27 08:00",
                                                  "note": ""}).status_code == 422
    a = c.post("/api/attendance/manual", json={"employee_id": emp["id"], "time": "2026-11-27 08:00",
                                               "note": "Quên chấm"}).json()
    assert a["source"] == "manual" and a["time"] == "2026-11-27 08:00:00" and a["type_final"] == "in"
    b = c.put(f"/api/attendance/{a['event_uuid']}", json={"time": "2026-11-27 08:15", "note": "Sửa giờ"}).json()
    assert b["time"] == "2026-11-27 08:15:00" and b["edited_by"] == "admin"
    c.put(f"/api/attendance/{a['event_uuid']}", json={"deleted": True, "note": "Nhập nhầm"})
    assert all(x["event_uuid"] != a["event_uuid"] for x in c.get("/api/attendance").json())
    acts = [x["action"] for x in c.get("/api/audit").json()]
    assert {"attendance_add", "attendance_edit"} <= set(acts)


def test_export_xlsx(c):
    r = c.get("/api/attendance/export.xlsx?date_from=2026-11-28&date_to=2026-11-28")
    assert r.status_code == 200
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Tong hop theo ngay", "Chi tiet"]
    assert wb["Chi tiet"].max_row >= 4


def test_spoof_and_alerts(c):
    ev = {"event_uuid": str(uuid.uuid4()), "type": "spoof", "ts": "2026-11-28T02:00:00Z", "time_synced": True,
          "payload": {"liveness_score": 0.01, "suspected_employee_code": "NV001", "attempts": 1,
                      "snapshot_b64": base64.b64encode(b"\xff\xd8fakejpeg").decode()}}
    assert c.post("/api/events", json={"events": [ev]}, headers=DEV).json()["results"][0]["status"] == "created"
    al = c.get("/api/alerts").json()
    assert al["spoof_unack"] == 1 and al["latest"]["suspected"]["code"] == "NV001"
    assert c.get(f"/api/spoof-events/{ev['event_uuid']}/snapshot").status_code == 200
    c.post(f"/api/spoof-events/{ev['event_uuid']}/ack")
    assert c.get("/api/alerts").json()["spoof_unack"] == 0


def test_heartbeat_and_devices(c):
    r = c.post("/api/devices/heartbeat", json={"device_time": "2026-11-28T09:00:00Z", "camera_fps": 10.1,
                                               "outbox_pending": 0}, headers=DEV).json()
    assert "server_time" in r and r["clock_skew_s"] is not None
    d = c.get("/api/devices").json()[0]
    assert d["id"] == "pi-01" and d["online"] and d["status"]["camera_fps"] == 10.1
    new = c.post("/api/devices", json={"id": "pi-02", "name": "Cổng sau"}).json()
    assert c.get("/api/enroll-requests/pending", headers={"X-Device-Token": new["token"]}).status_code == 200


def test_employee_role_sees_only_own(c):
    emps = {e["code"]: e for e in c.get("/api/employees").json()}
    c.post("/api/users", json={"username": "duy", "password": "123456", "role": "employee",
                               "employee_id": emps["NV002"]["id"]})
    u = TestClient(app)
    assert u.post("/auth/login", json={"username": "duy", "password": "123456"}).status_code == 200
    rows = u.get("/api/attendance").json()
    assert rows and all(r["employee_code"] == "NV002" for r in rows)
    assert u.get("/api/employees").status_code == 403
    assert u.get(f"/api/attendance?employee_id={emps['NV001']['id']}").json() == rows
    assert u.post("/auth/change-password", json={"old_password": "123456", "new_password": "abcdef"}).json()["ok"]


def test_delete_employee_tombstone(c):
    emp = next(e for e in c.get("/api/employees").json() if e["code"] == "NV002")
    v = c.get("/api/employees/sync?since=0", headers=DEV).json()["version"]
    c.delete(f"/api/employees/{emp['id']}")
    s = c.get(f"/api/employees/sync?since={v}", headers=DEV).json()
    assert s["employees"][0]["code"] == "NV002" and s["employees"][0]["deleted"] is True
    assert s["employees"][0]["embeddings"] == []
