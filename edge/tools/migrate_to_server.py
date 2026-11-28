"""Chuyển nhân viên đã đăng ký bằng CLI ở M2 lên server (chạy MỘT lần trên Pi).

Với mỗi nhân viên trong CSDL cục bộ: tạo nhân viên trên server (nếu chưa có) rồi tải các ảnh crop trong
data/enroll/<mã>/ lên như "ảnh tải lên"; server tự phát hiện mặt và tính embedding SFace. Sau đó Sync Agent kéo
embedding do server tính về Pi -> từ đây server là nguồn dữ liệu chuẩn.

  python tools/migrate_to_server.py --user admin          # hỏi mật khẩu
  python tools/migrate_to_server.py --user admin --only NV001
"""
import argparse
import getpass
import glob
import os
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from attendance import config as config_mod  # noqa: E402
from attendance.db import DB  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password")
    ap.add_argument("--only", help="chỉ chuyển một mã nhân viên")
    ap.add_argument("--config")
    a = ap.parse_args()
    cfg = config_mod.load(a.config)
    url = cfg["server"]["url"].rstrip("/")
    s = requests.Session()
    r = s.post(f"{url}/auth/login", json={"username": a.user, "password": a.password or getpass.getpass("Mật khẩu: ")},
               timeout=10)
    if r.status_code != 200:
        sys.exit(f"Đăng nhập thất bại: {r.text}")
    server_emps = {e["code"]: e for e in s.get(f"{url}/api/employees", timeout=10).json()}
    db = DB(cfg["paths"]["db"])
    for _, code, name, *_ in db.employees():
        if a.only and code != a.only:
            continue
        e = server_emps.get(code)
        if e is None:
            r = s.post(f"{url}/api/employees", json={"code": code, "full_name": name}, timeout=10)
            r.raise_for_status()
            e = r.json()
            print(f"+ tạo {code} – {name} trên server (id {e['id']})")
        else:
            print(f"= {code} đã có trên server (id {e['id']}, {e['samples']} mẫu)")
        files = sorted(glob.glob(os.path.join(cfg["paths"]["enroll_images"], code, "*.jpg")))
        if not files:
            print(f"  ! không có ảnh trong data/enroll/{code}/ – hãy đăng ký lại từ web")
            continue
        handles = [("files", (os.path.basename(f), open(f, "rb"), "image/jpeg")) for f in files]
        try:
            r = s.post(f"{url}/api/employees/{e['id']}/photos", files=handles, timeout=60)
        finally:
            for _, (_, fh, _) in handles:
                fh.close()
        if r.status_code != 200:
            print(f"  ! lỗi {r.status_code}: {r.text[:200]}")
            continue
        out = r.json()
        print(f"  tải {len(files)} ảnh -> {out['added']} mẫu hợp lệ")
        for x in out["results"]:
            if not x["ok"]:
                print(f"    bỏ {x['file']}: {x['reason']}")
    print("\nXong. Sync Agent sẽ kéo embedding mới về trong ≤ 15 giây (xem log '[sync] áp ... thay đổi').")


if __name__ == "__main__":
    main()
