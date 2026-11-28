import { useState } from "react";
import { api, daysAgo, qs, todayVN } from "../api.js";
import { Badge, Empty, Field, Loading, Modal, PageHead, useLoad, useToast } from "../components/ui.jsx";

export default function Spoof() {
  const toast = useToast();
  const [flt, setFlt] = useState({ date_from: daysAgo(29), date_to: todayVN(), only_unack: false });
  const { data, error, loading, reload } = useLoad(() => api(`/api/spoof-events?${qs(flt)}`), [JSON.stringify(flt)]);
  const [view, setView] = useState(null);
  const ack = async (id) => {
    await api(`/api/spoof-events/${id}/ack`, { method: "POST" });
    reload();
  };
  const ackAll = async () => {
    const r = await api("/api/spoof-events/ack-all", { method: "POST" });
    toast(`Đã đánh dấu ${r.acknowledged} sự kiện`, "ok");
    reload();
  };
  return (
    <>
      <PageHead title="Nhật ký giả mạo" sub="Các lần thiết bị phát hiện ảnh, màn hình hoặc video thay cho mặt thật">
        <button className="btn" onClick={ackAll}>Đánh dấu tất cả đã xem</button>
      </PageHead>
      <section className="card filters">
        <Field label="Từ ngày"><input type="date" value={flt.date_from} onChange={(e) => setFlt({ ...flt, date_from: e.target.value })} /></Field>
        <Field label="Đến ngày"><input type="date" value={flt.date_to} onChange={(e) => setFlt({ ...flt, date_to: e.target.value })} /></Field>
        <label className="check"><input type="checkbox" checked={flt.only_unack} onChange={(e) => setFlt({ ...flt, only_unack: e.target.checked })} /> Chỉ hiện chưa xử lý</label>
      </section>
      <Loading error={error} loading={loading && !data} />
      {data && (data.length === 0 ? <section className="card"><Empty>Không có sự kiện giả mạo.</Empty></section> : (
        <div className="spoof-grid">
          {data.map((s) => (
            <article key={s.event_uuid} className={`spoof-card ${s.acknowledged ? "" : "unack"}`}>
              {s.has_snapshot ? (
                <button className="snap" onClick={() => setView(s)} aria-label="Xem ảnh">
                  <img src={`/api/spoof-events/${s.event_uuid}/snapshot`} alt="Ảnh lúc phát hiện" loading="lazy" />
                </button>
              ) : <div className="snap snap-none">Không có ảnh</div>}
              <div className="spoof-body">
                <div className="row-between">
                  <b className="mono">{s.time}</b>
                  {s.acknowledged ? <Badge>đã xem · {s.acknowledged_by}</Badge> : <Badge kind="danger">mới</Badge>}
                </div>
                <div className="small">Thiết bị <b>{s.device_id}</b> · liveness <span className="mono">{s.liveness_score != null ? s.liveness_score.toFixed(3) : "—"}</span></div>
                <div className="small">{s.suspected ? <>Nghi mạo danh: <b>{s.suspected.full_name}</b> ({s.suspected.code})</> : <span className="muted">Không xác định được người bị mạo danh</span>}</div>
                {!s.acknowledged && <button className="btn btn-sm" onClick={() => ack(s.event_uuid)}>Đánh dấu đã xem</button>}
              </div>
            </article>
          ))}
        </div>
      ))}
      {view && (
        <Modal title={`Giả mạo lúc ${view.time}`} onClose={() => setView(null)} wide>
          <img className="full-img" src={`/api/spoof-events/${view.event_uuid}/snapshot`} alt="Ảnh lúc phát hiện" />
        </Modal>
      )}
    </>
  );
}
