import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Badge, Confirm, Empty, Field, Loading, Modal, PageHead, useLoad, useToast } from "../components/ui.jsx";

function TokenBox({ dev, onClose }) {
  const toast = useToast();
  return (
    <Modal title={`Token của thiết bị ${dev.id}`} onClose={onClose}>
      <p>Token chỉ hiện <b>một lần</b>. Chép vào <code>edge/config.yaml</code> trên Pi:</p>
      <pre className="code">{`server:\n  url: "http://<IP-server>:8000"\n  device_token: "${dev.token}"`}</pre>
      <div className="modal-foot">
        <button className="btn btn-primary" onClick={() => { navigator.clipboard.writeText(dev.token); toast("Đã chép token", "ok"); }}>Chép token</button>
      </div>
    </Modal>
  );
}

export default function Devices() {
  const toast = useToast();
  const { data, error, loading, reload } = useLoad(() => api("/api/devices"));
  const [form, setForm] = useState(null);
  const [token, setToken] = useState(null);
  const [del, setDel] = useState(null);
  useEffect(() => {
    const t = setInterval(reload, 10000);
    return () => clearInterval(t);
  }, [reload]);

  const create = async (e) => {
    e.preventDefault();
    try {
      setToken(await api("/api/devices", { method: "POST", body: form }));
      setForm(null);
      reload();
    } catch (ex) {
      toast(ex.message, "danger");
    }
  };
  const rotate = async (d) => {
    setToken(await api(`/api/devices/${d.id}/rotate-token`, { method: "POST" }));
  };
  const remove = async () => {
    await api(`/api/devices/${del.id}`, { method: "DELETE" });
    setDel(null);
    reload();
  };

  return (
    <>
      <PageHead title="Thiết bị" sub="Trạng thái các điểm chấm công (heartbeat mỗi 30 giây, tự cập nhật)">
        <button className="btn btn-primary" onClick={() => setForm({ id: "", name: "" })}>+ Thêm thiết bị</button>
      </PageHead>
      <Loading error={error} loading={loading && !data} />
      {data && (data.length === 0 ? <section className="card"><Empty>Chưa có thiết bị.</Empty></section> : (
        <div className="dev-grid">
          {data.map((d) => {
            const s = d.status || {};
            return (
              <article key={d.id} className="card dev-card">
                <div className="row-between">
                  <div><b>{d.name}</b> <span className="muted mono">{d.id}</span></div>
                  {d.online ? <Badge kind="ok">● Trực tuyến</Badge> : <Badge kind="danger">○ Mất kết nối</Badge>}
                </div>
                <dl className="kv">
                  <dt>Lần cuối liên lạc</dt><dd>{d.last_seen || "chưa bao giờ"}{d.last_seen_age_s != null && ` (${Math.round(d.last_seen_age_s)}s trước)`}</dd>
                  <dt>Lệch giờ</dt><dd>{d.clock_skew_s != null ? `${d.clock_skew_s.toFixed(2)}s` : "—"} {d.skew_warn && <Badge kind="warn">lệch quá ngưỡng</Badge>}</dd>
                  <dt>Đồng bộ NTP</dt><dd>{s.time_synced === true ? "Có" : s.time_synced === false ? <Badge kind="warn">Chưa</Badge> : "—"}</dd>
                  <dt>Camera / suy luận</dt><dd>{s.camera_fps ?? "—"} FPS · {s.inference_per_s ?? "—"} khung/s</dd>
                  <dt>Nhiệt độ CPU</dt><dd>{s.temp_c != null ? `${s.temp_c.toFixed(1)}°C` : "—"}</dd>
                  <dt>Sự kiện chờ gửi</dt><dd>{s.outbox_pending ?? "—"}</dd>
                  <dt>Mẫu trong gallery</dt><dd>{s.gallery ?? "—"} ({s.model_version || "—"})</dd>
                  <dt>Phiên bản · chạy được</dt><dd>{s.app_version || "—"} · {s.uptime_s != null ? `${Math.round(s.uptime_s / 60)} phút` : "—"}</dd>
                </dl>
                <div className="row">
                  <button className="btn btn-sm" onClick={() => rotate(d)}>Cấp token mới</button>
                  <button className="btn btn-sm btn-ghost-danger" onClick={() => setDel(d)}>Xoá</button>
                </div>
              </article>
            );
          })}
        </div>
      ))}
      {form && (
        <Modal title="Thêm thiết bị" onClose={() => setForm(null)}>
          <form className="form" onSubmit={create}>
            <Field label="Mã thiết bị" hint="Trùng device.id trong edge/config.yaml, ví dụ pi-02">
              <input value={form.id} onChange={(e) => setForm({ ...form, id: e.target.value })} pattern="[A-Za-z0-9_.\-]+" required />
            </Field>
            <Field label="Tên / vị trí"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
            <div className="modal-foot"><button type="button" className="btn" onClick={() => setForm(null)}>Huỷ</button><button className="btn btn-primary">Tạo</button></div>
          </form>
        </Modal>
      )}
      {token && <TokenBox dev={token} onClose={() => setToken(null)} />}
      {del && <Confirm danger yesText="Xoá" onNo={() => setDel(null)} onYes={remove} text={`Xoá thiết bị ${del.id}? Thiết bị sẽ không gửi được dữ liệu nữa.`} />}
    </>
  );
}
