import { api } from "../api.js";
import { Empty, Loading, PageHead, useLoad } from "../components/ui.jsx";

const ACTION_VN = {
  login: "Đăng nhập", change_password: "Đổi mật khẩu", employee_create: "Thêm nhân viên", employee_update: "Sửa nhân viên",
  employee_delete: "Xoá nhân viên", sample_delete: "Xoá mẫu khuôn mặt", photos_upload: "Tải ảnh khuôn mặt",
  enroll_request: "Yêu cầu chụp tại thiết bị", enroll_cancel: "Huỷ yêu cầu chụp", enroll_done: "Đăng ký khuôn mặt xong",
  attendance_add: "Bổ sung bản ghi", attendance_edit: "Sửa bản ghi", export_xlsx: "Xuất Excel", spoof_ack: "Xử lý cảnh báo",
  spoof_ack_all: "Xử lý tất cả cảnh báo", device_create: "Thêm thiết bị", device_rotate_token: "Cấp token mới",
  device_delete: "Xoá thiết bị", user_create: "Thêm tài khoản", user_update: "Sửa tài khoản", user_delete: "Xoá tài khoản",
};

export default function Audit() {
  const { data, error, loading } = useLoad(() => api("/api/audit?limit=500"));
  return (
    <>
      <PageHead title="Nhật ký thao tác" sub="500 thao tác gần nhất của quản trị viên và thiết bị" />
      <Loading error={error} loading={loading && !data} />
      {data && (
        <section className="card">
          {data.length === 0 ? <Empty>Chưa có thao tác.</Empty> : (
            <div className="table-wrap">
              <table className="table small">
                <thead><tr><th>Thời gian</th><th>Người thực hiện</th><th>Thao tác</th><th>Đối tượng</th><th>Chi tiết</th></tr></thead>
                <tbody>
                  {data.map((r) => (
                    <tr key={r.id}>
                      <td className="mono nowrap">{r.time}</td>
                      <td className="mono">{r.username}</td>
                      <td>{ACTION_VN[r.action] || r.action}</td>
                      <td className="mono">{r.target || ""}</td>
                      <td className="detail">{r.detail ? JSON.stringify(r.detail) : ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </>
  );
}
