// 真实 API 层：所有数据来自 /api/v1（vite proxy -> 8000 端口），无任何前端假数据。
export type AnyObj = Record<string, any>

export class ApiError extends Error {
  status: number
  code?: string
  detail?: unknown
  constructor(status: number, message: string, code?: string, detail?: unknown) {
    super(message)
    this.status = status
    this.code = code
    this.detail = detail
  }
}

const BASE = '/api/v1'

async function request<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      headers: { 'Content-Type': 'application/json', ...(init.headers || {}) },
      ...init,
    })
  } catch {
    throw new ApiError(0, '无法连接后端服务（/api/v1）。请确认后端已启动在 8000 端口 后重试。')
  }
  const text = await res.text()
  let data: any = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }
  if (!res.ok) {
    const msg = data?.message || data?.detail?.message || (typeof data?.detail === 'string' ? data.detail : null) || `请求失败（HTTP ${res.status}）`
    throw new ApiError(res.status, msg, data?.code, data?.detail ?? data)
  }
  return data as T
}

function qs(params: Record<string, string | number | undefined | null>): string {
  const u = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') u.set(k, String(v)) })
  const s = u.toString()
  return s ? `?${s}` : ''
}

const idem = () => ({ 'Idempotency-Key': crypto.randomUUID() })

export interface Filters {
  brand_id: string
  product_id: string
  platform: string
  date_from: string
  date_to: string
}

export const api = {
  health: () => request('/health'),
  overview: (f: Filters) => request(`/overview${qs({ ...f })}`),
  tasks: (f: Filters, extra: Record<string, string | number | undefined>) =>
    request(`/tasks${qs({ ...f, ...extra })}`),
  task: (id: string | number) => request(`/tasks/${encodeURIComponent(String(id))}`),
  incidents: (extra: Record<string, string | number | undefined>) => request(`/incidents${qs(extra)}`),
  // 可选的筛选元数据接口：后端若提供则用，不提供则静默降级为从任务列表推导
  optional: async (path: string): Promise<any | null> => {
    try { return await request(path) } catch { return null }
  },
  importSeed: () => request('/imports/seed', { method: 'POST', headers: idem(), body: '{}' }),
  runInspection: (asOf?: string) =>
    request('/inspections/run', { method: 'POST', headers: idem(), body: JSON.stringify(asOf ? { as_of: asOf } : {}) }),
  reanalyze: (id: string | number, mode: string) =>
    request(`/tasks/${encodeURIComponent(String(id))}/reanalyze`, { method: 'POST', headers: idem(), body: JSON.stringify({ mode }) }),
  retryTask: (id: string | number) =>
    request(`/tasks/${encodeURIComponent(String(id))}/retry`, { method: 'POST', headers: idem(), body: '{}' }),
  resolveIncident: (id: string | number, action: string) =>
    request(`/incidents/${encodeURIComponent(String(id))}/resolve`, { method: 'POST', headers: idem(), body: JSON.stringify({ action }) }),
  job: (jobId: string | number) => request(`/jobs/${encodeURIComponent(String(jobId))}`),
}

/** 若响应是异步 job（202 + job_id），轮询到终态；同步响应直接返回。 */
export async function waitForJob(
  resp: any,
  onProgress?: (job: any) => void,
  timeoutMs = 120_000,
): Promise<any> {
  const jobId = resp?.job_id ?? resp?.job?.id ?? resp?.id
  const status = resp?.status ?? resp?.job?.status
  if (!jobId || status === 'succeeded' || status === 'failed' || status === undefined && !resp?.job_id) {
    if (status === 'failed') throw new ApiError(500, resp?.error || '任务执行失败', undefined, resp)
    return resp
  }
  const start = Date.now()
  for (;;) {
    if (Date.now() - start > timeoutMs) throw new ApiError(408, `等待任务 ${jobId} 超时，可稍后刷新查看状态`, undefined, resp)
    await new Promise((r) => setTimeout(r, 900))
    const job = await api.job(jobId)
    onProgress?.(job)
    const s = job?.status
    if (s === 'succeeded' || s === 'completed' || s === 'done') return job
    if (s === 'failed' || s === 'error') throw new ApiError(500, job?.error || job?.message || `任务 ${jobId} 执行失败`, undefined, job)
  }
}
