import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Badge, Confirm, Empty, Field, Loading, Modal, PageHead, useLoad, useToast } from "../components/ui.jsx";

const REQ_VN = {
  pending: ["Chờ thiết bị nhận", "warn"],
  capturing: ["Đang chụp tại thiết bị", "info"],
  done: ["Hoàn tất", "ok"],
  failed: ["Thất bại", "danger"],
  cancelled: ["Đã huỷ", "neutral"],
};

function EmployeeForm({ initial, onClose, onSaved }) {
  const toast = useToast();
  const [f, setF] = useState(initial || { code: "", full_name: "", department: "", active: true });
  const [busy, setBusy] = useState(false);
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const body = { ...f, department: f.department || null };
      const r = initial
        ? await api(`/api/employees/${initial.id}`, { method: "PUT", body })
        : await api("/api/employees", { method: "POST", body });
      toast(initial ? "Đã cập nhật nhân viên" : `Đã thêm ${r.code}`, "ok");
      onSaved(r);
    } catch (ex) {
      toast(ex.message, "danger");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={initial ? `Sửa ${initial.code}` : "Thêm nhân viên"} onClose={onClose}>
      <form onSubmit={save} className="form">
        <Field label="Mã nhân viên" hint="Ví dụ NV003 – tự chuyển sang chữ in hoa">
          <input value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} required maxLength={32} />
        </Field>
        <Field label="Họ tên">
          <input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} required />
        </Field>
        <Field label="Phòng ban (tuỳ chọn)">
          <input value={f.department || ""} onChange={(e) => setF({ ...f, department: e.target.value })} />
        </Field>
        <label className="check">
          <input type="checkbox" checked={f.active} onChange={(e) => setF({ ...f, active: e.target.checked })} />
          Đang làm việc (bỏ chọn để tạm ngừng nhận diện)
        </label>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Huỷ</button>
          <button className="btn btn-primary" disabled={busy}>Lưu</button>
        </div>
      </form>
    </Modal>
  );
}

