"""Tải YuNet + SFace (OpenCV Zoo) cho server. Chạy lúc build Docker; lỗi mạng không làm hỏng build
(server vẫn chạy, chỉ chức năng đăng ký khuôn mặt báo chưa sẵn sàng; có thể chép tay file .onnx vào server_data/models)."""
import os
import sys
import urllib.request

BASE = "https://github.com/opencv/opencv_zoo/raw/main/models"
FILES = {"face_detection_yunet_2023mar.onnx": f"{BASE}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
         "face_recognition_sface_2021dec.onnx": f"{BASE}/face_recognition_sface/face_recognition_sface_2021dec.onnx"}
out = sys.argv[1] if len(sys.argv) > 1 else "models"
os.makedirs(out, exist_ok=True)
for name, url in FILES.items():
    p = os.path.join(out, name)
    if os.path.exists(p) and os.path.getsize(p) > 100_000:
        print("có sẵn", name)
        continue
    try:
        urllib.request.urlretrieve(url, p)
        size = os.path.getsize(p)
        if size < 100_000:          # nhận về trang lỗi / con trỏ LFS thay vì mô hình
            os.remove(p)
            raise RuntimeError(f"file tải về chỉ {size} byte")
        print("đã tải", name, size)
    except Exception as e:  # noqa: BLE001
        print(f"[!] không tải được {name}: {e}")
