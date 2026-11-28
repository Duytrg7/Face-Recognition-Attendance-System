import { useState } from "react";
import { api, daysAgo, qs, todayVN, TYPE_VN } from "../api.js";
import { useAuth } from "../App.jsx";
import { Badge, Empty, Field, Loading, Modal, PageHead, useLoad, useToast } from "../components/ui.jsx";

function ManualForm({ employees, onClose, onSaved }) {
  const toast = useToast();
  const now = new Date(Date.now() + 7 * 3600e3).toISOString().slice(0, 16);
  const [f, setF] = useState({ employee_id: employees[0] ? employees[0].id : "", time: now, note: "" });
  const save = async (e) => {
    e.preventDefault();
    try {
      await api("/api/attendance/manual", { method: "POST", body: { ...f, employee_id: Number(f.employee_id) } });
      toast("Đã bổ sung bản ghi", "ok");
      onSaved();
    } catch (ex) {
      toast(ex.message, "danger");
    }
  };
  return (
    <Modal title="Bổ sung bản ghi chấm công" onClose={onClose}>
      <form className="form" onSubmit={save}>
        <Field label="Nhân viên">
          <select value={f.employee_id} onChange={(e) => setF({ ...f, employee_id: e.target.value })}>
            {employees.map((e) => <option key={e.id} value={e.id}>{e.code} – {e.full_name}</option>)}
          </select>
        </Field>
        <Field label="Thời gian (giờ Việt Nam)" hint="Loại Vào/Ra do server tự ghép theo thứ tự trong ngày">
          <input type="datetime-local" value={f.time} onChange={(e) => setF({ ...f, time: e.target.value })} required />
        </Field>
        <Field label="Lý do (bắt buộc, được lưu vết)">
          <input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} minLength={3} required
            placeholder="Ví dụ: Quên chấm công, xác nhận bởi trưởng phòng" />
        </Field>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Huỷ</button>
          <button className="btn btn-primary">Lưu</button>
        </div>
      </form>
    </Modal>
  );
}

function EditForm({ row, onClose, onSaved }) {
  const toast = useToast();
  const [time, setTime] = useState(row.time.replace(" ", "T").slice(0, 16));
  const [note, setNote] = useState("");
  const send = async (body) => {
    try {
      await api(`/api/attendance/${row.event_uuid}`, { method: "PUT", body: { ...body, note } });
      toast("Đã lưu thay đổi", "ok");
      onSaved();
    } catch (ex) {
      toast(ex.message, "danger");
    }
  };
  return (
    <Modal title={`Sửa bản ghi – ${row.employee_name}`} onClose={onClose}>
      <div className="form">
        <p className="muted small">Bản ghi gốc: {row.time} · {row.source === "device" ? `thiết bị ${row.device_id}` : "nhập tay"}</p>
        <Field label="Thời gian mới (giờ Việt Nam)">
          <input type="datetime-local" value={time} onChange={(e) => setTime(e.target.value)} />
        </Field>
        <Field label="Lý do (bắt buộc, được lưu vết)">
          <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Ví dụ: Thiết bị lệch giờ" />
        </Field>
        <div className="modal-foot">
          {row.deleted ? (
            <button className="btn" disabled={note.length < 3} onClick={() => send({ deleted: false })}>Khôi phục</button>
          ) : (
            <button className="btn btn-ghost-danger" disabled={note.length < 3} onClick={() => send({ deleted: true })}>Huỷ bản ghi</button>
          )}
          <span className="spacer" />
          <button className="btn" onClick={onClose}>Đóng</button>
          <button className="btn btn-primary" disabled={note.length < 3} onClick={() => send({ time })}>Lưu giờ mới</button>
        </div>
      </div>
    </Modal>
  );
}