function FacePanel({ emp, onClose, onChanged }) {
  const toast = useToast();
  const samples = useLoad(() => api(`/api/employees/${emp.id}/samples`), [emp.id]);
  const reqs = useLoad(() => api(`/api/enroll-requests?employee_id=${emp.id}`), [emp.id]);
  const devices = useLoad(() => api("/api/devices"));
  const [device, setDevice] = useState("");
  const [upload, setUpload] = useState(null);
  const [busy, setBusy] = useState(false);
  const active = (reqs.data || []).find((r) => r.status === "pending" || r.status === "capturing");

  useEffect(() => {
    if (!device && devices.data && devices.data.length) setDevice(devices.data[0].id);
  }, [devices.data, device]);

  // Đang có yêu cầu chụp -> hỏi lại trạng thái mỗi 2 giây
  useEffect(() => {
    if (!active) return;
    const t = setInterval(async () => {
      const list = await api(`/api/enroll-requests?employee_id=${emp.id}`).catch(() => null);
      if (!list) return;
      reqs.setData(list);
      const r = list.find((x) => x.id === active.id);
      if (r && r.status === "done") {
        toast(`Đăng ký khuôn mặt ${emp.code} hoàn tất: ${r.message}`, "ok", 8000);
        samples.reload();
        onChanged();
      } else if (r && r.status === "failed") toast(`Đăng ký thất bại: ${r.message}`, "danger", 8000);
    }, 2000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active && active.id]);

  const request = async () => {
    setBusy(true);
    try {
      await api(`/api/employees/${emp.id}/enroll-requests`, { method: "POST", body: { device_id: device } });
      toast("Đã gửi yêu cầu. Mời nhân viên đứng trước thiết bị và làm theo hướng dẫn trên màn hình.", "info", 7000);
      reqs.reload();
    } catch (ex) {
      toast(ex.message, "danger");
    } finally {
      setBusy(false);
    }
  };
  const cancel = async (id) => {
    await api(`/api/enroll-requests/${id}/cancel`, { method: "POST" });
    reqs.reload();
  };
  const sendPhotos = async (files) => {
    if (!files.length) return;
    const form = new FormData();
    [...files].forEach((f) => form.append("files", f));
    setBusy(true);
    try {
      const r = await api(`/api/employees/${emp.id}/photos`, { method: "POST", form });
      setUpload(r);
      toast(`Đã thêm ${r.added}/${files.length} ảnh`, r.added ? "ok" : "warn");
      samples.reload();
      onChanged();
    } catch (ex) {
      toast(ex.message, "danger");
    } finally {
      setBusy(false);
    }
  };
  const delSample = async (id) => {
    await api(`/api/samples/${id}`, { method: "DELETE" });
    samples.reload();
    onChanged();
  };

  return (
    <Modal title={`Khuôn mặt – ${emp.full_name} (${emp.code})`} onClose={onClose} wide>
      <div className="grid2">
        <section className="subcard">
          <h4>Chụp tại thiết bị <Badge kind="ok">khuyến nghị</Badge></h4>
          <p className="muted small">Kiosk chuyển sang chế độ đăng ký, chụp 8 tư thế, kiểm tra chất lượng và liveness.
            Ảnh cùng camera với lúc chấm công nên nhận diện chính xác nhất.</p>
          {devices.data && devices.data.length === 0 && <div className="alert alert-warn">Chưa có thiết bị nào.</div>}
          <div className="row">
            <select value={device} onChange={(e) => setDevice(e.target.value)} disabled={!!active}>
              {(devices.data || []).map((d) => (
                <option key={d.id} value={d.id}>{d.name} ({d.id}){d.online ? "" : " – mất kết nối"}</option>
              ))}
            </select>
            <button className="btn btn-primary" disabled={busy || !device || !!active} onClick={request}>Gửi yêu cầu chụp</button>
          </div>
          {active && (
            <div className="alert alert-info">
              <b>{REQ_VN[active.status][0]}</b> trên {active.device_id}…
              <button className="link-btn" onClick={() => cancel(active.id)}>Huỷ</button>
            </div>
          )}
        </section>
        <section className="subcard">
          <h4>Tải ảnh lên</h4>
          <p className="muted small">Ảnh chân dung rõ mặt, mỗi ảnh một người (JPEG/PNG). Server tự tìm khuôn mặt lớn nhất.
            Không kiểm tra liveness, nên chỉ dùng ảnh do quản trị viên tự chụp.</p>
          <input type="file" accept="image/*" multiple disabled={busy} onChange={(e) => sendPhotos(e.target.files)} />
          {upload && (
            <ul className="small result-list">
              {upload.results.map((r) => (
                <li key={r.file} className={r.ok ? "ok" : "bad"}>{r.ok ? "✓" : "✗"} {r.file}: {r.reason}</li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <h4 className="mt">Mẫu đã lưu ({(samples.data || []).length})</h4>
      <Loading error={samples.error} loading={samples.loading && !samples.data} />
      {samples.data && samples.data.length === 0 && <Empty>Chưa có mẫu khuôn mặt – nhân viên này chưa được nhận diện.</Empty>}
      <div className="samples">
        {(samples.data || []).map((s) => (
          <figure key={s.id}>
            <img src={`/api/samples/${s.id}/image`} alt={s.pose || "mẫu"} loading="lazy" />
            <figcaption>
              <span title={s.pose}>{s.source === "device" ? s.pose : "Ảnh tải lên"}</span>
              <button className="icon-btn small" onClick={() => delSample(s.id)} title="Xoá mẫu">×</button>
            </figcaption>
          </figure>
        ))}
      </div>

      <h4 className="mt">Lịch sử yêu cầu đăng ký</h4>
      {(reqs.data || []).length === 0 ? <Empty>Chưa có.</Empty> : (
        <table className="table small">
          <thead><tr><th>#</th><th>Thời gian</th><th>Thiết bị</th><th>Trạng thái</th><th>Kết quả</th></tr></thead>
          <tbody>
            {reqs.data.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td className="mono">{r.created_at}</td><td>{r.device_id}</td>
                <td><Badge kind={REQ_VN[r.status][1]}>{REQ_VN[r.status][0]}</Badge></td>
                <td>{r.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Modal>
  );
}

export default function Employees() {
  const { data, error, loading, reload } = useLoad(() => api("/api/employees"));
  const toast = useToast();
  const [edit, setEdit] = useState(null);
  const [face, setFace] = useState(null);
  const [del, setDel] = useState(null);
  const [q, setQ] = useState("");
  const rows = (data || []).filter((e) => `${e.code} ${e.full_name} ${e.department || ""}`.toLowerCase().includes(q.toLowerCase()));

  const remove = async () => {
    try {
      await api(`/api/employees/${del.id}`, { method: "DELETE" });
      toast(`Đã xoá ${del.code}. Thiết bị sẽ ngừng nhận diện người này sau lần đồng bộ kế tiếp.`, "ok");
      reload();
    } catch (ex) {
      toast(ex.message, "danger");
    }
    setDel(null);
  };

  return (
    <>
      <PageHead title="Nhân viên" sub="Thêm, sửa, xoá nhân viên và đăng ký khuôn mặt">
        <input className="search" placeholder="Tìm theo mã, tên…" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn btn-primary" onClick={() => setEdit({})}>+ Thêm nhân viên</button>
      </PageHead>
      <Loading error={error} loading={loading && !data} />
      {data && (
        <section className="card">
          {rows.length === 0 ? <Empty>Chưa có nhân viên.</Empty> : (
            <table className="table">
              <thead>
                <tr><th>Mã</th><th>Họ tên</th><th>Phòng ban</th><th>Khuôn mặt</th><th>Trạng thái</th><th className="right">Thao tác</th></tr>
              </thead>
              <tbody>
                {rows.map((e) => (
                  <tr key={e.id}>
                    <td className="mono">{e.code}</td>
                    <td>{e.full_name}</td>
                    <td>{e.department || <span className="muted">—</span>}</td>
                    <td>
                      {e.samples ? (
                        <Badge kind="ok" title={`${e.samples_device} chụp tại thiết bị, ${e.samples_upload} tải lên`}>{e.samples} mẫu</Badge>
                      ) : <Badge kind="warn">Chưa đăng ký</Badge>}
                    </td>
                    <td>{e.active ? <Badge kind="ok">Đang làm</Badge> : <Badge>Tạm ngừng</Badge>}</td>
                    <td className="right nowrap">
                      <button className="btn btn-sm btn-primary" onClick={() => setFace(e)}>Khuôn mặt</button>
                      <button className="btn btn-sm" onClick={() => setEdit(e)}>Sửa</button>
                      <button className="btn btn-sm btn-ghost-danger" onClick={() => setDel(e)}>Xoá</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
      {edit && (
        <EmployeeForm initial={edit.id ? edit : null} onClose={() => setEdit(null)}
          onSaved={() => { setEdit(null); reload(); }} />
      )}
      {face && <FacePanel emp={face} onClose={() => setFace(null)} onChanged={reload} />}
      {del && (
        <Confirm danger yesText="Xoá" onNo={() => setDel(null)} onYes={remove}
          text={`Xoá ${del.full_name} (${del.code})? Lịch sử chấm công vẫn được giữ, tài khoản web gắn với người này bị khoá.`} />
      )}
    </>
  );
}
