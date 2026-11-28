import { useState } from "react";
import { api } from "../api.js";

export default function Login({ onLogin }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      onLogin(await api("/auth/login", { method: "POST", body: { username: u, password: p } }));
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login-wrap">
      <form className="login-card" onSubmit={submit}>
        <img src="/favicon.svg" alt="" width="44" height="44" />
        <h1>Chấm công khuôn mặt</h1>
        <p className="muted">Đăng nhập để quản lý nhân viên và xem lịch sử chấm công</p>
        <label className="field">
          <span className="field-label">Tên đăng nhập</span>
          <input autoFocus value={u} onChange={(e) => setU(e.target.value)} autoComplete="username" required />
        </label>
        <label className="field">
          <span className="field-label">Mật khẩu</span>
          <input type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="current-password" required />
        </label>
        {err && <div className="alert alert-error">{err}</div>}
        <button className="btn btn-primary btn-block" disabled={busy}>{busy ? "Đang đăng nhập…" : "Đăng nhập"}</button>
      </form>
    </div>
  );
}
