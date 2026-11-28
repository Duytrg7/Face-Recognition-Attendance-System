import { useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../App.jsx";
import { Badge, Confirm, Field, Loading, Modal, PageHead, useLoad, useToast } from "../components/ui.jsx";

export default function Users() {
  const { user: me } = useAuth();
  const toast = useToast();
  const { data, error, loading, reload } = useLoad(() => api("/api/users"));
  const emps = useLoad(() => api("/api/employees"));
  const [form, setForm] = useState(null);
  const [del, setDel] = useState(null);

  const save = async (e) => {
    e.preventDefault();
    const body = { ...form, employee_id: form.employee_id ? Number(form.employee_id) : null, password: form.password || null };
    try {
      if (form.id) await api(`/api/users/${form.id}`, { method: "PUT", body });
      else await api("/api/users", { method: "POST", body });
      toast("Đã lưu tài khoản", "ok");
      setForm(null);
      reload();
    } catch (ex) {
      toast(ex.message, "danger");
    }
  };
  const remove = async () => {
    try {
      await api(`/api/users/${del.id}`, { method: "DELETE" });
      reload();
    } catch (ex) {
      toast(ex.message, "danger");
    }
    setDel(null);
  };

  return (
    <>
      <PageHead title="Tài khoản" sub="Quản trị viên xem và quản lý mọi thứ; nhân viên chỉ xem chấm công của chính mình">
        <button className="btn btn-primary" onClick={() => setForm({ username: "", password: "", role: "employee", employee_id: "", active: true })}>+ Thêm tài khoản</button>
      </PageHead>
      <Loading error={error} loading={loading && !data} />
      {data && (
        <section className="card">
          <table className="table">
            <thead><tr><th>Tên đăng nhập</th><th>Vai trò</th><th>Nhân viên</th><th>Trạng thái</th><th>Tạo lúc</th><th /></tr></thead>
            <tbody>
              {data.map((u) => (
                <tr key={u.id}>
                  <td className="mono">{u.username}</td>
                  <td>{u.role === "admin" ? <Badge kind="info">Quản trị</Badge> : <Badge>Nhân viên</Badge>}</td>
                  <td>{u.employee_name || <span className="muted">—</span>}</td>
                  <td>{u.active ? <Badge kind="ok">Hoạt động</Badge> : <Badge kind="danger">Đã khoá</Badge>}</td>
                  <td className="mono small">{u.created_at}</td>
                  <td className="right nowrap">
                    <button className="btn btn-sm" onClick={() => setForm({ ...u, password: "", employee_id: u.employee_id || "" })}>Sửa</button>
                    {u.id !== me.id && <button className="btn btn-sm btn-ghost-danger" onClick={() => setDel(u)}>Xoá</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {form && (
        <Modal title={form.id ? `Sửa ${form.username}` : "Thêm tài khoản"} onClose={() => setForm(null)}>
          <form className="form" onSubmit={save}>
            <Field label="Tên đăng nhập">
              <input value={form.username} disabled={!!form.id} onChange={(e) => setForm({ ...form, username: e.target.value })} required minLength={3} />
            </Field>
            <Field label={form.id ? "Mật khẩu mới (để trống nếu không đổi)" : "Mật khẩu"} hint="Ít nhất 6 ký tự">
              <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required={!form.id} />
            </Field>
            <Field label="Vai trò">
              <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                <option value="employee">Nhân viên</option>
                <option value="admin">Quản trị viên</option>
              </select>
            </Field>
            <Field label="Gắn với nhân viên" hint={form.role === "employee" ? "Bắt buộc với tài khoản nhân viên" : "Tuỳ chọn"}>
              <select value={form.employee_id} onChange={(e) => setForm({ ...form, employee_id: e.target.value })}>
                <option value="">—</option>
                {(emps.data || []).map((e) => <option key={e.id} value={e.id}>{e.code} – {e.full_name}</option>)}
              </select>
            </Field>
            <label className="check"><input type="checkbox" checked={form.active} onChange={(e) => setForm({ ...form, active: e.target.checked })} /> Cho phép đăng nhập</label>
            <div className="modal-foot"><button type="button" className="btn" onClick={() => setForm(null)}>Huỷ</button><button className="btn btn-primary">Lưu</button></div>
          </form>
        </Modal>
      )}
      {del && <Confirm danger yesText="Xoá" onNo={() => setDel(null)} onYes={remove} text={`Xoá tài khoản ${del.username}?`} />}
    </>
  );
}
