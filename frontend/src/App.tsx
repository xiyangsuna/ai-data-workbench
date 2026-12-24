import { useCallback, useEffect, useMemo, useRef, useState, lazy, Suspense } from 'react'
import { api, waitForJob, ApiError, type Filters } from './api'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useReactTable, getCoreRowModel, getSortedRowModel, flexRender, type ColumnDef, type SortingState } from '@tanstack/react-table'
const FunnelChart = lazy(() => import('./components/charts').then((m) => ({ default: m.FunnelChart })))
const PlatformChart = lazy(() => import('./components/charts').then((m) => ({ default: m.PlatformChart })))
import { LayoutDashboard, ListTodo, TriangleAlert, DatabaseZap, ScanSearch, RefreshCw, ArrowLeft, ArrowUpDown, CircleCheck } from 'lucide-react'
import { Button, Badge, FilterSelect, Progress, Skeleton } from './components/ui'

/* ---------- 归一化工具：兼容后端字段别名，值一律来自 API ---------- */
const pick = (o: any, ...keys: string[]) => {
  for (const k of keys) if (o?.[k] !== undefined && o?.[k] !== null) return o[k]
  return undefined
}
const num = (v: any): number | null => (v === undefined || v === null || v === '' || isNaN(Number(v)) ? null : Number(v))
const arr = (v: any): any[] => (Array.isArray(v) ? v : v ? [v] : [])
const listOf = (d: any): any[] =>
  Array.isArray(d) ? d : arr(pick(d, 'items', 'tasks', 'incidents', 'results', 'data', 'records'))
const flagsOf = (t: any): string[] => {
  const f = pick(t, 'health_flags', 'healthFlags', 'flags')
  if (Array.isArray(f)) return f.map(String)
  if (typeof f === 'string' && f) { try { const p = JSON.parse(f); return Array.isArray(p) ? p.map(String) : [f] } catch { return f.split(',').filter(Boolean) } }
  return []
}
const pct = (v: any): string => {
  const n = num(v)
  if (n === null) return '—'
  return `${(n <= 1 ? n * 100 : n).toFixed(2)}%`
}
const fmtTime = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 19) : '—')
const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e))
const DETAIL_TEXT: Record<string,string> = {
  'no attempt for expected task':'应有任务尚无任何执行记录',
  'connector timeout':'连接器超时',
}
const humanDetail = (detail:any):string => {
  if(!detail) return '—'
  let d=detail
  if(typeof d==='string'){ try{d=JSON.parse(d)}catch{return DETAIL_TEXT[d]??d} }
  if(typeof d!=='object') return String(d)
  const parts:string[]=[]
  if(d.reason) parts.push(DETAIL_TEXT[String(d.reason)]??String(d.reason))
  if(d.deadline) parts.push(`交付截止 ${String(d.deadline).replace('T',' ').slice(0,16)}`)
  if(d.delivery_risk!==undefined) parts.push(d.delivery_risk?'已构成交付风险':'尚未构成交付风险')
  Object.entries(d).forEach(([k,v])=>{ if(!['reason','deadline','delivery_risk'].includes(k)) parts.push(`${k}：${String(v)}`) })
  return parts.join('；')||'—'
}

const PLATFORMS = [
  { value: 'chatgpt', label: 'ChatGPT' },
  { value: 'gemini', label: 'Gemini' },
  { value: 'perplexity', label: 'Perplexity' },
]
const EXEC_LABEL: Record<string, string> = { pending: '未执行', running: '执行中', collected: '已采集', collect_failed: '采集失败', stuck: '卡住' }
const ANA_LABEL: Record<string, string> = { not_started: '未分析', analyzing: '分析中', analyzed: '已分析', analysis_failed: '分析失败', evidence_invalid: '证据无效' }
const FLAG_LABEL: Record<string, string> = {
  missing: '缺失', collect_failed: '采集失败', analysis_failed: '分析失败', analysis_missing: '未分析',
  stuck: '卡住', duplicate_attempt: '重复执行', evidence_mismatch: '证据不一致',
  snapshot_mismatch: '快照差错', overdue: '逾期风险',
}
const ACTION_LABEL: Record<string, string> = {
  retry_collect: '补采重试', reparse: '重新解析', mark_invalid: '标记无效', resync_snapshot: '重同步快照',
}
const defaultAction = (type: string) =>
  type === 'snapshot_mismatch' ? 'resync_snapshot'
  : ['analysis_failed', 'evidence_mismatch', 'analysis_missing'].includes(type) ? 'reparse'
  : 'retry_collect'

type View = 'overview' | 'tasks' | 'incidents' | 'detail'