export default function Attendance({ mine }) {
  const { user } = useAuth();
  const admin = user.role === "admin" && !mine;
  const [flt, setFlt] = useState({ date_from: daysAgo(6), date_to: todayVN(), employee_id: "", device_id: "", include_deleted: false });
  const { data, error, loading, reload } = useLoad(() => api(`/api/attendance?${qs(flt)}`), [JSON.stringify(flt)]);
  const emps = useLoad(() => (admin ? api("/api/employees") : Promise.resolve([])), [admin]);
  const devs = useLoad(() => (admin ? api("/api/devices") : Promise.resolve([])), [admin]);
  const [manual, setManual] = useState(false);
  const [edit, setEdit] = useState(null);
  const set = (k) => (e) => setFlt({ ...flt, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  return (
    <>
      <PageHead title={admin ? "Lịch sử chấm công" : "Chấm công của tôi"}
        sub={admin ? "Loại Vào/Ra chính thức do server ghép theo thời gian; khác với thiết bị tạm tính sẽ được đánh dấu"
          : user.employee_name}>
        {admin && (
          <>
            <a className="btn" href={`/api/attendance/export.xlsx?${qs({ ...flt, include_deleted: "" })}`}>Xuất Excel</a>
            <button className="btn btn-primary" onClick={() => setManual(true)}>+ Bổ sung bản ghi</button>
          </>
        )}
      </PageHead>
      <section className="card filters">
        <Field label="Từ ngày"><input type="date" value={flt.date_from} onChange={set("date_from")} /></Field>
        <Field label="Đến ngày"><input type="date" value={flt.date_to} onChange={set("date_to")} /></Field>
        {admin && (
          <>
            <Field label="Nhân viên">
              <select value={flt.employee_id} onChange={set("employee_id")}>
                <option value="">Tất cả</option>
                {(emps.data || []).map((e) => <option key={e.id} value={e.id}>{e.code} – {e.full_name}</option>)}
              </select>
            </Field>
            <Field label="Thiết bị">
              <select value={flt.device_id} onChange={set("device_id")}>
                <option value="">Tất cả</option>
                {(devs.data || []).map((d) => <option key={d.id} value={d.id}>{d.id}</option>)}
              </select>
            </Field>
            <label className="check"><input type="checkbox" checked={flt.include_deleted} onChange={set("include_deleted")} /> Hiện bản ghi đã huỷ</label>
          </>
        )}
      </section>
      <Loading error={error} loading={loading && !data} />
      {data && (
        <section className="card">
          <div className="card-head"><span className="muted">{data.length} bản ghi</span></div>
          {data.length === 0 ? <Empty>Không có bản ghi trong khoảng thời gian này.</Empty> : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Thời gian</th>{admin && <th>Nhân viên</th>}<th>Loại</th><th>Nguồn</th>
                    {admin && <th title="Điểm liveness / độ giống cosine">Liveness · Độ giống</th>}
                    <th>Ghi chú</th>{admin && <th />}
                  </tr>
                </thead>
                <tbody>
                  {data.map((a) => (
                    <tr key={a.event_uuid} className={a.deleted ? "row-deleted" : ""}>
                      <td className="mono nowrap">{a.time}</td>
                      {admin && <td>{a.employee_name} <span className="muted">{a.employee_code}</span></td>}
                      <td className="nowrap">
                        <Badge kind={a.type_final === "in" ? "ok" : "info"}>{TYPE_VN[a.type_final] || "—"}</Badge>
                        {admin && a.mismatch && <Badge kind="warn" title={`Thiết bị tạm tính: ${TYPE_VN[a.type_provisional]}`}>đã ghép lại</Badge>}
                        {admin && a.time_synced === false && <Badge kind="warn" title="Thiết bị chưa đồng bộ giờ khi ghi">giờ chưa đồng bộ</Badge>}
                      </td>
                      <td>{a.source === "device" ? a.device_id : <Badge>nhập tay · {a.edited_by}</Badge>}</td>
                      {admin && (
                        <td className="mono small">
                          {a.liveness_score != null ? a.liveness_score.toFixed(2) : "—"} · {a.match_score != null ? a.match_score.toFixed(2) : "—"}
                        </td>
                      )}
                      <td className="small">{a.note}{a.edited_by && a.source === "device" ? <span className="muted"> (sửa bởi {a.edited_by})</span> : ""}</td>
                      {admin && <td className="right"><button className="btn btn-sm" onClick={() => setEdit(a)}>Sửa</button></td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
      {manual && emps.data && <ManualForm employees={emps.data} onClose={() => setManual(false)} onSaved={() => { setManual(false); reload(); }} />}
      {edit && <EditForm row={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload(); }} />}
    </>
  );
}
