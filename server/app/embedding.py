"""Tạo embedding SFace trên server (phương án B).

- Mẫu chụp tại Pi: Pi gửi ảnh crop (lề 2×) kèm 15 giá trị YuNet (bbox + 5 landmark) đã quy về toạ độ ảnh crop.
  Server căn chỉnh bằng đúng các landmark đó -> vector gần như trùng với vector Pi tự tính.
- Ảnh tải lên từ web: server tự chạy YuNet để tìm khuôn mặt lớn nhất rồi mới căn chỉnh.
"""
import hashlib
import os
import threading

import numpy as np

from . import config

YUNET = "face_detection_yunet_2023mar.onnx"
SFACE = "face_recognition_sface_2021dec.onnx"


class EmbedError(Exception):
    pass


class SFaceServer:
    model_version = config.MODEL_VERSION

    def __init__(self, models_dir):
        import cv2
        self.cv2 = cv2
        y, s = os.path.join(models_dir, YUNET), os.path.join(models_dir, SFACE)
        for p in (y, s):
            if not os.path.exists(p):
                raise FileNotFoundError(f"Thiếu mô hình {p}")
        self.det = cv2.FaceDetectorYN.create(y, "", (320, 320), 0.7, 0.3, 5000)
        self.rec = cv2.FaceRecognizerSF.create(s, "")
        self.lock = threading.Lock()  # đối tượng OpenCV không an toàn khi dùng song song

    def decode(self, data: bytes):
        img = self.cv2.imdecode(np.frombuffer(data, np.uint8), self.cv2.IMREAD_COLOR)
        if img is None:
            raise EmbedError("Không đọc được ảnh")
        return img

    def _feature(self, img, row):
        aligned = self.rec.alignCrop(img, np.asarray(row, np.float32).reshape(1, -1)[:, :15])
        f = self.rec.feature(aligned).flatten().astype(np.float32)
        return f / (np.linalg.norm(f) + 1e-9)

    def embed_with_row(self, data: bytes, row):
        if row is None or len(row) < 14:
            raise EmbedError("Thiếu landmark")
        img = self.decode(data)
        r = list(row) + [1.0] * (15 - len(row))
        with self.lock:
            return self._feature(img, r)

    def embed_detect(self, data: bytes, min_face_px=80):
        """Trả (vector, thông tin). Lỗi -> EmbedError với lý do dễ hiểu."""
        img = self.decode(data)
        h, w = img.shape[:2]
        s = min(1.0, 640 / max(w, h))
        small = self.cv2.resize(img, (int(w * s), int(h * s))) if s < 1 else img
        with self.lock:
            self.det.setInputSize((small.shape[1], small.shape[0]))
            _, faces = self.det.detect(small)
            if faces is None or len(faces) == 0:
                raise EmbedError("Không tìm thấy khuôn mặt")
            faces = faces.copy()
            faces[:, :14] /= s
            best = max(faces, key=lambda r: r[2] * r[3])
            if best[2] < min_face_px:
                raise EmbedError(f"Khuôn mặt quá nhỏ ({int(best[2])}px, cần ≥ {min_face_px}px)")
            vec = self._feature(img, best)
        return vec, {"faces": int(len(faces)), "face_px": int(best[2]), "score": round(float(best[14]), 3)}


class FakeEmbedder:
    """Chỉ dùng cho test tự động khi không có file mô hình: vector suy ra từ nội dung ảnh."""
    model_version = config.MODEL_VERSION

    def _vec(self, data):
        seed = int(hashlib.sha256(data).hexdigest()[:8], 16)
        v = np.random.default_rng(seed).standard_normal(128).astype(np.float32)
        return v / np.linalg.norm(v)

    def embed_with_row(self, data, row):
        if row is None:
            raise EmbedError("Thiếu landmark")
        return self._vec(data)

    def embed_detect(self, data, min_face_px=80):
        if len(data) < 10:
            raise EmbedError("Không tìm thấy khuôn mặt")
        return self._vec(data), {"faces": 1, "face_px": 200, "score": 0.9}


_embedder = None
_error = None


def get_embedder():
    """Nạp một lần. Thiếu mô hình thì các chức năng khác vẫn chạy, chỉ đăng ký khuôn mặt báo lỗi."""
    global _embedder, _error
    if _embedder is None and _error is None:
        try:
            if config.EMBEDDER == "fake":
                _embedder = FakeEmbedder()
            else:
                ok = [d for d in config.MODELS_DIRS
                      if all(os.path.exists(os.path.join(d, f)) for f in (YUNET, SFACE))]
                _embedder = SFaceServer(ok[0] if ok else config.MODELS_DIR)
        except Exception as e:  # noqa: BLE001
            _error = str(e)
    if _embedder is None:
        raise EmbedError(f"Server chưa sẵn sàng tạo embedding: {_error}")
    return _embedder


def status():
    try:
        e = get_embedder()
        return {"ready": True, "model_version": e.model_version, "kind": type(e).__name__}
    except EmbedError as e:
        return {"ready": False, "error": str(e)}
