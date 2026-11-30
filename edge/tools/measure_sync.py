"""Đo đồng bộ Pi -> server cho báo cáo M3 (chạy trên Pi, sau khi đã chấm công các lượt cần đo).

  python tools/measure_sync.py --since 15:00                       # độ trễ đồng bộ từ 15:00 hôm nay
  python tools/measure_sync.py --since 15:00 --compare --user admin  # + đối chiếu từng sự kiện với server
  python tools/measure_sync.py --since 15:00 --restart 15:21:30      # + thời gian gửi bù sau khi bật lại server

Độ trễ đồng bộ = lúc server xác nhận đã lưu (sent_at) - lúc Pi quyết định chấm công (created_at), cùng đồng hồ Pi.
Sự kiện nằm chờ do mất kết nối (độ trễ > 30s) được tách riêng thành "gửi bù".
Kết quả ghi thêm vào logs/sync_measure.json.
"""
import argparse
import getpass
import json
import os
import statistics as st
import sys
from datetime import datetime, timedelta, timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from attendance import config as config_mod  # noqa: E402
from attendance.db import DB  # noqa: E402

LOCAL = timezone(timedelta(hours=7))


def parse_local(s, day):
    """'15:00' hoặc '15:00:30' (giờ VN, hôm nay) hoặc '2026-11-30 15:00' -> datetime UTC."""
    s = s.strip()
    if len(s) <= 8:
        s = f"{day} {s}"
    dt = datetime.fromisoformat(s)
    return (dt.replace(tzinfo=LOCAL) if dt.tzinfo is None else dt).astimezone(timezone.utc)


def p(dt):
    return datetime.fromisoformat(dt.replace("Z", "+00:00"))


def fmt(x):
    return f"{x:.2f}s"


def stats(xs):
    if not xs:
        return "không có"
    xs = sorted(xs)
    p95 = xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]
    return (f"n={len(xs)}  TB={fmt(st.mean(xs))}  trung vị={fmt(st.median(xs))}  p95={fmt(p95)}  "
            f"min={fmt(xs[0])}  max={fmt(xs[-1])}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True, help="giờ bắt đầu đo, vd 15:00")
    ap.add_argument("--until", help="giờ kết thúc (mặc định: bây giờ)")
    ap.add_argument("--restart", help="giờ bật lại server (docker compose start) để tính thời gian gửi bù")
    ap.add_argument("--compare", action="store_true", help="đối chiếu từng event_uuid với server")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--config")
    a = ap.parse_args()
    cfg = config_mod.load(a.config)
    today = datetime.now(LOCAL).date().isoformat()
    t0 = parse_local(a.since, today)
    t1 = parse_local(a.until, today) if a.until else datetime.now(timezone.utc)
    db = DB(cfg["paths"]["db"])
    rows = db.con.execute("SELECT event_uuid, kind, status, attempts, created_at, sent_at, last_error FROM outbox "
                          "WHERE created_at >= ? AND created_at <= ? ORDER BY created_at",
                          (t0.strftime("%Y-%m-%dT%H:%M:%S"), t1.strftime("%Y-%m-%dT%H:%M:%S.999Z"))).fetchall()
    print(f"Khoảng đo: {t0.astimezone(LOCAL):%H:%M:%S} -> {t1.astimezone(LOCAL):%H:%M:%S}, {len(rows)} sự kiện trên Pi")
    by = {}
    for r in rows:
        by.setdefault((r[1], r[2]), 0)
        by[(r[1], r[2])] += 1
    for (k, s), n in sorted(by.items()):
        print(f"  {k:10} {s:8} {n}")

    lat, backlog = [], []
    for ev, kind, status, attempts, created, sent, err in rows:
        if status != "sent" or not sent:
            continue
        d = (p(sent) - p(created)).total_seconds()
        (backlog if d > 30 else lat).append((d, ev, kind, created, sent, attempts))
    print("\n1) Độ trễ đồng bộ khi có mạng (Pi quyết định -> server xác nhận đã lưu):")
    print("   ", stats([x[0] for x in lat]))
    out = {"since": a.since, "until": a.until, "events": len(rows),
           "online_latency_s": [round(x[0], 3) for x in lat]}
    if backlog:
        print(f"\n2) Gửi bù sau mất kết nối: {len(backlog)} sự kiện, thời gian nằm chờ {stats([x[0] for x in backlog])}")
        first_c = min(p(x[3]) for x in backlog)
        last_s = max(p(x[4]) for x in backlog)
        print(f"   chấm công lúc mất kết nối: {first_c.astimezone(LOCAL):%H:%M:%S} … "
              f"gửi xong lúc {last_s.astimezone(LOCAL):%H:%M:%S}; số lần thử tối đa {max(x[5] for x in backlog)}")
        out.update(backlog=len(backlog), backlog_wait_s=[round(x[0], 1) for x in backlog],
                   backlog_last_sent=last_s.isoformat())
        if a.restart:
            rs = parse_local(a.restart, today)
            rec = (last_s - rs).total_seconds()
            print(f"   bật lại server lúc {rs.astimezone(LOCAL):%H:%M:%S} -> gửi bù xong sau {fmt(rec)}")
            out["recovery_s"] = round(rec, 1)
    pend = [r for r in rows if r[2] != "sent"]
    if pend:
        print(f"\n!  {len(pend)} sự kiện CHƯA gửi xong:")
        for r in pend[:10]:
            print(f"   {r[1]} {r[2]} lần thử {r[3]} – {r[6]}")

    if a.compare:
        url = cfg["server"]["url"].rstrip("/")
        s = requests.Session()
        r = s.post(f"{url}/auth/login", json={"username": a.user, "password": getpass.getpass("Mật khẩu web: ")},
                   timeout=10)
        if r.status_code != 200:
            sys.exit(f"Đăng nhập thất bại: {r.text}")
        d0 = (t0.astimezone(LOCAL) - timedelta(hours=4)).date().isoformat()
        d1 = (t1.astimezone(LOCAL) - timedelta(hours=4)).date().isoformat()
        srv_att = s.get(f"{url}/api/attendance", params={"date_from": d0, "date_to": d1, "include_deleted": True,
                                                         "limit": 5000}, timeout=20).json()
        srv_sp = s.get(f"{url}/api/spoof-events", params={"date_from": d0, "date_to": d1}, timeout=20).json()
        srv = [x["event_uuid"] for x in srv_att] + [x["event_uuid"] for x in srv_sp]
        pi = {r[0] for r in rows}
        found = [u for u in srv if u in pi]
        missing = pi - set(srv)
        dup = len(found) - len(set(found))
        print(f"\n3) Đối chiếu với server: Pi {len(pi)} sự kiện · có trên server {len(set(found))} · "
              f"thiếu {len(missing)} · trùng {dup}")
        for u in list(missing)[:10]:
            print("   thiếu:", u)
        out.update(compare={"pi": len(pi), "on_server": len(set(found)), "missing": len(missing), "duplicates": dup})

    os.makedirs(cfg["paths"]["logs"], exist_ok=True)
    path = os.path.join(cfg["paths"]["logs"], "sync_measure.json")
    allres = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else []
    allres.append(out)
    json.dump(allres, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\nĐã lưu {path}")


if __name__ == "__main__":
    main()