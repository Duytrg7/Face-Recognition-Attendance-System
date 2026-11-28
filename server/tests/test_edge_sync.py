"""Kiểm thử tích hợp Pi <-> server: Sync Agent thật (edge/attendance/sync.py) nói chuyện với server thật qua HTTP.

Process B được giả lập: ghi sự kiện vào SQLite như inference.py và ghi result.json như enroll_session.py.
Chạy:  cd server && python -m pytest -q tests/test_edge_sync.py
"""
import json
import os
import socket
import sys
import tempfile
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP = tempfile.mkdtemp(prefix="att_e2e_")
os.environ.update(DATA_DIR=os.path.join(TMP, "server"), EMBEDDER="fake", DEVICE_ID="pi-01", DEVICE_TOKEN="tok-e2e",
                  ADMIN_PASSWORD="admin123", MIN_ENROLL_SAMPLES="3")
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "edge"))

import requests  # noqa: E402
import uvicorn  # noqa: E402

from app.main import app as server_app  # noqa: E402
from attendance.db import DB  # noqa: E402
from attendance.sync import SyncAgent  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


PORT = free_port()
URL = f"http://127.0.0.1:{PORT}"


class FakeApp:
    """Phần Process A mà Sync Agent cần."""

    def __init__(self):
        self.stop = threading.Event()
        self.cam_fps, self.last_msg, self.cmds = 10.0, {"stats": {"gallery": 0}}, []

    def b_alive(self):
        return True

    def send_cmd(self, c):
        self.cmds.append(c)


def wait(cond, t=15):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.2)
    return False


