"""Chế độ đăng ký khuôn mặt trên kiosk, khởi tạo từ web (M3).

Chạy trong Process B, dùng chung camera/khung hình với nhận diện.
- Chế độ chụp tay (mặc định, enroll.manual: true): mỗi tư thế chờ người dùng nhấn Enter/Space trên kiosk; sau khi nhấn,
  trong `capture_s` giây chụp khung ĐẦU TIÊN đạt kiểm tra chất lượng VÀ liveness. Không đạt thì báo lý do và chờ
  nhấn lại. Phím S bỏ qua tư thế, Esc huỷ đăng ký.
- Chế độ tự động (manual: false): đếm ngược `prep_s` giây rồi tự chụp; quá `capture_s` giây thì bỏ qua tư thế. Kết quả ghi ra thư mục <out_dir>/<req_id>/:
  01.jpg ...          ảnh crop lề 2× (JPEG 95)
  result.json         {"ok": bool, "samples": [{"file", "row", "pose", "liveness"}], "message"}
Sync Agent (Process A) thấy result.json thì gửi lên server; server tính embedding (phương án B).
"""
import json
import os
import shutil
import time

import cv2
import numpy as np

from .vision import check_quality

POSES = [
    "Nhìn thẳng vào camera, cách khoảng 50cm",
    "Quay đầu nhẹ sang TRÁI (khoảng 15 độ)",
    "Quay đầu sang TRÁI thêm một chút (khoảng 25 độ)",
    "Quay đầu nhẹ sang PHẢI (khoảng 15 độ)",
    "Quay đầu sang PHẢI thêm một chút (khoảng 25 độ)",
    "Ngẩng đầu nhẹ lên",
    "Cúi đầu nhẹ xuống",
    "Nghiêng đầu nhẹ (tai lệch về một bên vai)",
]
POSE_STRAIGHT = {0}
RELAXED_YAW = [0.35, 2.8]


def crop_with_row(frame, face, k=2.0):
    """Cắt vùng mặt lề k× và quy 15 giá trị YuNet (bbox + 5 landmark + score) về toạ độ ảnh crop."""
    H, W = frame.shape[:2]
    x, y, w, h = face.bbox
    cx, cy, s = x + w / 2, y + h / 2, max(w, h) * k
    x1, y1 = int(max(cx - s / 2, 0)), int(max(cy - s / 2, 0))
    x2, y2 = int(min(cx + s / 2, W)), int(min(cy + s / 2, H))
    row = np.asarray(face.row, np.float64).copy()
    row[0] -= x1
    row[1] -= y1
    row[4:14:2] -= x1
    row[5:14:2] -= y1
    return frame[y1:y2, x1:x2].copy(), [round(float(v), 3) for v in row[:15]]


