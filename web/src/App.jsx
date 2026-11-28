import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom";
import { api } from "./api.js";
import { useToast } from "./components/ui.jsx";
import Account from "./pages/Account.jsx";
import Attendance from "./pages/Attendance.jsx";
import Audit from "./pages/Audit.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Devices from "./pages/Devices.jsx";
import Employees from "./pages/Employees.jsx";
import Login from "./pages/Login.jsx";
import Spoof from "./pages/Spoof.jsx";
import Users from "./pages/Users.jsx";

const AuthCtx = createContext(null);
export const useAuth = () => useContext(AuthCtx);
const AlertCtx = createContext({ spoof_unack: 0, devices_offline: [] });
export const useAlerts = () => useContext(AlertCtx);

const NAV_ADMIN = [
  ["/", "Tổng quan", "M3 13h7V3H3v10Zm0 8h7v-6H3v6Zm11 0h7V11h-7v10Zm0-18v6h7V3h-7Z"],
  ["/employees", "Nhân viên", "M16 11a4 4 0 1 0-4-4 4 4 0 0 0 4 4Zm-8 0a3 3 0 1 0-3-3 3 3 0 0 0 3 3Zm0 2c-2.7 0-8 1.3-8 4v3h8v-3c0-1.1.4-2.1 1.2-2.9A11 11 0 0 0 8 13Zm8 0c-2.7 0-8 1.3-8 4v3h16v-3c0-2.7-5.3-4-8-4Z"],
  ["/attendance", "Chấm công", "M19 4h-1V2h-2v2H8V2H6v2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2Zm0 16H5V10h14Zm-9-3-3-3 1.4-1.4L10 14.2l5.6-5.6L17 10Z"],
  ["/spoof", "Giả mạo", "M12 2 1 21h22L12 2Zm1 16h-2v-2h2Zm0-4h-2v-4h2Z"],
  ["/devices", "Thiết bị", "M4 6h16v10H4zm-2 12h20v2H2zM6 8v6h12V8z"],
  ["/users", "Tài khoản", "M12 12a5 5 0 1 0-5-5 5 5 0 0 0 5 5Zm0 2c-3.3 0-10 1.7-10 5v3h20v-3c0-3.3-6.7-5-10-5Z"],
  ["/audit", "Nhật ký thao tác", "M13 3a9 9 0 0 0-9 9H1l4 4 4-4H6a7 7 0 1 1 2.1 5l-1.4 1.4A9 9 0 1 0 13 3Zm-1 5v5l4.3 2.5.7-1.2-3.5-2.1V8Z"],
];
const NAV_EMP = [["/", "Chấm công của tôi", NAV_ADMIN[2][2]]];

function Icon({ d }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <path d={d} fill="currentColor" />
    </svg>
  );
}

function Shell({ user, onLogout, children }) {
  const alerts = useAlerts();
  const nav = user.role === "admin" ? NAV_ADMIN : NAV_EMP;
  const [open, setOpen] = useState(false);
  return (
    <div className={`shell ${open ? "nav-open" : ""}`}>
      <aside className="side">
        <div className="brand">
          <img src="/favicon.svg" alt="" width="28" height="28" />
          <div>
            <b>Chấm công</b>
            <span>Nhận diện khuôn mặt</span>
          </div>
        </div>
        <nav onClick={() => setOpen(false)}>
          {nav.map(([to, label, d]) => (
            <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "active" : "")}>
              <Icon d={d} />
              <span>{label}</span>
              {to === "/spoof" && alerts.spoof_unack > 0 && <em className="nav-badge">{alerts.spoof_unack}</em>}
              {to === "/devices" && alerts.devices_offline.length > 0 && <em className="nav-badge warn">!</em>}
            </NavLink>
          ))}
        </nav>
        <div className="side-foot">
          <NavLink to="/account" className={({ isActive }) => (isActive ? "active" : "")} onClick={() => setOpen(false)}>
            <Icon d="M12 15.5A3.5 3.5 0 1 0 8.5 12a3.5 3.5 0 0 0 3.5 3.5Zm7.4-2.5.1-1-.1-1 2.1-1.6-2-3.5-2.5 1a7.6 7.6 0 0 0-1.7-1L15 3h-4l-.4 2.6a7.6 7.6 0 0 0-1.7 1l-2.5-1-2 3.5L6.5 11l-.1 1 .1 1-2.1 1.6 2 3.5 2.5-1a7.6 7.6 0 0 0 1.7 1L11 21h4l.4-2.6a7.6 7.6 0 0 0 1.7-1l2.5 1 2-3.5Z" />
            <span>{user.username}</span>
          </NavLink>
          <button className="link-btn" onClick={onLogout}>Đăng xuất</button>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <button className="icon-btn menu-btn" onClick={() => setOpen(!open)} aria-label="Menu">☰</button>
          <span className="muted">{user.role === "admin" ? "Quản trị viên" : `Nhân viên · ${user.employee_name || ""}`}</span>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

