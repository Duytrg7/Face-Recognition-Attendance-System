import { useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../App.jsx";
import { Field, PageHead, useToast } from "../components/ui.jsx";

export default function Account() {
  const { user } = useAuth();
  const toast = useToast();
  const [f, setF] = useState({ old_password: "", new_password: "", again: "" });
  const save = async (e) => {
    e.preventDefault();
    if (f.new_password !== f.again) return toast("Hai lần nhập mật khẩu mới không khớp", "danger");
    try {
      await api("/auth/change-password", { method: "POST", body: { old_password: f.old_password, new_password: f.new_password } });
      toast("Đã đổi mật khẩu", "ok");
      setF({ old_password: "", new_password: "", again: "" });
    } catch (ex) {
      toast(ex.message, "danger");
    }
  };
  return (
    <>
      <PageHead title="Tài khoản của tôi" sub={`${user.username} · ${user.role === "admin" ? "Quản trị viên" : "Nhân viên"}`} />
      <section className="card narrow">
        <h2>Đổi mật khẩu</h2>
        <form className="form" onSubmit={save}>
          <Field label="Mật khẩu hiện tại"><input type="password" value={f.old_password} onChange={(e) => setF({ ...f, old_password: e.target.value })} required /></Field>
          <Field label="Mật khẩu mới" hint="Ít nhất 6 ký tự"><input type="password" value={f.new_password} onChange={(e) => setF({ ...f, new_password: e.target.value })} required minLength={6} /></Field>
          <Field label="Nhập lại mật khẩu mới"><input type="password" value={f.again} onChange={(e) => setF({ ...f, again: e.target.value })} required /></Field>
          <div><button className="btn btn-primary">Đổi mật khẩu</button></div>
        </form>
      </section>
    </>
  );
}
