"""Sync Agent (M3) – luồng nền trong Process A, nói chuyện với server theo giao thức thiết kế ở M1 (mục 3.6).

Nhiệm vụ:
  1. Gửi outbox theo lô (≤ 50 sự kiện, mỗi 2s). Lỗi mạng / 5xx -> giữ pending, thử lại theo backoff 2,4,8…60s ±20%.
     400 -> đánh dấu failed. 401 -> dừng, báo "token sai" trên kiosk. Server chống trùng bằng event_uuid.
  2. Heartbeat 30s: FPS, nhiệt độ, outbox, giờ thiết bị -> server trả độ lệch giờ.
  3. Kéo thay đổi nhân viên + embedding (15s) -> ghi SQLite -> tăng gallery_rev để Process B nạp lại.
  4. Nhận yêu cầu đăng ký từ web (3s) -> ra lệnh Process B chụp 8 tư thế -> gửi ảnh + landmark lên server.
Mất mạng không ảnh hưởng chấm công: Process B vẫn ghi SQLite + outbox như ở M2.
"""
import base64
import json
import os
import random
import shutil
import threading
import time

import cv2
import requests

from .db import DB, iso, now_utc, time_synced

APP_VERSION = "m3"


class SyncAgent(threading.Thread):
    def __init__(self, cfg, app):
        super().__init__(daemon=True, name="sync")
        s = cfg["server"]
        self.cfg, self.app = cfg, app
        self.url = s["url"].rstrip("/")
        self.dev_id = cfg["device"]["id"]
        self.timeout = tuple(s.get("timeout_s", [3, 10]))
        self.period = {"outbox": s.get("outbox_period_s", 2), "heartbeat": s.get("heartbeat_s", 30),
                       "employees": s.get("employees_s", 15), "enroll": s.get("enroll_poll_s", 3)}
        self.http = requests.Session()
        self.http.headers.update({"X-Device-Token": s["device_token"], "User-Agent": f"edge/{APP_VERSION}"})
        self.db = DB(cfg["paths"]["db"])
        self.model_version = "sface-2021dec" if cfg["embedder"]["name"] == "sface" else "dlib-resnet-v1"
        self.enroll_dir = os.path.join(os.path.dirname(cfg["paths"]["db"]), "enroll_out")
        os.makedirs(self.enroll_dir, exist_ok=True)
        self.enroll_timeout = float((cfg.get("enroll") or {}).get("timeout_s", 600))
        self.next = {k: 0.0 for k in self.period}
        self.backoff, self.fail_n = 0.0, 0
        self.active = None          # yêu cầu đăng ký đang chụp: {"id", "code", "t"}
        self.t0 = time.monotonic()
        self.status = {"state": "connecting", "last_ok": None, "error": "", "clock_skew_s": None, "sent": 0}

    # ------------------------------------------------------------------ tiện ích
    def _req(self, method, path, **kw):
        return self.http.request(method, self.url + path, timeout=self.timeout, **kw)

    def _ok(self):
        self.fail_n, self.backoff = 0, 0.0
        self.status.update(state="online", last_ok=time.strftime("%H:%M:%S"), error="")

    def _fail(self, err, auth=False):
        self.fail_n += 1
        delay = 60.0 if auth else min(60.0, 2.0 ** min(self.fail_n, 6))
        self.backoff = time.monotonic() + delay * random.uniform(0.8, 1.2)
        self.status.update(state="auth_error" if auth else "offline", error=str(err)[:200])

    def _check(self, r):
        if r.status_code == 401:
            raise PermissionError("Token thiết bị sai (401)")
        if r.status_code >= 500:
            raise ConnectionError(f"Server lỗi {r.status_code}")
        return r

    # ------------------------------------------------------------------ vòng lặp
    def run(self):
        print(f"[sync] server={self.url} device={self.dev_id}", flush=True)
        while not self.app.stop.is_set():
            now = time.monotonic()
            self._check_enroll_output()
            if now < self.backoff:
                time.sleep(0.5)
                continue
            try:
                for task in ("outbox", "heartbeat", "employees", "enroll"):
                    if now >= self.next[task]:
                        getattr(self, f"do_{task}")()
                        self.next[task] = time.monotonic() + self.period[task]
                self._ok()
            except PermissionError as e:
                self._fail(e, auth=True)
            except (requests.RequestException, ConnectionError) as e:
                self._fail(e)
            except Exception as e:  # noqa: BLE001 – không để luồng đồng bộ chết
                self._fail(f"{type(e).__name__}: {e}")
                print(f"[sync] lỗi: {e}", flush=True)
            time.sleep(0.5)

    # ------------------------------------------------------------------ 1. outbox
    def _event(self, kind, payload_json, snapshot_path):
        ev = json.loads(payload_json)
        p = ev.setdefault("payload", {})
        if kind == "attendance":
            code, sid = self.db.employee_ref(p.get("employee_id"))
            p["employee_code"], p["employee_server_id"] = code, sid
        elif kind == "spoof" and p.get("suspected_employee_id"):
            code, sid = self.db.employee_ref(p["suspected_employee_id"])
            p["suspected_employee_code"], p["suspected_employee_server_id"] = code, sid
        if snapshot_path and os.path.exists(snapshot_path):
            img = cv2.imread(snapshot_path)
            if img is not None:
                if img.shape[1] > 640:
                    img = cv2.resize(img, (640, int(img.shape[0] * 640 / img.shape[1])))
                ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    p["snapshot_b64"] = base64.b64encode(buf.tobytes()).decode()
        return ev

    def do_outbox(self):
        while True:
            rows = self.db.outbox_batch(50)
            if not rows:
                return
            events = [self._event(kind, pj, snap) for _, _, kind, pj, snap, _ in rows]
            try:
                r = self._check(self._req("POST", "/api/events", json={"events": events}))
            except Exception as e:
                delay = min(60, 2 ** min(rows[0][5] + 1, 6))
                self.db.outbox_retry([row[0] for row in rows], delay, str(e)[:200])
                self.db.commit()
                raise
            if r.status_code >= 400:
                for _, ev_uuid, *_ in rows:
                    self.db.outbox_done(ev_uuid, "failed", f"HTTP {r.status_code}: {r.text[:150]}")
                self.db.commit()
                return
            ids = {ev_uuid: rid for rid, ev_uuid, *_ in rows}
            for res in r.json()["results"]:
                if res["status"] == "rejected" and "nhân viên" in (res.get("reason") or ""):
                    # Nhân viên chưa có trên server (chưa migrate / mới đăng ký bằng CLI): giữ lại, thử lại sau
                    # thay vì bỏ hẳn -> không mất bản ghi chấm công.
                    self.db.outbox_retry([ids[res["event_uuid"]]], 120, res.get("reason"))
                    continue
                st = "sent" if res["status"] in ("created", "duplicate") else "failed"
                self.db.outbox_done(res["event_uuid"], st, res.get("reason"))
                self.status["sent"] += st == "sent"
            self.db.commit()
            if len(rows) < 50:
                return

    # ------------------------------------------------------------------ 2. heartbeat
    def do_heartbeat(self):
        stats = (self.app.last_msg or {}).get("stats", {})
        temp = None
        try:
            temp = int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000
        except (OSError, ValueError):
            pass
        body = {"device_id": self.dev_id, "device_time": iso(now_utc()), "model_version": self.model_version,
                "camera_fps": round(self.app.cam_fps, 1), "inference_per_s": stats.get("inference_per_s"),
                "temp_c": temp, "outbox_pending": self.db.outbox_pending(), "gallery": stats.get("gallery"),
                "time_synced": time_synced(), "uptime_s": round(time.monotonic() - self.t0),
                "app_version": APP_VERSION}
        r = self._check(self._req("POST", "/api/devices/heartbeat", json=body))
        if r.ok:
            self.status["clock_skew_s"] = r.json().get("clock_skew_s")

    # ------------------------------------------------------------------ 3. nhân viên + embedding
    def do_employees(self):
        since = int(self.db.get_state("employee_version", "0"))
        r = self._check(self._req("GET", "/api/employees/sync", params={"since": since, "model": self.model_version}))
        if r.status_code == 409:
            self.status["error"] = r.json().get("detail", "Lệch model_version")
            return
        r.raise_for_status()
        data = r.json()
        if data["employees"]:
            with self.db.con:
                for e in data["employees"]:
                    self.db.apply_server_employee(e, self.model_version)
            print(f"[sync] áp {len(data['employees'])} thay đổi nhân viên (phiên bản {data['version']})", flush=True)
        if str(data["version"]) != str(since):
            self.db.set_state("employee_version", data["version"])
            self.db.bump_gallery_rev()

    # ------------------------------------------------------------------ 4. đăng ký từ web
    def do_enroll(self):
        if self.active:
            if time.monotonic() - self.active["t"] > self.enroll_timeout:
                self._enroll_status(self.active["id"], "failed", "Quá thời gian chụp trên thiết bị")
                self.app.send_cmd({"cmd": "enroll_cancel", "why": "Quá thời gian"})
                self.active = None
            return
        r = self._check(self._req("GET", "/api/enroll-requests/pending"))
        r.raise_for_status()
        reqs = r.json()
        if not reqs or not self.app.b_alive():
            return
        q = reqs[0]
        self._enroll_status(q["id"], "capturing")
        self.active = {"id": q["id"], "code": q["employee"]["code"], "t": time.monotonic()}
        self.app.send_cmd({"cmd": "enroll", "req_id": q["id"], "code": q["employee"]["code"],
                           "name": q["employee"]["full_name"], "out_dir": self.enroll_dir})
        print(f"[sync] nhận yêu cầu đăng ký #{q['id']} cho {q['employee']['code']}", flush=True)

    def _enroll_status(self, rid, status, message=None):
        self._check(self._req("POST", f"/api/enroll-requests/{rid}/status", json={"status": status, "message": message}))

    def _check_enroll_output(self):
        """Process B ghi result.json khi chụp xong -> gửi lên server. Gửi lỗi thì giữ thư mục để thử lại."""
        try:
            names = os.listdir(self.enroll_dir)
        except OSError:
            return
        for d in names:
            folder = os.path.join(self.enroll_dir, d)
            res_path = os.path.join(folder, "result.json")
            if not os.path.exists(res_path) or time.monotonic() < self.backoff:
                continue
            res = json.load(open(res_path, encoding="utf-8"))
            rid = res["req_id"]
            try:
                if not res["ok"]:
                    self._enroll_status(rid, "failed", res["message"])
                    print(f"[sync] đăng ký #{rid} thất bại: {res['message']}", flush=True)
                else:
                    files = [("files", (s["file"], open(os.path.join(folder, s["file"]), "rb"), "image/jpeg"))
                             for s in res["samples"]]
                    try:
                        r = self._check(self._req("POST", f"/api/enroll-requests/{rid}/samples",
                                                  data={"meta": json.dumps(res["samples"])}, files=files))
                    finally:
                        for _, (_, fh, _) in files:
                            fh.close()
                    r.raise_for_status()
                    out = r.json()
                    print(f"[sync] đăng ký #{rid}: server {out['status']}, {out['n_samples']} mẫu", flush=True)
                    self.next["employees"] = 0.0      # kéo embedding mới về ngay
            except PermissionError as e:
                self._fail(e, auth=True)
                continue
            except (requests.RequestException, ConnectionError) as e:
                self._fail(e)
                continue
            shutil.rmtree(folder, ignore_errors=True)   # ảnh khuôn mặt không giữ lại trên Pi
            if self.active and self.active["id"] == rid:
                self.active = None