// Hỏi server mỗi 10s: có sự kiện giả mạo mới / thiết bị mất kết nối thì hiện cảnh báo (chức năng 7 ở M0).
function useAlertPoller(user) {
  const toast = useToast();
  const navigate = useNavigate();
  const [alerts, setAlerts] = useState({ spoof_unack: 0, devices_offline: [] });
  const lastSpoof = useRef(null);
  const lastOff = useRef("");
  useEffect(() => {
    if (!user || user.role !== "admin") return;
    let stop = false;
    const tick = async () => {
      try {
        const a = await api("/api/alerts");
        if (stop) return;
        setAlerts(a);
        const id = a.latest && a.latest.event_uuid;
        if (id && lastSpoof.current !== null && id !== lastSpoof.current) {
          const who = a.latest.suspected ? ` – nghi mạo danh ${a.latest.suspected.full_name}` : "";
          toast(`⚠ Phát hiện giả mạo tại ${a.latest.device_id} lúc ${a.latest.time.slice(11)}${who}`, "danger", 10000);
        }
        lastSpoof.current = id || "";
        const off = a.devices_offline.join(", ");
        if (off && off !== lastOff.current) toast(`Thiết bị mất kết nối: ${off}`, "warn", 8000);
        lastOff.current = off;
      } catch {
        /* bỏ qua, lần sau thử lại */
      }
    };
    tick();
    const t = setInterval(tick, 10000);
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, [user, toast, navigate]);
  return alerts;
}

export default function App() {
  const [user, setUser] = useState(undefined);
  const navigate = useNavigate();
  const alerts = useAlertPoller(user);

  useEffect(() => {
    api("/auth/me").then(setUser).catch(() => setUser(null));
    const onExpired = () => setUser(null);
    window.addEventListener("auth:expired", onExpired);
    return () => window.removeEventListener("auth:expired", onExpired);
  }, []);

  const logout = async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => {});
    setUser(null);
    navigate("/");
  };

  if (user === undefined) return <div className="boot">Đang tải…</div>;
  if (!user) return <Login onLogin={setUser} />;

  return (
    <AuthCtx.Provider value={{ user, setUser }}>
      <AlertCtx.Provider value={alerts}>
        <Shell user={user} onLogout={logout}>
          <Routes>
            {user.role === "admin" ? (
              <>
                <Route path="/" element={<Dashboard />} />
                <Route path="/employees" element={<Employees />} />
                <Route path="/attendance" element={<Attendance />} />
                <Route path="/spoof" element={<Spoof />} />
                <Route path="/devices" element={<Devices />} />
                <Route path="/users" element={<Users />} />
                <Route path="/audit" element={<Audit />} />
              </>
            ) : (
              <Route path="/" element={<Attendance mine />} />
            )}
            <Route path="/account" element={<Account />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Shell>
      </AlertCtx.Provider>
    </AuthCtx.Provider>
  );
}
