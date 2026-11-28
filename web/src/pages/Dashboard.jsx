import { useEffect } from "react";
import { Link } from "react-router-dom";
import { api, TYPE_VN } from "../api.js";
import { Badge, Empty, Loading, PageHead, useLoad } from "../components/ui.jsx";

function Stat({ label, value, sub, to, tone }) {
  const body = (
    <div className={`stat ${tone ? `stat-${tone}` : ""}`}>
      <span className="stat-label">{label}</span>
      <b className="stat-value">{value}</b>
      {sub && <span className="stat-sub">{sub}</span>}
    </div>
  );
  return to ? <Link to={to} className="stat-link">{body}</Link> : body;
}

export default function Dashboard() {
  const { data: d, error, loading, reload } = useLoad(() => api("/api/dashboard"));
  useEffect(() => {
    const t = setInterval(reload, 15000);
    return () => clearInterval(t);
  }, [reload]);
  if (!d) return <Loading error={error} loading={loading} />;
  return (
    <>
      <PageHead title="Tổng quan" sub={`Ngày làm việc ${d.work_date.split("-").reverse().join("/")} · tự cập nhật mỗi 15 giây`} />
      {!d.embedder.ready && (
        <div className="alert alert-warn">
          Server chưa nạp được mô hình khuôn mặt nên chưa đăng ký khuôn mặt được: {d.embedder.error}
        </div>
      )}
      <div className="stats">
        <Stat label="Có mặt hôm nay" value={`${d.present}/${d.employees}`} sub={`${d.inside} người đang ở trong`} to="/attendance" />
        <Stat label="Lượt chấm công hôm nay" value={d.events_today} to="/attendance" />
        <Stat label="Đã đăng ký khuôn mặt" value={`${d.enrolled}/${d.employees}`} sub="nhân viên" to="/employees"
              tone={d.enrolled < d.employees ? "warn" : ""} />
        <Stat label="Giả mạo chưa xử lý" value={d.spoof_unack} sub={`${d.spoof_today} sự kiện hôm nay`} to="/spoof"
              tone={d.spoof_unack ? "danger" : ""} />
        <Stat label="Thiết bị trực tuyến" value={`${d.devices_online}/${d.devices}`} to="/devices"
              tone={d.devices_online < d.devices ? "warn" : ""} />
      </div>
      <section className="card">
        <div className="card-head">
          <h2>Chấm công gần nhất</h2>
          <Link to="/attendance" className="link-btn">Xem tất cả</Link>
        </div>
        {d.recent.length === 0 ? (
          <Empty>Chưa có lượt chấm công nào hôm nay.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr><th>Giờ</th><th>Nhân viên</th><th>Loại</th><th>Thiết bị</th></tr>
            </thead>
            <tbody>
              {d.recent.map((a) => (
                <tr key={a.event_uuid}>
                  <td className="mono">{a.time.slice(11)}</td>
                  <td>{a.employee_name} <span className="muted">{a.employee_code}</span></td>
                  <td><Badge kind={a.type_final === "in" ? "ok" : "info"}>{TYPE_VN[a.type_final]}</Badge></td>
                  <td>{a.device_id || <span className="muted">nhập tay</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}
