// Gọi API server. Cookie phiên đăng nhập (HttpOnly) được trình duyệt tự gửi kèm.
export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function detailText(d) {
  if (!d) return null;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => x.msg || JSON.stringify(x)).join("; ");
  return JSON.stringify(d);
}

export async function api(path, { method = "GET", body, form } = {}) {
  const opt = { method, credentials: "same-origin", headers: {} };
  if (form) opt.body = form;
  else if (body !== undefined) {
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, opt);
  } catch {
    throw new ApiError(0, "Không kết nối được server");
  }
  if (res.status === 401 && !path.startsWith("/auth/login")) {
    window.dispatchEvent(new Event("auth:expired"));
  }
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json") ? await res.json() : null;
  if (!res.ok) throw new ApiError(res.status, detailText(data && data.detail) || `Lỗi ${res.status}`);
  return data;
}

export const qs = (o) =>
  Object.entries(o)
    .filter(([, v]) => v !== "" && v !== null && v !== undefined)
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
    .join("&");

export const todayVN = () => {
  // ngày làm việc bắt đầu 04:00 giờ Việt Nam
  const d = new Date(Date.now() + 7 * 3600e3 - 4 * 3600e3);
  return d.toISOString().slice(0, 10);
};

export const daysAgo = (n) => {
  const d = new Date(Date.now() + 7 * 3600e3 - 4 * 3600e3 - n * 86400e3);
  return d.toISOString().slice(0, 10);
};

export const TYPE_VN = { in: "Vào", out: "Ra" };
