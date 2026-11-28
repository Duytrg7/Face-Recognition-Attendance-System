"""Cấu hình server, đọc từ biến môi trường (file .env khi chạy bằng Docker Compose)."""
import os
from zoneinfo import ZoneInfo


def _env(k, default=None):
    v = os.environ.get(k)
    return v if v not in (None, "") else default


DATA_DIR = os.path.abspath(_env("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "data")))
DB_URL = _env("DB_URL", f"sqlite:///{os.path.join(DATA_DIR, 'server.db')}")
MODELS_DIR = os.path.abspath(_env("MODELS_DIR", os.path.join(os.path.dirname(__file__), "..", "models")))
# Mô hình chép tay vào <DATA_DIR>/models được ưu tiên hơn bản tải lúc build Docker
MODELS_DIRS = [os.path.join(DATA_DIR, "models"), MODELS_DIR]
WEB_DIST = os.path.abspath(_env("WEB_DIST", os.path.join(os.path.dirname(__file__), "..", "..", "web", "dist")))

SESSION_HOURS = int(_env("SESSION_HOURS", "12"))
COOKIE_SECURE = _env("COOKIE_SECURE", "0") == "1"

ADMIN_USERNAME = _env("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = _env("ADMIN_PASSWORD", "admin123")
BOOTSTRAP_DEVICE_ID = _env("DEVICE_ID")           # tạo sẵn thiết bị khi khởi động (tiện cho lần đầu)
BOOTSTRAP_DEVICE_NAME = _env("DEVICE_NAME", "Điểm chấm công")
BOOTSTRAP_DEVICE_TOKEN = _env("DEVICE_TOKEN")

TZ = ZoneInfo(_env("TZ_NAME", "Asia/Ho_Chi_Minh"))
DAY_START = _env("DAY_START", "04:00")           # mốc bắt đầu ngày làm việc (giống Pi)
CLOCK_SKEW_WARN_S = float(_env("CLOCK_SKEW_WARN_S", "5"))
DEVICE_OFFLINE_S = int(_env("DEVICE_OFFLINE_S", "90"))   # quá 90s không heartbeat -> offline

EMBEDDER = _env("EMBEDDER", "sface")              # sface | fake (chỉ dùng cho test tự động)
MODEL_VERSION = "sface-2021dec"
MIN_ENROLL_SAMPLES = int(_env("MIN_ENROLL_SAMPLES", "5"))
MAX_UPLOAD_MB = float(_env("MAX_UPLOAD_MB", "8"))

for sub in ("", "samples", "snapshots"):
    os.makedirs(os.path.join(DATA_DIR, sub), exist_ok=True)


def _secret():
    """SECRET_KEY lấy từ .env; không có thì tự sinh một lần và lưu trong DATA_DIR."""
    v = _env("SECRET_KEY")
    if v:
        return v
    p = os.path.join(DATA_DIR, "secret.key")
    if not os.path.exists(p):
        import secrets
        with open(p, "w") as f:
            f.write(secrets.token_hex(32))
    return open(p).read().strip()


SECRET_KEY = _secret()
