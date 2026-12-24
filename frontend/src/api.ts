export type AnyObj = Record<string, any>;
export type User = {
  id: number;
  username: string;
  role: "admin" | "operator" | "viewer";
  enabled: boolean;
};
export type Session = { user: User; csrf_token: string };
export type Page<T = AnyObj> = {
  items: T[];
  total: number;
  page: number;
  page_size: number;
};
export type Filters = {
  brand_id: string;
  product_id: string;
  platform: string;
  date_from: string;
  date_to: string;
};
export type Meta = {
  brands: AnyObj[];
  products: AnyObj[];
  assets: AnyObj[];
  intents: AnyObj[];
  platforms: AnyObj[];
};

let csrf = "";
export const setSession = (session: Session | null) => {
  csrf = session?.csrf_token ?? "";
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
    public detail?: unknown,
  ) {
    super(message);
  }
}

export function qs(params: Record<string, string | number | null | undefined>) {
  const values = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== "" && value !== null && value !== undefined)
      values.set(key, String(value));
  });
  return values.size ? `?${values}` : "";
}

async function request<T = AnyObj>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 20_000);
  try {
    const headers = new Headers(init.headers);
    if (init.body && !(init.body instanceof FormData))
      headers.set("Content-Type", "application/json");
    if (init.method && init.method !== "GET") headers.set("X-CSRF-Token", csrf);
    const response = await fetch(`/api/v1${path}`, {
      ...init,
      headers,
      credentials: "same-origin",
      signal: controller.signal,
    });
    const text = await response.text();
    let data: AnyObj = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      throw new ApiError(response.status, "服务返回了无效响应");
    }
    if (!response.ok) {
      if (response.status === 401 && path !== "/auth/login")
        window.dispatchEvent(new Event("session-expired"));
      throw new ApiError(
        response.status,
        data.message || `请求失败（${response.status}）`,
        data.code,
        data.detail,
      );
    }
    return data as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      0,
      controller.signal.aborted
        ? "请求超时，操作可能已提交，请到执行记录核对后再重试"
        : "无法连接后端服务",
    );
  } finally {
    window.clearTimeout(timer);
  }
}

const post = (path: string, body: AnyObj = {}) =>
  request(path, {
    method: "POST",
    headers: { "Idempotency-Key": crypto.randomUUID() },
    body: JSON.stringify(body),
  });
export const api = {
  me: () => request<Session>("/auth/me"),
  login: (username: string, password: string) =>
    request<Session>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => post("/auth/logout"),
  health: () => request("/health"),
  meta: () => request<Meta>("/meta"),
  settings: () => request("/settings"),
  overview: (filters: Filters) => request(`/overview${qs(filters)}`),
  tasks: (filters: Filters, extra: Record<string, string | number>) =>
    request<Page>(`/tasks${qs({ ...filters, ...extra })}`),
  task: (id: string) => request(`/tasks/${encodeURIComponent(id)}`),
  save: (entity: string, data: AnyObj, id?: number) =>
    request(`/${entity}${id ? `/${id}` : ""}`, {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(data),
    }),
  connector: (code: string, enabled: boolean) =>
    request(`/connectors/${encodeURIComponent(code)}`, {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    }),
  plans: () => request<AnyObj[]>("/plans"),
  executePlan: (id: number) => post(`/plans/${id}/execute`, { confirm: true }),
  reanalyze: (id: number) => post(`/tasks/${id}/reanalyze`, { confirm: true }),
  retry: (id: number) => post(`/tasks/${id}/retry`, { confirm: true }),
  inspect: () => post("/inspections/run"),
  incidents: (status: string, page: number, type = "") =>
    request<Page>(`/incidents${qs({ status, page, type, page_size: 20 })}`),
  resolve: (id: number, action: string) =>
    post(`/incidents/${id}/resolve`, { action }),
  jobs: (page: number, status: string) =>
    request<Page>(`/jobs${qs({ page, status, page_size: 20 })}`),
  retryJob: (id: string) =>
    post(`/jobs/${encodeURIComponent(id)}/retry`, { confirm: true }),
  audits: (page: number) =>
    request<Page>(`/audit-logs${qs({ page, page_size: 20 })}`),
  users: () => request<User[]>("/users"),
  upload: (file: File, preview: boolean, analyze = false) => {
    const body = new FormData();
    body.set("file", file);
    if (!preview) {
      body.set("confirm", "true");
      body.set("analyze", String(analyze));
    }
    return request(preview ? "/imports/preview" : "/imports", {
      method: "POST",
      headers: { "Idempotency-Key": crypto.randomUUID() },
      body,
    });
  },
};
