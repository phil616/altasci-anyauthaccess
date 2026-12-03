export interface User {
  subject_id: string;
  username: string;
  display_name: string;
  role: "admin" | "user";
  must_change_password: boolean;
  password_changed_at: string;
}
export interface Session {
  user: User;
  csrf_token: string;
}
export interface Page<T = Row> {
  items: T[];
  total: number;
  page: number;
  limit: number;
}
export type Row = Record<string, any>;
let csrf = "";
export const apiBaseURL = import.meta.env.VITE_API_BASE_URL;
export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
  ) {
    super(message);
  }
}
export async function api<T = Row>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch(apiBaseURL + "/web/api" + path, {
    method,
    credentials: "include",
    cache: "no-store",
    headers:
      method === "GET"
        ? {}
        : {
            "Content-Type": "application/json",
            "X-AnyAuth-Request": "browser",
            "X-CSRF-Token": csrf,
          },
    body: method === "GET" ? undefined : JSON.stringify(body || {}),
  });
  let data;
  try {
    data = await response.json();
  } catch {
    throw new ApiError("INVALID_RESPONSE", "服务端响应异常，请稍后重试");
  }
  if (!response.ok) {
    if (data.error?.code === "LOGIN_REQUIRED" && path !== "/auth/me")
      window.dispatchEvent(new Event("anyauth:session-expired"));
    throw new ApiError(
      data.error?.code || "REQUEST_FAILED",
      data.error?.message || "请求未完成",
    );
  }
  if (data.csrf_token) csrf = data.csrf_token;
  return data;
}
export const levelNames: Record<string, string> = {
  confirm: "确认级",
  password: "密码级",
  bio: "生物级",
};
export const time = (value?: string) =>
  value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—";