@pytest.fixture(scope="module")
def env():
    srv = uvicorn.Server(uvicorn.Config(server_app, host="127.0.0.1", port=PORT, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    assert wait(lambda: requests.get(URL + "/api/ping", timeout=1).ok if _up() else False)
    admin = requests.Session()
    admin.post(URL + "/auth/login", json={"username": "admin", "password": "admin123"}).raise_for_status()
    edge_dir = os.path.join(TMP, "edge")
    os.makedirs(edge_dir)
    cfg = {"device": {"id": "pi-01"}, "embedder": {"name": "sface"}, "paths": {"db": os.path.join(edge_dir, "a.db")},
           "enroll": {"timeout_s": 60},
           "server": {"url": URL, "device_token": "tok-e2e", "outbox_period_s": 0.5, "heartbeat_s": 1,
                      "employees_s": 1, "enroll_poll_s": 0.5, "timeout_s": [1, 3]}}
    db = DB(cfg["paths"]["db"])
    fake = FakeApp()
    yield {"admin": admin, "cfg": cfg, "db": db, "app": fake}
    fake.stop.set()
    srv.should_exit = True


def _up():
    try:
        requests.get(URL + "/api/ping", timeout=0.5)
        return True
    except requests.RequestException:
        return False


def test_full_flow(env):
    admin, cfg, db, fake = env["admin"], env["cfg"], env["db"], env["app"]
    # 1) Dữ liệu M2 trên Pi: NV001 đăng ký bằng CLI, 1 sự kiện chấm công đang pending từ trước khi có server
    eid = db.add_employee("NV001", "Trương Sĩ Duy")
    db.add_embedding(eid, "sface-2021dec", [0.1] * 128, "camera")
    db.commit()
    ev_old, _ = db.record_attendance("pi-01", eid, "in", 0.99, 0.7, "sface-2021dec", "9/10")
    snap = os.path.join(TMP, "snap.jpg")
    import cv2
    import numpy as np
    cv2.imwrite(snap, np.full((480, 640, 3), 128, np.uint8))
    ev_spoof, _ = db.record_spoof("pi-01", 0.02, eid, 1, snap)
    assert db.outbox_pending() == 2

    # 2) Server đã có NV001 (sau migrate) và NV002 tạo từ web
    admin.post(URL + "/api/employees", json={"code": "NV001", "full_name": "Trương Sĩ Duy"}).raise_for_status()
    nv2 = admin.post(URL + "/api/employees", json={"code": "NV002", "full_name": "Nguyễn Đào Duy"}).json()

    agent = SyncAgent(cfg, fake)
    agent.start()
    assert wait(lambda: db.outbox_pending() == 0), agent.status
    assert agent.status["state"] == "online"
    rows = admin.get(URL + "/api/attendance").json()
    assert [r["event_uuid"] for r in rows] == [ev_old] and rows[0]["employee_code"] == "NV001"
    sp = admin.get(URL + "/api/spoof-events").json()[0]
    assert sp["event_uuid"] == ev_spoof and sp["has_snapshot"] and sp["suspected"]["code"] == "NV001"

    # 3) Heartbeat -> thiết bị online trên web
    assert wait(lambda: admin.get(URL + "/api/devices").json()[0]["online"])

    # 4) Đồng bộ nhân viên: NV002 về Pi; NV001 có embedding CLI, server chưa có -> giữ embedding cục bộ
    assert wait(lambda: db.con.execute("SELECT COUNT(*) FROM employees WHERE code='NV002'").fetchone()[0] == 1)
    assert len(db.gallery_rows("sface-2021dec")) == 1

    # 5) Đăng ký từ web -> Sync Agent ra lệnh cho B -> B (giả lập) ghi result.json -> gửi lên -> embedding về Pi
    admin.post(URL + f"/api/employees/{nv2['id']}/enroll-requests", json={"device_id": "pi-01"}).raise_for_status()
    assert wait(lambda: any(c["cmd"] == "enroll" for c in fake.cmds))
    cmd = next(c for c in fake.cmds if c["cmd"] == "enroll")
    assert cmd["code"] == "NV002"
    folder = os.path.join(cmd["out_dir"], str(cmd["req_id"]))
    os.makedirs(folder, exist_ok=True)
    samples = []
    for i in range(4):
        fn = f"{i + 1:02d}.jpg"
        cv2.imwrite(os.path.join(folder, fn), np.full((300, 300, 3), 40 * i, np.uint8))
        samples.append({"file": fn, "row": [50, 50, 200, 200] + [100] * 10 + [0.9], "pose": f"P{i}", "liveness": 0.99})
    with open(os.path.join(folder, "result.json"), "w") as f:
        json.dump({"req_id": cmd["req_id"], "code": "NV002", "ok": True, "message": "4/8", "samples": samples}, f)
    assert wait(lambda: admin.get(URL + "/api/enroll-requests").json()[0]["status"] == "done")
    assert wait(lambda: len(db.gallery_rows("sface-2021dec")) == 5)       # 1 (NV001 cục bộ) + 4 (NV002 từ server)
    assert not os.path.exists(folder)                                     # ảnh đã xoá khỏi Pi sau khi gửi
    rev = db.get_state("gallery_rev")
    assert rev and int(rev) >= 2

    # 6) Xoá NV002 trên web -> tombstone -> Pi ngừng nhận diện NV002
    admin.delete(URL + f"/api/employees/{nv2['id']}").raise_for_status()
    assert wait(lambda: len(db.gallery_rows("sface-2021dec")) == 1)

    # 7) Mất mạng: server không truy cập được -> sự kiện giữ pending, có mạng lại thì gửi hết, không trùng
    agent.url = "http://127.0.0.1:1"
    for _ in range(3):
        db.record_attendance("pi-01", eid, "out", 0.98, 0.69, "sface-2021dec", "8/10")
    assert wait(lambda: agent.status["state"] == "offline")
    time.sleep(1)
    assert db.outbox_pending() == 3
    agent.url = URL
    agent.backoff = 0
    db.con.execute("UPDATE outbox SET next_retry_at=NULL")
    db.commit()
    assert wait(lambda: db.outbox_pending() == 0, 20), agent.status
    assert len(admin.get(URL + "/api/attendance").json()) == 4

    # 8) Token sai -> auth_error, không gửi
    agent.http.headers["X-Device-Token"] = "sai"
    agent.backoff = 0
    agent.next["heartbeat"] = 0
    assert wait(lambda: agent.status["state"] == "auth_error")