export default function App() {
  const [view, setView] = useState<View>('overview')
  const [filters, setFilters] = useState<Filters>({ brand_id: '', product_id: '', platform: '', date_from: '', date_to: '' })
  const queryClient = useQueryClient()
  const [tasks, setTasks] = useState<any[]>([])
  const [taskTotal, setTaskTotal] = useState<number | null>(null)
  const [page, setPage] = useState(1)
  const [taskExtra, setTaskExtra] = useState({ execution_status: '', analysis_status: '', health_flag: '' })
  const [detail, setDetail] = useState<any>(null)
  const [detailId, setDetailId] = useState<string | number | null>(null)
  const [incidents, setIncidents] = useState<any[]>([])
  const [incFilter, setIncFilter] = useState({ status: 'open', type: '' })
  const [meta, setMeta] = useState<{ brands: any[]; products: any[] }>({ brands: [], products: [] })
  const [loading, setLoading] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [progress, setProgress] = useState('')
  const [toasts, setToasts] = useState<{ id: number; text: string; kind: 'ok' | 'err' }[]>([])
  const [mode, setMode] = useState('mock')
  const [sorting, setSorting] = useState<SortingState>([])
  const [lastResolution, setLastResolution] = useState<any>(null)
  const toastId = useRef(0)

  const toast = useCallback((text: string, kind: 'ok' | 'err' = 'ok') => {
    const id = ++toastId.current
    setToasts((t) => [...t, { id, text, kind }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 6000)
  }, [])

  // TanStack Query：总览/健康由 query 缓存管理，筛选变化自动重取，写操作后 invalidate
  const overviewQ = useQuery({ queryKey: ['overview', filters], queryFn: () => api.overview(filters) })
  const overview = overviewQ.data ?? null
  const healthQ = useQuery({ queryKey: ['health'], queryFn: () => api.health(), retry: 0 })
  const health = healthQ.data ?? null
  const loadOverview = useCallback(async (_f: Filters) => {
    await queryClient.invalidateQueries({ queryKey: ['overview'] })
    return overviewQ.data
  }, [queryClient, overviewQ.data])

  const loadTasks = useCallback(async (f: Filters, extra = taskExtra, p = page) => {
    const d = await api.tasks(f, { ...extra, page: p, page_size: 20 })
    const items = listOf(d)
    setTasks(items)
    setTaskTotal(num(pick(d, 'total', 'count', 'total_count')) ?? items.length)
    // 从真实任务行推导品牌/产品选项（后端未提供元数据接口时）
    const bMap = new Map<string, any>(); const pMap = new Map<string, any>()
    items.forEach((t) => {
      const bid = pick(t, 'brand_id') ?? t.brand?.id; const bname = pick(t, 'brand_name') ?? t.brand?.name
      if (bid !== undefined && bname) bMap.set(String(bid), { id: bid, name: bname })
      const pid = pick(t, 'product_id') ?? t.product?.id; const pname = pick(t, 'product_name') ?? t.product?.name
      if (pid !== undefined && pname) pMap.set(String(pid), { id: pid, name: pname })
    })
    if (bMap.size || pMap.size) setMeta((m) => ({
      brands: m.brands.length ? m.brands : [...bMap.values()],
      products: m.products.length ? m.products : [...pMap.values()],
    }))
    return d
  }, [taskExtra, page])

  const loadIncidents = useCallback(async (flt = incFilter) => {
    const d = await api.incidents({ status: flt.status || undefined, type: flt.type || undefined, incident_type: flt.type || undefined, page: 1, page_size: 100 })
    setIncidents(listOf(d))
    return d
  }, [incFilter])

  const refreshAll = useCallback(async (f = filters) => {
    setError('')
    const results = await Promise.allSettled([loadOverview(f), loadTasks(f), loadIncidents()])
    const failed = results.filter((r) => r.status === 'rejected') as PromiseRejectedResult[]
    if (failed.length === results.length) setError(errMsg(failed[0].reason))
    else if (failed.length) toast(`部分数据加载失败：${errMsg(failed[0].reason)}`, 'err')
  }, [filters, loadOverview, loadTasks, loadIncidents, toast])

  useEffect(() => {
    setLoading('init')
    // 可选元数据接口（存在才用）
    ;(async () => {
      const all = await api.optional('/tasks?page=1&page_size=200')
      const items = listOf(all)
      const bMap = new Map<string, any>(); const pMap = new Map<string, any>()
      items.forEach((t: any) => {
        if (t.brand_id !== undefined && t.brand_name) bMap.set(String(t.brand_id), { id: t.brand_id, name: t.brand_name })
        if (t.product_id != null && t.product_name) pMap.set(String(t.product_id), { id: t.product_id, name: t.product_name })
      })
      if (bMap.size || pMap.size) setMeta((m) => ({
        brands: m.brands.length ? m.brands : [...bMap.values()],
        products: m.products.length ? m.products : [...pMap.values()],
      }))
    })()
    refreshAll().finally(() => setLoading(''))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const applyFilters = async (f: Filters) => {
    setFilters(f); setPage(1); setLoading('filter')
    try { await Promise.all([loadOverview(f), loadTasks(f, taskExtra, 1)]) }
    catch (e) { setError(errMsg(e)) } finally { setLoading('') }
  }

  /** 通用写操作：防重复点击 + job 轮询 + 完成后刷新真实数据 */
  const runAction = async (key: string, label: string, fn: () => Promise<any>, after?: (result: any) => Promise<void>) => {
    if (busy) return
    setBusy(key); setProgress('')
    try {
      const resp = await fn()
      const result = await waitForJob(resp, (job) => {
        const p = pick(job, 'progress')
        setProgress(`${label}进行中${p !== undefined ? `（进度 ${typeof p === 'number' && p <= 1 ? Math.round(p * 100) + '%' : p + '%'}）` : ''}…`)
      })
      toast(`${label}完成`)
      if (after) await after(result); else await refreshAll()
      return result
    } catch (e) {
      const jobNote = e instanceof ApiError && e.detail ? '' : ''
      toast(`${label}失败：${errMsg(e)}${jobNote}`, 'err')
      setError(`${label}失败：${errMsg(e)}`)
    } finally { setBusy(''); setProgress('') }
  }

  const openDetail = async (id: string | number) => {
    setDetailId(id); setView('detail'); setLoading('detail'); setError('')
    try { setDetail(await api.task(id)) }
    catch (e) { setError(`加载任务详情失败：${errMsg(e)}`); setDetail(null) }
    finally { setLoading('') }
  }

  /* ---------- 总览归一化 ---------- */
  const m = overview?.metrics ?? overview ?? {}
  const expected = num(pick(m, 'expected', 'expected_tasks', 'expected_count', 'total_expected'))
  const validDone = num(pick(m, 'valid_done', 'valid_completed', 'completed', 'done'))
  const abnormal = num(pick(m, 'abnormal', 'abnormal_tasks', 'abnormal_count'))
  const byPlatform: any[] = arr(pick(overview, 'by_platform', 'platform_breakdown', 'platforms', 'byPlatform') ?? pick(m, 'by_platform', 'platform_breakdown'))

  useEffect(() => {
    if (!overview) return
    const brands = arr(pick(overview, 'brands') ?? pick(overview, 'by_brand')).map((b: any) => ({ id: b.brand_id ?? b.id, name: b.brand_name ?? b.name }))
    const products = arr(pick(overview, 'products') ?? pick(overview?.filters, 'products'))
    if (brands.length || products.length) setMeta((m) => ({ brands: brands.length ? brands : m.brands, products: products.length ? products : m.products }))
  }, [overview])
  const detailNorm = useMemo(() => {
    if (!detail) return null
    const t = detail.task ?? detail
    const collection = pick(detail, 'collection', 'collection_record') ?? pick(t, 'collection', 'collection_record') ?? {}
    const attempts = arr(pick(detail, 'attempts', 'attempt_history') ?? pick(t, 'attempts'))
    const currentAttempt = attempts.find((a) => String(a.id) === String(pick(t, 'current_attempt_id'))) ?? attempts[attempts.length - 1]
    const raw = pick(detail, 'raw_answer') ?? pick(t, 'raw_answer') ?? pick(collection, 'raw_answer') ?? pick(currentAttempt, 'raw_answer') ?? pick(currentAttempt?.collection_record, 'raw_answer')
    const analysis = pick(detail, 'current_analysis', 'analysis', 'latest_analysis') ?? pick(t, 'current_analysis', 'analysis')
    const analyses = arr(pick(detail, 'analyses', 'analysis_history', 'analysis_results') ?? pick(t, 'analyses', 'analysis_results'))
    const incs = arr(pick(detail, 'incidents') ?? pick(t, 'incidents'))
    return { t, collection, attempts, raw, analysis, analyses: analyses.length ? analyses : analysis ? [analysis] : [], incs }
  }, [detail])

  const renderHighlighted = (raw: string, evidence?: string) => {
    if (!evidence) return <>{raw}</>
    const idx = raw.indexOf(evidence)
    if (idx < 0) return <>{raw}<div className="warn-note">⚠ 证据原文未在原始回答中找到逐字子串（证据不一致），已按后端校验状态展示。</div></>
    return <>{raw.slice(0, idx)}<mark>{evidence}</mark>{raw.slice(idx + evidence.length)}</>
  }

  const badge = (kind: string, value?: string) => {
    if (!value) return <Badge>—</Badge>
    const label = kind === 'exec' ? EXEC_LABEL[value] : kind === 'ana' ? ANA_LABEL[value] : FLAG_LABEL[value]
    const cls = ['collected', 'analyzed'].includes(value) ? 'green'
      : ['collect_failed', 'analysis_failed', 'evidence_invalid', 'stuck'].includes(value) || kind === 'flag' ? 'red'
      : ['running', 'analyzing'].includes(value) ? 'blue' : 'gray'
    return <Badge tone={cls as any} title={value}>{label ?? value}</Badge>
  }

  const filterBar = (
    <div className="card filter-bar">
      <label>品牌
        <FilterSelect ariaLabel="品牌" value={filters.brand_id} onChange={(v) => applyFilters({ ...filters, brand_id: v })}
          options={[{ value: '', label: '全部品牌' }, ...meta.brands.map((b: any) => ({ value: String(b.id ?? b.brand_id), label: String(b.name ?? b.brand_name) }))]} />
      </label>
      <label>产品
        <FilterSelect ariaLabel="产品" value={filters.product_id} onChange={(v) => applyFilters({ ...filters, product_id: v })}
          options={[{ value: '', label: '全部产品' }, ...meta.products.map((p: any) => ({ value: String(p.id ?? p.product_id), label: String(p.name ?? p.product_name) }))]} />
      </label>
      <label>AI 平台
        <FilterSelect ariaLabel="AI 平台" value={filters.platform} onChange={(v) => applyFilters({ ...filters, platform: v })}
          options={[{ value: '', label: '全部平台' }, ...PLATFORMS]} />
      </label>
      <label>起始日期<input type="date" value={filters.date_from} onChange={(e) => applyFilters({ ...filters, date_from: e.target.value })} /></label>
      <label>结束日期<input type="date" value={filters.date_to} onChange={(e) => applyFilters({ ...filters, date_to: e.target.value })} /></label>
      {(filters.brand_id || filters.product_id || filters.platform || filters.date_from || filters.date_to) && (
        <button className="btn ghost" onClick={() => applyFilters({ brand_id: '', product_id: '', platform: '', date_from: '', date_to: '' })}>清除筛选</button>
      )}
      {loading === 'filter' && <span className="muted">加载中…</span>}
    </div>
  )

  const navItems: [View, string, any][] = [['overview', '总览', LayoutDashboard], ['tasks', '任务列表', ListTodo], ['incidents', '异常中心', TriangleAlert]]
  const completionRatio = (() => { const v = num(pick(m, 'completion_rate')); return v === null ? 0 : v <= 1 ? v : v / 100 })()
  const funnel = [
    ['应有任务', expected], ['已执行', num(pick(m, 'executed', 'executed_count'))],
    ['已采集', num(pick(m, 'collected', 'collected_count'))], ['已分析', num(pick(m, 'analyzed', 'analyzed_count'))],
    ['有效完成', validDone],
  ] as [string, number | null][]

  /* TanStack Table：任务列表列定义（服务端分页，当前页内可排序） */
  const taskColumns = useMemo<ColumnDef<any>[]>(() => [
    { id: 'task_key', header: '业务键', accessorFn: (t: any) => String(pick(t, 'task_key') ?? pick(t, 'id', 'task_id') ?? '—'),
      cell: ({ getValue }: any) => <span className="mono small">{String(getValue())}</span> },
    { id: 'asset', header: '资产', accessorFn: (t: any) => String(pick(t, 'asset_name') ?? t.asset?.name ?? pick(t, 'product_name', 'brand_name') ?? '—') },
    { id: 'platform', header: '平台', accessorFn: (t: any) => String(pick(t, 'platform_name', 'platform', 'platform_code') ?? t.platform?.name ?? '—') },
    { id: 'date', header: '业务日期', accessorFn: (t: any) => String(pick(t, 'business_date', 'date') ?? '—').slice(0, 10) },
    { id: 'question', header: '用户提问', accessorFn: (t: any) => String(pick(t, 'question', 'question_text') ?? t.intent?.question_text ?? '—'),
      cell: ({ getValue }: any) => <span className="question">{String(getValue())}</span> },
    { id: 'exec', header: '执行', accessorFn: (t: any) => pick(t, 'execution_status'), cell: ({ getValue }: any) => badge('exec', getValue() as string) },
    { id: 'ana', header: '分析', accessorFn: (t: any) => pick(t, 'analysis_status'), cell: ({ getValue }: any) => badge('ana', getValue() as string) },
    { id: 'flags', header: '健康标记', enableSorting: false, accessorFn: (t: any) => flagsOf(t),
      cell: ({ getValue }: any) => { const f = getValue() as string[]; return f.length ? <>{f.map((x) => <span key={x}>{badge('flag', x)} </span>)}</> : <span className="muted">无</span> } },
    { id: 'attempts', header: '尝试', accessorFn: (t: any) => num(pick(t, 'attempt_count', 'attempts_count', 'attempts')) ?? arr(t.attempts).length },
    { id: 'failure', header: '最近失败原因', enableSorting: false, accessorFn: (t: any) => String(pick(t, 'last_failure_reason', 'latest_failure_reason', 'failure_reason') ?? '—'),
      cell: ({ getValue }: any) => <span className="small">{String(getValue())}</span> },
  ], [])
  const taskTable = useReactTable({ data: tasks, columns: taskColumns, state: { sorting }, onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel() })

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="seal" aria-hidden="true">巡</div>
          <div>
            <h1>AI 数据工作台</h1>
            <p className="subtitle">采集 · 分析 · 巡检</p>
          </div>
        </div>
        <nav className="side-nav" aria-label="主导航">
          {navItems.map(([v, label, NavIcon]) => (
            <button key={v} className={view === v || (v === 'tasks' && view === 'detail') ? 'nav-item active' : 'nav-item'}
              onClick={() => { setView(v); if (v === 'incidents') loadIncidents().catch((e) => setError(errMsg(e))) }}>
              <NavIcon className="size-[18px]" strokeWidth={1.8} /><span>{label}</span>
              {v === 'incidents' && abnormal !== null && abnormal > 0 && <span className="nav-count">{abnormal}</span>}
            </button>
          ))}
        </nav>
        <section className="principles" aria-label="工作台三条底线">
          <div><b>状态正确</b><span>执行 / 分析 / 健康三维分离</span></div>
          <div><b>证据追溯</b><span>结论回原文高亮核对</span></div>
          <div><b>故障恢复</b><span>巡检逐条核对，修复留痕</span></div>
        </section>
        <div className="health">
          {health ? <span className="badge green"><i className="dot" />后端已连接{(health.analyzer_mode ?? health.mode) ? ` · ${String(health.analyzer_mode ?? health.mode)}` : ''}</span>
            : <span className="badge red"><i className="dot" />后端未连接</span>}
        </div>
      </aside>

      <div className="content">
      <header className="topbar">
        <div>
          <h2 className="page-title">{view === 'overview' ? '监测总览' : view === 'tasks' ? '任务列表' : view === 'incidents' ? '异常中心' : '任务详情'}</h2>
          <p className="page-sub">监测品牌与产品在各 AI 平台回答中的表现，每条结论都能回到原文核对。</p>
        </div>
        <div className="tab-actions">
          <Button disabled={!!busy} onClick={() => runAction('import', '加载测试数据', () => api.importSeed())}>
            <DatabaseZap />{busy === 'import' ? '加载中…' : '加载测试数据'}
          </Button>
          <Button variant="secondary" disabled={!!busy} onClick={() => runAction('inspect', '运行巡检', () => api.runInspection())}>
            <ScanSearch />{busy === 'inspect' ? '巡检中…' : '运行巡检'}
          </Button>
          <Button variant="ghost" size="icon" aria-label="刷新" disabled={!!busy} onClick={() => refreshAll()}><RefreshCw /></Button>
        </div>
      </header>

      {progress && <div className="banner info">{progress}</div>}
      {error && (
        <div className="banner error">
          <span>{error}</span>
          <button className="btn ghost small" onClick={() => { setError(''); refreshAll() }}>重试</button>
          <button className="btn ghost small" onClick={() => setError('')}>关闭</button>
        </div>
      )}

      {view === 'overview' && (
        <main>
          {filterBar}
          {(loading === 'init' || overviewQ.isLoading) && !overview ? <div className="card"><Skeleton className="h-6 w-40" /><div className="mt-4 grid grid-cols-3 gap-3"><Skeleton className="h-20" /><Skeleton className="h-20" /><Skeleton className="h-20" /></div><p className="muted small" style={{marginTop:12}}>正在从后端加载总览…</p></div> : (
            <>
              {expected === 0 && (
                <div className="card empty">
                  <p><b>当前筛选下没有应有任务。</b></p><p className="muted">尚未导入数据时，点击右上角「加载测试数据」；已导入则放宽品牌、平台或日期筛选。</p>
                </div>
              )}
              <section className="metrics">
                {[
                  ['应有任务数', expected ?? '—', '资产 × 平台 × 日期'],
                  ['有效完成数', validDone ?? '—', '采集 + 分析 + 证据校验通过'],
                  ['异常任务数', abnormal ?? '—', '带健康标记，多标记计 1 条'],
                  ['完成率', pct(pick(m, 'completion_rate')), '有效完成 / 应有任务'],
                  ['提及率', validDone === 0 ? '—（无有效完成）' : pct(pick(m, 'mention_rate')), '提及数 / 有效完成数'],
                  ['推荐率', validDone === 0 ? '—（无有效完成）' : pct(pick(m, 'recommended_rate')), '推荐数 / 有效完成数'],
                ].map(([label, value, note]) => (
                  <div className="card metric" key={label as string} data-label={label as string}>
                    <div className="metric-label">{label}</div>
                    <div className="metric-value">{value}</div>
                    <div className="metric-note">{note}</div>
                  </div>
                ))}
              </section>
              <section className="chart-row">
                <div className="card donut-card">
                  <h2>完成率<span className="muted small">有效完成占应有任务的比例</span></h2>
                  <div className="donut-wrap">
                    <svg viewBox="0 0 120 120" className="donut" role="img" aria-label={`完成率 ${pct(pick(m, 'completion_rate'))}`}>
                      <circle cx="60" cy="60" r="50" className="donut-bg" />
                      <circle cx="60" cy="60" r="50" className="donut-fg" strokeDasharray={`${completionRatio * 314.16} 314.16`} />
                    </svg>
                    <div className="donut-center"><b>{pct(pick(m, 'completion_rate'))}</b><span>{validDone ?? '—'} / {expected ?? '—'} 有效完成</span></div>
                  </div>
                  <Progress value={completionRatio * 100} className="mt-3" /><p className="muted small">分母为应有任务；异常 {abnormal ?? '—'} 条待处理。</p>
                </div>
                <div className="card funnel-card">
                  <h2>任务漏斗<span className="muted small">每一级损耗就是要处理的问题</span></h2>
                  <Suspense fallback={<Skeleton className="h-[168px] w-full" />}><FunnelChart funnel={funnel} expected={expected} /></Suspense>
                  <p className="muted small">已执行 → 已采集 → 已分析 → 有效完成，逐级收窄即损耗定位。</p>
                </div>
              </section>
              <div className="card submetrics">
                <span>已执行 <b>{num(pick(m, 'executed', 'executed_count')) ?? '—'}</b></span>
                <span>已采集 <b>{num(pick(m, 'collected', 'collected_count')) ?? '—'}</b></span>
                <span>已分析 <b>{num(pick(m, 'analyzed', 'analyzed_count')) ?? '—'}</b></span>
                <span className="muted">口径：提及率/推荐率分母为有效完成数（非应有任务）；完成率分母为应有任务。未完成任务不计入提及判定。</span>
              </div>

              <section className="card">
                <h2>按 AI 平台对比 · 提及率<span className="muted small">分母为各平台有效完成数</span></h2>
                {byPlatform.length === 0 ? <p className="muted">后端暂未返回按平台对比数据（by_platform 为空）。加载测试数据后刷新查看。</p> : (
                  <Suspense fallback={<Skeleton className="h-[132px] w-full" />}><PlatformChart data={byPlatform.map((p, i) => { const rate = num(pick(p, 'mention_rate'));
                    return { name: String(pick(p, 'platform_name', 'name', 'platform', 'code') ?? `平台 ${i + 1}`), rate: rate === null ? 0 : (rate <= 1 ? rate * 100 : rate),
                      vd: num(pick(p, 'valid_done', 'valid_completed')), mentioned: num(pick(p, 'mentioned', 'mentioned_count', 'brand_mentioned_count', 'mention_count')) } })} /></Suspense>
                )}
              </section>
            </>
          )}
        </main>
      )}

      {view === 'tasks' && (
        <main>
          {filterBar}
          <div className="card filter-bar">
            <label>执行状态
              <select value={taskExtra.execution_status} onChange={async (e) => { const x = { ...taskExtra, execution_status: e.target.value }; setTaskExtra(x); setPage(1); try { await loadTasks(filters, x, 1) } catch (err) { setError(errMsg(err)) } }}>
                <option value="">全部</option>{Object.entries(EXEC_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select></label>
            <label>分析状态
              <select value={taskExtra.analysis_status} onChange={async (e) => { const x = { ...taskExtra, analysis_status: e.target.value }; setTaskExtra(x); setPage(1); try { await loadTasks(filters, x, 1) } catch (err) { setError(errMsg(err)) } }}>
                <option value="">全部</option>{Object.entries(ANA_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select></label>
            <label>健康标记
              <select value={taskExtra.health_flag} onChange={async (e) => { const x = { ...taskExtra, health_flag: e.target.value }; setTaskExtra(x); setPage(1); try { await loadTasks(filters, x, 1) } catch (err) { setError(errMsg(err)) } }}>
                <option value="">全部</option>{Object.entries(FLAG_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select></label>
            <span className="muted">共 {taskTotal ?? '—'} 条</span>
          </div>
          <div className="card table-wrap">
            {tasks.length === 0 ? <div style={{padding:'28px 16px',textAlign:'center'}}><p><b>没有符合条件的任务</b></p><p className="muted">尚未导入时先「加载测试数据」，或放宽上方筛选条件。</p></div> : (
              <table>
                <thead>{taskTable.getHeaderGroups().map((hg: any) => (
                  <tr key={hg.id}>{hg.headers.map((h: any) => (
                    <th key={h.id} onClick={h.column.getCanSort() ? h.column.getToggleSortingHandler() : undefined}
                      className={h.column.getCanSort() ? 'cursor-pointer select-none' : undefined} title={h.column.getCanSort() ? '点击排序（当前页）' : undefined}>
                      <span className="inline-flex items-center gap-1">{flexRender(h.column.columnDef.header, h.getContext())}
                        {h.column.getCanSort() && <ArrowUpDown className="size-3 text-neutral-400" />}
                        {{ asc: ' ↑', desc: ' ↓' }[h.column.getIsSorted() as string] ?? ''}</span>
                    </th>))}</tr>))}
                </thead>
                <tbody>
                  {taskTable.getRowModel().rows.map((row: any) => { const t = row.original; const id = pick(t, 'id', 'task_id'); return (
                    <tr key={row.id} className="clickable" onClick={() => id !== undefined && openDetail(id)}>
                      {row.getVisibleCells().map((c: any) => <td key={c.id}>{flexRender(c.column.columnDef.cell, c.getContext())}</td>)}
                    </tr>) })}
                </tbody>
              </table>
            )}
            <div className="pager">
              <button className="btn ghost small" disabled={page <= 1} onClick={async () => { const p = page - 1; setPage(p); try { await loadTasks(filters, taskExtra, p) } catch (e) { setError(errMsg(e)) } }}>上一页</button>
              <span>第 {page} 页{taskTotal !== null ? ` / 共 ${Math.max(1, Math.ceil(taskTotal / 20))} 页` : ''}</span>
              <button className="btn ghost small" disabled={taskTotal !== null && page * 20 >= taskTotal} onClick={async () => { const p = page + 1; setPage(p); try { await loadTasks(filters, taskExtra, p) } catch (e) { setError(errMsg(e)) } }}>下一页</button>
            </div>
          </div>
        </main>
      )}

      {view === 'detail' && (
        <main>
          <Button variant="ghost" onClick={() => setView('tasks')}><ArrowLeft />返回任务列表</Button>
          {loading === 'detail' ? <div className="card muted">加载详情…</div> : !detailNorm ? (
            <div className="card empty">详情加载失败，见上方错误提示，可重试。</div>
          ) : (
            <>
              <section className="card">
                <h2>{String(pick(detailNorm.t, 'asset_name') ?? detailNorm.t.asset?.name ?? '任务详情')}
                  <span className="mono small muted"> {String(pick(detailNorm.t, 'task_key') ?? '')}</span></h2>
                <div className="detail-meta">
                  <span>平台：{String(pick(detailNorm.t, 'platform_name', 'platform', 'platform_code') ?? detailNorm.t.platform?.name ?? '—')}</span>
                  <span>业务日期：{String(pick(detailNorm.t, 'business_date', 'date') ?? '—').slice(0, 10)}</span>
                  <span>提问：{String(pick(detailNorm.t, 'question', 'question_text') ?? detailNorm.t.intent?.question_text ?? '—')}</span>
                  <span>{badge('exec', pick(detailNorm.t, 'execution_status'))} {badge('ana', pick(detailNorm.t, 'analysis_status'))}
                    {flagsOf(detailNorm.t).map((f) => <span key={f}> {badge('flag', f)}</span>)}</span>
                </div>
                <div className="actions">
                  <label>解析模式
                    <select value={mode} onChange={(e) => setMode(e.target.value)}>
                      <option value="mock">Mock（确定性规则）</option>
                      <option value="live">Live（真实模型）</option>
                    </select></label>
                  <button className="btn primary" disabled={!!busy || detailId === null || !detailNorm.raw}
                    title={detailNorm.raw ? '' : '尚无原始回答，请先补采'}
                    onClick={() => runAction('reanalyze', '重新解析', () => api.reanalyze(detailId!, mode), async () => { setDetail(await api.task(detailId!)); await loadOverview(filters) })}>
                    {busy === 'reanalyze' ? '解析中…' : '重新解析'}</button>
                  <button className="btn" disabled={!!busy || detailId === null || detailNorm.t.execution_status === 'collected'}
                    title={detailNorm.t.execution_status === 'collected' ? '已采集成功，如需更新结论请重新解析' : ''}
                    onClick={() => runAction('retry', '补采重试', () => api.retryTask(detailId!), async () => { setDetail(await api.task(detailId!)); await refreshAll() })}>
                    {busy === 'retry' ? '重试中…' : '补采重试'}</button>
                </div>
              </section>

              <div className="grid-2">
                <section className="card">
                  <h3>原始回答（证据高亮）</h3>
                  {detailNorm.raw ? <div className="raw">{renderHighlighted(String(detailNorm.raw), detailNorm.analysis?.evidence_text)}</div>
                    : <div style={{padding:'22px 6px'}}><p><b>尚无原始回答</b></p><p className="muted">该任务还没有采集成功。点击上方「补采重试」，采集后原文会出现在这里，证据句会被高亮。</p></div>}
                  <h3>引用链接</h3>
                  {(() => {
                    const cites = arr(pick(detailNorm.analysis, 'citation_urls') ?? pick(detailNorm.collection, 'citation_urls') ?? pick(detailNorm.t, 'citation_urls'))
                    return cites.length ? <ul className="cites">{cites.map((c: any, i: number) => {
                      const url = typeof c === 'string' ? c : c.url ?? c.href ?? JSON.stringify(c)
                      return <li key={i}><a href={url} target="_blank" rel="noreferrer">{url}</a></li>
                    })}</ul> : <p className="muted">无引用链接</p>
                  })()}
                </section>

                <section className="card">
                  <h3>结构化结论{detailNorm.analysis?.mode ? `（${String(detailNorm.analysis.mode).toUpperCase()}${detailNorm.analysis.model_name ? ` · ${detailNorm.analysis.model_name}` : ''}）` : ''}</h3>
                  {!detailNorm.analysis ? <div style={{padding:'22px 6px'}}><p><b>尚无结构化结论</b></p><p className="muted">采集成功后点击「重新解析」，摘要、提及与推荐判定、证据原文会显示在这里。</p></div> : (
                    <dl className="kv">
                      <dt>摘要</dt><dd>{detailNorm.analysis.summary ?? '—'}</dd>
                      <dt>品牌提及</dt><dd>{detailNorm.analysis.brand_mentioned === undefined ? '—' : detailNorm.analysis.brand_mentioned ? '是' : '否'}</dd>
                      <dt>被推荐</dt><dd>{detailNorm.analysis.recommended === undefined ? '—' : detailNorm.analysis.recommended ? '是' : '否'}</dd>
                      <dt>证据原文</dt><dd>{detailNorm.analysis.evidence_text ?? '—'}</dd>
                      <dt>风险标记</dt><dd>{arr(detailNorm.analysis.risk_flags).length ? arr(detailNorm.analysis.risk_flags).join('、') : '无'}</dd>
                      <dt>校验状态</dt><dd>{detailNorm.analysis.validation_status ?? '—'}
                        {arr(detailNorm.analysis.validation_errors).length ? `（${arr(detailNorm.analysis.validation_errors).map((x: any) => typeof x === 'string' ? x : JSON.stringify(x)).join('；')}）` : ''}</dd>
                    </dl>
                  )}
                  {detailNorm.analyses.length > 1 && (
                    <>
                      <h3>历次解析对比（{detailNorm.analyses.length} 次）</h3>
                      <div className="table-wrap"><table>
                        <thead><tr><th>时间</th><th>模式/模型</th><th>提及</th><th>推荐</th><th>校验</th><th>摘要</th></tr></thead>
                        <tbody>{detailNorm.analyses.map((a: any, i: number) => (
                          <tr key={i}><td className="small">{fmtTime(pick(a, 'created_at'))}</td>
                            <td className="small">{String(a.mode ?? '—')}{a.model_name ? ` / ${a.model_name}` : ''}</td>
                            <td>{a.brand_mentioned ? '是' : '否'}</td><td>{a.recommended ? '是' : '否'}</td>
                            <td>{a.validation_status ?? '—'}</td><td className="question">{a.summary ?? '—'}</td></tr>
                        ))}</tbody>
                      </table></div>
                    </>
                  )}
                </section>
              </div>

              <section className="card">
                <h3>执行历史（attempt，共 {detailNorm.attempts.length} 次）</h3>
                {detailNorm.attempts.length === 0 ? <p className="muted">暂无执行记录（任务未执行）。</p> : (
                  <ol className="timeline">
                    {detailNorm.attempts.map((a: any, i: number) => (
                      <li key={String(a.id ?? i)}>
                        <b>#{pick(a, 'attempt_no') ?? i + 1}</b> <span className={`badge ${a.status === 'succeeded' ? 'green' : a.status === 'failed' ? 'red' : 'blue'}`}>{String(a.status ?? '—')}</span>
                        {String(a.id) === String(pick(detailNorm.t, 'current_attempt_id')) && <span className="badge blue">当前有效</span>}
                        <span className="muted small"> {fmtTime(pick(a, 'started_at'))} → {fmtTime(pick(a, 'finished_at'))}</span>
                        {pick(a, 'failure_reason') && <div className="small">失败原因：{String(pick(a, 'failure_reason'))}</div>}
                        {pick(a, 'content_hash') && <div className="mono small muted">hash: {String(pick(a, 'content_hash')).slice(0, 16)}…</div>}
                      </li>
                    ))}
                  </ol>
                )}
                {detailNorm.incs.length > 0 && (
                  <>
                    <h3>关联异常</h3>
                    <ul>{detailNorm.incs.map((x: any, i: number) => (
                      <li key={i}>{badge('flag', pick(x, 'incident_type', 'type'))} <span className="muted small">{String(x.status ?? '')} · {fmtTime(pick(x, 'detected_at'))}</span></li>
                    ))}</ul>
                  </>
                )}
              </section>
            </>
          )}
        </main>
      )}

      {view === 'incidents' && (
        <main>
          <div className="card filter-bar">
            <label>状态
              <select value={incFilter.status} onChange={async (e) => { const x = { ...incFilter, status: e.target.value }; setIncFilter(x); try { await loadIncidents(x) } catch (err) { setError(errMsg(err)) } }}>
                <option value="open">待处理（open）</option><option value="resolved">已解决（resolved）</option><option value="">全部</option>
              </select></label>
            <label>类型
              <select value={incFilter.type} onChange={async (e) => { const x = { ...incFilter, type: e.target.value }; setIncFilter(x); try { await loadIncidents(x) } catch (err) { setError(errMsg(err)) } }}>
                <option value="">全部类型</option>{Object.entries(FLAG_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select></label>
            <button className="btn" disabled={!!busy} onClick={() => runAction('inspect', '运行巡检', () => api.runInspection())}>
              {busy === 'inspect' ? '巡检中…' : '运行巡检'}</button>
            <span className="muted">共 {incidents.length} 条</span>
          </div>

          {lastResolution && (
            <div className="card resolution">
              <h3>最近一次修复结果</h3>
              <p>修复动作：<b>{ACTION_LABEL[lastResolution.action] ?? lastResolution.action ?? '—'}</b>
                {' '}· 异常状态：<b>{lastResolution.status === 'resolved' ? '已解决' : (lastResolution.status ?? '—')}</b>
                {lastResolution.task_key ? <> · 任务：<b>{lastResolution.task_key}</b></> : null}</p>
              <p className="muted">修复前：{lastResolution.before?.execution_status ?? '—'} / {lastResolution.before?.analysis_status ?? '—'}
                {' '}→ 修复后：{lastResolution.after?.execution_status ?? '—'} / {lastResolution.after?.analysis_status ?? '—'}
                （前后状态已写入审计日志，可在任务详情核对 attempt 历史）</p>
            </div>
          )}

          {incidents.length === 0 ? (
            <div className="card empty" style={{textAlign:'center',padding:'36px 20px'}}><p><b>当前筛选下没有异常</b></p><p className="muted">尚未巡检时点击「运行巡检」逐条核对；巡检后仍为空，说明未发现此类异常。</p></div>
          ) : Object.entries(
            incidents.reduce((g: Record<string, any[]>, x) => {
              const t = String(pick(x, 'incident_type', 'type') ?? 'unknown')
              ;(g[t] = g[t] || []).push(x); return g
            }, {}),
          ).map(([type, group]) => (
            <section className="card" key={type}>
              <h2>{FLAG_LABEL[type] ?? type} <span className="muted small">（{type} · {group.length} 条）</span></h2>
              <div className="table-wrap"><table>
                <thead><tr><th>任务</th><th>状态</th><th>检出时间</th><th>详情</th><th>修复动作</th><th></th></tr></thead>
                <tbody>
                  {group.map((x: any, i: number) => (
                    <IncidentRow key={String(x.id ?? i)} incident={x} busy={busy}
                      onOpenTask={(tid) => openDetail(tid)}
                      onResolve={async (action) => {
                        const before = { status: x.status, type }
                        const result = await runAction(`resolve-${x.id}`, `修复（${ACTION_LABEL[action]}）`,
                          () => api.resolveIncident(x.id, action),
                          async () => { await loadIncidents(); await loadOverview(filters) })
                        if (result !== undefined) {
                          setLastResolution({
                            incident_id: x.id, action,
                            before: pick(result, 'before', 'before_state') ?? before,
                            after: pick(result, 'after', 'after_state') ?? pick(result, 'incident') ?? result,
                          })
                        }
                      }} />
                  ))}
                </tbody>
              </table></div>
            </section>
          ))}
        </main>
      )}

      <footer className="footer">
        口径：有效完成 = 采集成功 + 分析成功 + 证据校验通过；完成率 = 有效完成/应有任务；提及率、推荐率分母为有效完成数。
        所有按钮均调用真实后端 API（/api/v1），刷新后状态以服务端为准。
      </footer>

      </div>
      <div className="toasts">
        {toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`}>{t.text}</div>)}
      </div>
    </div>
  )
}

function IncidentRow({ incident: x, busy, onResolve, onOpenTask }: {
  incident: any; busy: string
  onResolve: (action: string) => Promise<void>
  onOpenTask: (taskId: string | number) => void
}) {
  const type = String(pick(x, 'incident_type', 'type') ?? '')
  const [action, setAction] = useState(defaultAction(type))
  const taskId = pick(x, 'task_id') ?? x.task?.id
  const detail = pick(x, 'detail', 'detail_json', 'message', 'description')
  return (
    <tr>
      <td className="mono small">
        {String(pick(x, 'task_key') ?? x.task?.task_key ?? taskId ?? '—')}
        {taskId !== undefined && <> <button className="btn ghost small" onClick={() => onOpenTask(taskId)}>查看任务</button></>}
      </td>
      <td><span className={`badge ${x.status === 'resolved' ? 'green' : 'red'}`}>{String(x.status ?? '—')}</span></td>
      <td className="small">{fmtTime(pick(x, 'detected_at', 'created_at'))}</td>
      <td className="small question">{humanDetail(detail)}
        {pick(x, 'resolution_action') ? <div className="muted">已用动作：{String(pick(x, 'resolution_action'))} · {fmtTime(pick(x, 'resolved_at'))}</div> : null}
      </td>
      <td>
        <select value={action} onChange={(e) => setAction(e.target.value)} disabled={x.status === 'resolved'}>
          {Object.entries(ACTION_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </td>
      <td>
        <button className="btn primary small" disabled={!!busy || x.status === 'resolved' || x.id === undefined}
          onClick={() => onResolve(action)}>
          {busy === `resolve-${x.id}` ? '修复中…' : x.status === 'resolved' ? '已解决' : '执行修复'}
        </button>
      </td>
    </tr>
  )
}