class EnrollSession:
    def __init__(self, req, cfg, live):
        e = cfg.get("enroll", {}) or {}
        self.req_id, self.code, self.name = req["req_id"], req["code"], req["name"]
        self.cfg, self.live = cfg, live
        self.prep_s, self.capture_s = float(e.get("prep_s", 3)), float(e.get("capture_s", 4))
        self.min_samples = int(e.get("min_samples", 5))
        self.manual = bool(e.get("manual", True))
        self.dir = os.path.join(req["out_dir"], str(self.req_id))
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir, exist_ok=True)
        self.i, self.phase, self.t_phase = 0, self._wait_phase, time.monotonic()
        self.samples, self.skipped, self.hint = [], [], ""
        self.flash, self.flash_until = "", 0.0
        self.done, self.ok, self.message = False, False, ""

    @property
    def _wait_phase(self):
        return "wait" if self.manual else "prep"

    def _flash(self, text, now, s=1.5):
        self.flash, self.flash_until = text, now + s

    def trigger(self, now):
        """Người dùng nhấn Enter/Space: bắt đầu tìm khung đạt chuẩn để chụp."""
        if not self.done and self.phase == "wait":
            self.phase, self.t_phase, self.hint = "capture", now, ""

    def skip(self, now):
        if not self.done:
            self.skipped.append(self.i)
            self._next(now)
            self._flash("Đã bỏ qua tư thế", now)

    @property
    def pose(self):
        return POSES[self.i % len(POSES)]

    def _next(self, now):
        self.i += 1
        self.phase, self.t_phase, self.hint = self._wait_phase, now, ""
        if self.i >= len(POSES):
            self._finish()

    def _finish(self):
        self.done = True
        self.ok = len(self.samples) >= self.min_samples
        self.message = (f"{len(self.samples)}/{len(POSES)} mẫu" +
                        (f"; bỏ qua: {', '.join(str(k + 1) for k in self.skipped)}" if self.skipped else ""))
        if not self.ok:
            self.message = f"Chỉ chụp được {len(self.samples)} mẫu (cần ≥ {self.min_samples}). " + self.message
        tmp = os.path.join(self.dir, "result.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"req_id": self.req_id, "code": self.code, "ok": self.ok, "message": self.message,
                       "samples": self.samples}, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(self.dir, "result.json"))   # ghi nguyên tử: A không đọc file dở

    def cancel(self, why="Đã huỷ"):
        self.samples = []
        self.skipped = list(range(len(POSES)))
        self._finish()
        self.message = why

    def step(self, frame, face, now):
        """Xử lý một khung; trả thông điệp cho kiosk."""
        if self.done:
            return self.status(now)
        el = now - self.t_phase
        if self.phase == "prep":
            if el >= self.prep_s:
                self.phase, self.t_phase = "capture", now
        elif self.phase == "capture":
            if face is None or face.row is None:
                self.hint = "Không thấy khuôn mặt"
            else:
                q = dict(self.cfg["quality"])
                if self.i % len(POSES) not in POSE_STRAIGHT:
                    q["yaw_ratio"] = RELAXED_YAW
                okq, hint = check_quality(frame, face, q)
                ls = self.live.score(frame, face) if (okq and self.live) else (1.0 if okq else None)
                if not okq:
                    self.hint = hint
                elif ls < self.cfg["liveness"]["threshold"]:
                    self.hint = f"Liveness thấp ({ls:.2f}) – kiểm tra ánh sáng"
                else:
                    crop, row = crop_with_row(frame, face)
                    fname = f"{len(self.samples) + 1:02d}.jpg"
                    cv2.imwrite(os.path.join(self.dir, fname), crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
                    self.samples.append({"file": fname, "row": row, "pose": self.pose, "liveness": round(ls, 4)})
                    self._next(now)
                    self._flash(f"✓ Đã chụp mẫu {len(self.samples)}", now)
                    return self.status(now)
            if el >= self.capture_s:
                if self.manual:      # chụp tay: không bỏ qua, báo lý do rồi chờ nhấn lại
                    self.phase, self.t_phase = "wait", now
                    self._flash(f"Chưa chụp được: {self.hint or 'không đạt chuẩn'}. Nhấn Enter để thử lại", now, 4)
                else:
                    self.skipped.append(self.i)
                    self._next(now)
                    self._flash("Bỏ qua tư thế này", now)
        elif self.phase == "wait":
            pass
        return self.status(now)

    def status(self, now):
        flash = self.flash if now < self.flash_until else ""
        if self.done:
            return {"state": "enroll", "phase": "done", "name": self.name, "code": self.code, "ok": self.ok,
                    "hint": ("Đã chụp xong, đang gửi lên server… " if self.ok else "Đăng ký không thành công. ")
                    + self.message, "progress": 1.0, "count": len(self.samples), "total": len(POSES)}
        left = max(0.0, (self.prep_s if self.phase == "prep" else self.capture_s) - (now - self.t_phase))
        if self.phase == "wait":
            hint = "Chỉnh tư thế rồi nhấn ENTER (hoặc SPACE) để chụp  ·  S: bỏ qua  ·  Esc: huỷ"
        elif self.phase == "prep":
            hint = f"Chuẩn bị… {left:.0f}"
        else:
            hint = self.hint or "Giữ yên…"
        return {"state": "enroll", "phase": self.phase, "name": self.name, "code": self.code,
                "pose": f"Tư thế {self.i + 1}/{len(POSES)}: {self.pose}",
                "countdown": round(left, 1), "hint": (flash + "\n" + hint) if flash else hint,
                "progress": self.i / len(POSES), "count": len(self.samples), "total": len(POSES)}
