import {
  useEffect,
  useState,
  lazy,
  Suspense,
  type FormEvent,
  type ReactNode,
} from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Link,
  NavLink,
  Navigate,
  Route,
  Routes,
  useNavigate,
  useParams,
} from "react-router-dom";
import {
  LayoutDashboard,
  ListTodo,
  TriangleAlert,
  Settings,
  Database,
  CalendarClock,
  Upload,
  History,
  Shield,
  RefreshCw,
  LogOut,
} from "lucide-react";
import {
  api,
  ApiError,
  qs,
  setSession,
  type AnyObj,
  type Filters,
  type Meta,
  type Page,
  type Session,
} from "./api";
import { Badge, Button, Skeleton } from "./components/ui";
const FunnelChart = lazy(() =>
  import("./components/charts").then((m) => ({ default: m.FunnelChart })),
);

const blankFilters: Filters = {
  brand_id: "",
  product_id: "",
  platform: "",
  date_from: "",
  date_to: "",
};
const labels: Record<string, string> = {
  pending: "未执行",
  running: "执行中",
  collected: "已采集",
  collect_failed: "采集失败",
  stuck: "卡住",
  not_started: "未分析",
  analyzing: "分析中",
  analyzed: "已分析",
  analysis_failed: "分析失败",
  evidence_invalid: "证据无效",
  queued: "排队中",
  succeeded: "完成",
  failed: "失败",
  official_api: "官方 API",
  imported: "用户导入（来源自述）",
  missing: "漏采",
  overdue: "逾期",
  evidence_mismatch: "证据不一致",
  analysis_missing: "缺少分析",
  duplicate_attempt: "重复执行",
  snapshot_mismatch: "快照差错",
  admin: "管理员",
  operator: "操作员",
  viewer: "只读",
};
const pct = (value: number | null | undefined) =>
  value == null ? "—" : `${(value * 100).toFixed(2)}%`;
const when = (value?: string) =>
  value
    ? new Date(
        value.endsWith("Z") || /[+-]\d\d:\d\d$/.test(value)
          ? value
          : `${value}Z`,
      ).toLocaleString("zh-CN", { hour12: false })
    : "—";
function State({ value }: { value: string }) {
  return (
    <Badge
      tone={
        [
          "failed",
          "collect_failed",
          "analysis_failed",
          "evidence_invalid",
          "overdue",
        ].includes(value)
          ? "red"
          : ["collected", "analyzed", "succeeded"].includes(value)
            ? "green"
            : "gray"
      }
    >
      {labels[value] ?? value}
    </Badge>
  );
}
function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="card empty">
      <p>{children}</p>
    </div>
  );
}
function Pager({
  data,
  page,
  setPage,
}: {
  data?: Page;
  page: number;
  setPage: (page: number) => void;
}) {
  return (
    <div className="pager">
      <Button
        variant="secondary"
        disabled={page <= 1}
        onClick={() => setPage(page - 1)}
      >
        上一页
      </Button>
      <span>
        第 {page} 页 / 共 {Math.max(1, Math.ceil((data?.total ?? 0) / 20))} 页 ·{" "}
        {data?.total ?? 0} 条
      </span>
      <Button
        variant="secondary"
        disabled={!data || page * 20 >= data.total}
        onClick={() => setPage(page + 1)}
      >
        下一页
      </Button>
    </div>
  );
}
function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="form-field">
      <span>{label}</span>
      {children}
    </label>
  );
}
function FormSelect({
  value,
  onChange,
  options,
  label,
  required = false,
}: {
  value: string;
  onChange: (value: string) => void;
  options: AnyObj[];
  label: string;
  required?: boolean;
}) {
  return (
    <select
      aria-label={label}
      required={required}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    >
      <option value="">{required ? "请选择" : "全部"}</option>
      {options.map((row) => (
        <option value={row.code ?? row.id} key={row.code ?? row.id}>
          {row.name ?? row.question_text}
        </option>
      ))}
    </select>
  );
}
function Evidence({ raw, evidence }: { raw: string; evidence: string }) {
  const indexes: number[] = [];
  for (let i = 0; i < raw.length; i++) if (!/\s/.test(raw[i])) indexes.push(i);
  const needle = evidence.replace(/\s/g, "");
  const at = needle
    ? indexes
        .map((i) => raw[i])
        .join("")
        .indexOf(needle)
    : -1;
  if (at < 0) return <pre className="raw-answer">{raw}</pre>;
  const start = indexes[at],
    end = indexes[at + needle.length - 1] + 1;
  return (
    <pre className="raw-answer">
      {raw.slice(0, start)}
      <mark>{raw.slice(start, end)}</mark>
      {raw.slice(end)}
    </pre>
  );
}

export default function App() {
  const cache = useQueryClient();
  const sessionQ = useQuery({
    queryKey: ["session"],
    queryFn: async () => {
      const session = await api.me();
      setSession(session);
      return session;
    },
    retry: false,
  });
  useEffect(() => {
    const expire = () => {
      setSession(null);
      cache.setQueryData(["session"], null);
      cache.removeQueries({
        predicate: (query) => query.queryKey[0] !== "session",
      });
    };
    window.addEventListener("session-expired", expire);
    return () => window.removeEventListener("session-expired", expire);
  }, [cache]);
  if (sessionQ.isPending)
    return (
      <div className="login-shell">
        <Skeleton className="h-20 w-80" />
      </div>
    );
  if (!sessionQ.data)
    return (
      <Login
        onLogin={(session) => {
          setSession(session);
          cache.setQueryData(["session"], session);
        }}
        connectionError={
          sessionQ.error instanceof ApiError && sessionQ.error.status !== 401
            ? sessionQ.error.message
            : ""
        }
      />
    );
  return <Workbench session={sessionQ.data} />;
}

function Login({
  onLogin,
  connectionError,
}: {
  onLogin: (session: Session) => void;
  connectionError: string;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    const data = new FormData(event.currentTarget);
    try {
      onLogin(
        await api.login(
          String(data.get("username")),
          String(data.get("password")),
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login-shell">
      <div className="login-card card">
        <div className="brand">
          <div className="seal">巡</div>
          <div>
            <h1>AI 数据工作台</h1>
            <p className="subtitle">真实采集 · 证据追溯 · 团队协作</p>
          </div>
        </div>
        <h2>登录工作台</h2>
        <p className="muted">
          使用团队管理员分配的账号，不提供演示账号或默认密码。
        </p>
        <form onSubmit={submit}>
          <Field label="账号">
            <input
              name="username"
              required
              autoComplete="username"
              maxLength={80}
            />
          </Field>
          <Field label="密码">
            <input
              name="password"
              type="password"
              required
              autoComplete="current-password"
              maxLength={256}
            />
          </Field>
          {(error || connectionError) && (
            <p role="alert" className="error-text">
              {error || connectionError}
            </p>
          )}
          <Button type="submit" disabled={busy}>
            {busy ? "登录中…" : "登录"}
          </Button>
        </form>
        <p className="small muted">
          首次部署请按开发文档执行{" "}
          <code>python -m app.cli create-admin --username 你的账号</code>
          ，密码仅在终端输入。
        </p>
      </div>
    </div>
  );
}

type Actions = {
  operate: boolean;
  admin: boolean;
  act: (fn: () => Promise<any>, job?: boolean) => Promise<any>;
  busy: boolean;
};
function Workbench({ session }: { session: Session }) {
  const cache = useQueryClient(),
    navigate = useNavigate();
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const metaQ = useQuery({ queryKey: ["meta"], queryFn: api.meta });
  const settingsQ = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const healthQ = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 15_000,
  });
  const act = async (fn: () => Promise<any>, job = false) => {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await fn();
      await cache.invalidateQueries({
        predicate: (query) => query.queryKey[0] !== "session",
      });
      if (job && result.job_id) {
        setNotice(`已提交 ${result.job_id}；实际结果请查看执行记录`);
        navigate("/jobs");
      } else setNotice("操作已完成");
      return result;
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const actions: Actions = {
    operate: session.user.role !== "viewer",
    admin: session.user.role === "admin",
    act,
    busy,
  };
  const nav = [
    ["/", "监测总览", LayoutDashboard],
    ["/tasks", "任务列表", ListTodo],
    ["/incidents", "异常中心", TriangleAlert],
    ["/manage", "资产与问题", Database],
    ["/plans", "监测计划", CalendarClock],
    ["/imports", "真实数据导入", Upload],
    ["/settings", "平台配置", Settings],
    ["/jobs", "执行记录", History],
    ["/audit", "审计日志", Shield],
    ...(actions.admin ? [["/users", "团队账号", Shield]] : []),
  ] as const;
  const meta = metaQ.data;
  const pageError =
    error ||
    (metaQ.error as Error)?.message ||
    (settingsQ.error as Error)?.message;
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="seal">巡</div>
          <div>
            <h1>AI 数据工作台</h1>
            <p className="subtitle">真实数据 · 可验证 · 可恢复</p>
          </div>
        </div>
        <nav className="side-nav" aria-label="主导航">
          {nav.map(([path, title, Icon]) => (
            <NavLink
              key={path as string}
              to={path as string}
              end={path === "/"}
              className={({ isActive }) =>
                `nav-item ${isActive ? "active" : ""}`
              }
            >
              <Icon />
              <span>{title as string}</span>
            </NavLink>
          ))}
        </nav>
        <section className="principles">
          <div>
            <b>{session.user.username}</b>
            <span>{labels[session.user.role]}</span>
          </div>
          <div>
            <b>数据来源必须可辨认</b>
            <span>官方 API 不冒充网页端，导入来源由提交者声明。</span>
          </div>
          <Button
            variant="ghost"
            onClick={() =>
              act(async () => {
                await api.logout();
                setSession(null);
                cache.setQueryData(["session"], null);
                cache.removeQueries({
                  predicate: (query) => query.queryKey[0] !== "session",
                });
                navigate("/");
              })
            }
          >
            <LogOut />
            退出登录
          </Button>
        </section>
        <div className="health">
          <Badge tone={healthQ.data ? "green" : "red"}>
            {healthQ.data
              ? `后端已连接 · Worker ${healthQ.data.worker ? "在线" : "离线"}`
              : "后端未连接"}
          </Badge>
        </div>
      </aside>
      <div className="content">
        <header className="topbar">
          <div>
            <h2 className="page-title">
              {(nav.find(
                ([path]) => path === window.location.pathname,
              )?.[1] as string) ?? "任务详情"}
            </h2>
            <p className="page-sub">
              真实原文与真实模型分析；状态、证据与每次操作均可追溯。
            </p>
          </div>
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => cache.invalidateQueries()}
          >
            <RefreshCw />
            刷新
          </Button>
        </header>
        {pageError && (
          <div className="banner error" role="alert">
            {pageError}
            <Button variant="ghost" onClick={() => setError("")}>
              关闭
            </Button>
          </div>
        )}
        {notice && (
          <div className="banner info" role="status">
            {notice}
          </div>
        )}
        {healthQ.data && !healthQ.data.worker && (
          <div className="banner info">
            独立 Worker 未在线，已提交任务会保留在队列；请启动 Worker 后继续。
          </div>
        )}
        {!meta || !settingsQ.data ? (
          <Skeleton className="h-20 w-full" />
        ) : (
          <Routes>
            <Route path="/" element={<Overview meta={meta} />} />
            <Route path="/tasks" element={<Tasks meta={meta} />} />
            <Route path="/tasks/:id" element={<Detail actions={actions} />} />
            <Route
              path="/manage"
              element={<Manage meta={meta} actions={actions} />}
            />
            <Route
              path="/settings"
              element={
                <Configuration data={settingsQ.data} actions={actions} />
              }
            />
            <Route
              path="/plans"
              element={
                <Plans meta={meta} config={settingsQ.data} actions={actions} />
              }
            />
            <Route
              path="/imports"
              element={<Imports config={settingsQ.data} actions={actions} />}
            />
            <Route
              path="/incidents"
              element={<Incidents actions={actions} />}
            />
            <Route path="/jobs" element={<Jobs actions={actions} />} />
            <Route path="/audit" element={<Audits />} />
            <Route
              path="/users"
              element={
                actions.admin ? (
                  <Users actions={actions} />
                ) : (
                  <Navigate to="/" replace />
                )
              }
            />
            <Route
              path="*"
              element={
                <Empty>
                  页面不存在，<Link to="/">返回总览</Link>
                </Empty>
              }
            />
          </Routes>
        )}
        <footer className="page-footer">
          有效完成 =
          当前采集成功＋当前真实分析成功＋证据校验通过；提及率、推荐率分母为有效完成，完成率分母为应有任务。旧模拟/未知来源记录不进入真实指标。
        </footer>
      </div>
    </div>
  );
}

function FiltersBar({
  filters,
  setFilters,
  meta,
}: {
  filters: Filters;
  setFilters: (filters: Filters) => void;
  meta: Meta;
}) {
  return (
    <div className="card filter-bar">
      <Field label="品牌">
        <FormSelect
          label="品牌"
          value={filters.brand_id}
          onChange={(v) =>
            setFilters({ ...filters, brand_id: v, product_id: "" })
          }
          options={meta.brands}
        />
      </Field>
      <Field label="产品">
        <FormSelect
          label="产品"
          value={filters.product_id}
          onChange={(v) => setFilters({ ...filters, product_id: v })}
          options={meta.products.filter(
            (p) => !filters.brand_id || String(p.brand_id) === filters.brand_id,
          )}
        />
      </Field>
      <Field label="AI 平台">
        <FormSelect
          label="AI 平台"
          value={filters.platform}
          onChange={(v) => setFilters({ ...filters, platform: v })}
          options={meta.platforms}
        />
      </Field>
      <Field label="起始日期">
        <input
          aria-label="起始日期"
          type="date"
          value={filters.date_from}
          onChange={(e) =>
            setFilters({ ...filters, date_from: e.target.value })
          }
        />
      </Field>
      <Field label="结束日期">
        <input
          aria-label="结束日期"
          type="date"
          value={filters.date_to}
          onChange={(e) => setFilters({ ...filters, date_to: e.target.value })}
        />
      </Field>
      <Button variant="ghost" onClick={() => setFilters(blankFilters)}>
        重置
      </Button>
    </div>
  );
}
function QueryError({ error }: { error: Error | null }) {
  return error ? (
    <p className="banner error" role="alert">
      {error.message}
    </p>
  ) : null;
}

function Overview({ meta }: { meta: Meta }) {
  const [filters, setFilters] = useState(blankFilters);
  const query = useQuery({
    queryKey: ["overview", filters],
    queryFn: () => api.overview(filters),
  });
  const data = query.data;
  return (
    <main>
      <FiltersBar filters={filters} setFilters={setFilters} meta={meta} />
      <QueryError error={query.error} />
      {query.isPending ? (
        <Skeleton className="h-20 w-full" />
      ) : (
        data && (
          <>
            {data.expected === 0 && (
              <Empty>
                当前没有真实任务。先<Link to="/manage">配置监测资产与问题</Link>
                ，再创建计划或<Link to="/imports">导入真实回答</Link>。
              </Empty>
            )}
            <p className="small muted">
              统计范围：{filters.date_from || "全部历史"} 至{" "}
              {filters.date_to || "当前"} · 来源为官方 API 和用户导入 ·
              未独立认证导入来源
            </p>
            <div className="metrics">
              {[
                ["应有任务数", `${data.expected} 条`, "当前筛选下的业务任务"],
                ["有效完成数", `${data.valid_done} 条`, "只认当前有效证据"],
                ["异常任务数", `${data.abnormal} 条`, "存在未关闭异常"],
                [
                  "完成率",
                  pct(data.completion_rate),
                  `${data.valid_done}/${data.expected}`,
                ],
                [
                  "提及率",
                  pct(data.mention_rate),
                  `${data.mentioned_count}/${data.valid_done}`,
                ],
                [
                  "推荐率",
                  pct(data.recommended_rate),
                  `${data.recommended_count}/${data.valid_done}`,
                ],
              ].map(([name, value, note]) => (
                <div key={name} className="metric" data-label={name}>
                  <div className="metric-label">{name}</div>
                  <div className="metric-value">{value}</div>
                  <div className="metric-note">
                    {note}
                    {data.valid_done === 0 &&
                    ["提及率", "推荐率"].includes(name)
                      ? " · 无有效完成"
                      : ""}
                  </div>
                </div>
              ))}
            </div>
            {data.expected > 0 && (
              <div className="card">
                <h2>任务流程 · 当前筛选范围（条）</h2>
                <Suspense fallback={<Skeleton className="h-20" />}>
                  <FunnelChart
                    expected={data.expected}
                    funnel={[
                      ["应有任务", data.expected],
                      ["已执行", data.executed],
                      ["已采集", data.collected],
                      ["有分析记录", data.analyzed],
                      ["有效完成", data.valid_done],
                    ]}
                  />
                </Suspense>
                <p className="small muted">
                  有分析记录不等于分析成功；有效完成只认当前版本。已采集、分析记录是状态计数，并不保证各级单调。
                </p>
              </div>
            )}
            <div className="card">
              <h2>各平台真实结果 · 提及率与推荐率</h2>
              <table>
                <thead>
                  <tr>
                    <th>平台（API 来源）</th>
                    <th>应有任务</th>
                    <th>有效完成</th>
                    <th>完成率</th>
                    <th>提及率（分子/分母）</th>
                    <th>推荐率（分子/分母）</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_platform.map((p: AnyObj) => (
                    <tr key={p.platform}>
                      <td>{p.platform_name}</td>
                      <td>{p.expected}</td>
                      <td>{p.valid_done}</td>
                      <td>{pct(p.completion_rate)}</td>
                      <td>
                        {pct(p.mention_rate)}（{p.mentioned_count}/
                        {p.valid_done}）
                      </td>
                      <td>
                        {pct(p.recommended_rate)}（{p.recommended_count}/
                        {p.valid_done}）
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.by_platform.length === 0 && (
                <p className="muted">没有可比较的数据，不生成虚构对比。</p>
              )}
            </div>
          </>
        )
      )}
    </main>
  );
}

function Tasks({ meta }: { meta: Meta }) {
  const [filters, updateFilters] = useState(blankFilters),
    [page, setPage] = useState(1),
    [execution, setExecution] = useState(""),
    [analysis, setAnalysis] = useState("");
  const setFilters = (value: Filters) => {
    updateFilters(value);
    setPage(1);
  };
  const query = useQuery({
    queryKey: ["tasks", filters, page, execution, analysis],
    queryFn: () =>
      api.tasks(filters, {
        page,
        page_size: 20,
        execution_status: execution,
        analysis_status: analysis,
      }),
  });
  return (
    <main>
      <FiltersBar filters={filters} setFilters={setFilters} meta={meta} />
      <div className="actions">
        <Field label="执行状态">
          <select
            value={execution}
            onChange={(e) => {
              setExecution(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部</option>
            {["pending", "running", "collected", "collect_failed", "stuck"].map(
              (s) => (
                <option value={s} key={s}>
                  {labels[s]}
                </option>
              ),
            )}
          </select>
        </Field>
        <Field label="分析状态">
          <select
            value={analysis}
            onChange={(e) => {
              setAnalysis(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部</option>
            {[
              "not_started",
              "analyzing",
              "analyzed",
              "analysis_failed",
              "evidence_invalid",
            ].map((s) => (
              <option value={s} key={s}>
                {labels[s]}
              </option>
            ))}
          </select>
        </Field>
        <a className="btn" href={`/api/v1/exports/tasks.csv${qs(filters)}`}>
          导出当前筛选 CSV（最多 5000 条）
        </a>
      </div>
      <QueryError error={query.error} />
      <div className="card table-scroll">
        <table>
          <thead>
            <tr>
              <th>任务 / 资产</th>
              <th>问题</th>
              <th>平台 / 日期</th>
              <th>执行</th>
              <th>分析</th>
              <th>来源 / 最近失败</th>
            </tr>
          </thead>
          <tbody>
            {query.data?.items.map((t) => (
              <tr key={t.id}>
                <td>
                  <Link to={`/tasks/${t.id}`}>
                    #{t.id} · {t.asset_name}
                  </Link>
                </td>
                <td className="question">{t.question_text}</td>
                <td>
                  {t.platform_name}
                  <br />
                  {t.business_date}
                </td>
                <td>
                  <State value={t.execution_status} />
                </td>
                <td>
                  <State value={t.analysis_status} />
                </td>
                <td>
                  {labels[t.data_origin]}
                  <br />
                  <span className="small error-text">
                    {t.last_failure_reason}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {query.isPending ? (
          <p>加载中…</p>
        ) : (
          query.data?.items.length === 0 && <p>没有符合条件的真实任务。</p>
        )}
        <Pager data={query.data} page={page} setPage={setPage} />
      </div>
    </main>
  );
}

function Detail({ actions }: { actions: Actions }) {
  const { id = "" } = useParams();
  const query = useQuery({
    queryKey: ["detail", id],
    queryFn: () => api.task(id),
    refetchInterval: 5000,
  });
  const data = query.data,
    analysis = data?.current_analysis;
  return (
    <main>
      <Link to="/tasks">返回任务列表</Link>
      <QueryError error={query.error} />
      {data && (
        <>
          <div className="card">
            <h2>
              {data.asset_name} · #{data.id}
            </h2>
            <p>{data.question_text}</p>
            <p>
              <State value={data.execution_status} />{" "}
              <State value={data.analysis_status} /> · {data.platform_name} ·{" "}
              {data.business_date} · {labels[data.data_origin]}
            </p>
            {actions.operate && (
              <div className="actions">
                <Button
                  disabled={
                    actions.busy || !data.raw_answer || data.marked_invalid
                  }
                  onClick={() =>
                    window.confirm(
                      "重新分析将调用真实模型并可能产生费用，是否继续？",
                    ) && actions.act(() => api.reanalyze(data.id), true)
                  }
                >
                  真实模型重新分析
                </Button>
                <Button
                  variant="secondary"
                  disabled={
                    actions.busy ||
                    data.data_origin !== "official_api" ||
                    data.execution_status === "collected" ||
                    data.marked_invalid
                  }
                  onClick={() =>
                    window.confirm(
                      "补采将请求真实平台 API 并分析，可能产生费用，是否继续？",
                    ) && actions.act(() => api.retry(data.id), true)
                  }
                >
                  补采重试
                </Button>
              </div>
            )}
          </div>
          <div className="card">
            <h2>当前原始回答 · 证据高亮</h2>
            {data.raw_answer ? (
              <Evidence
                raw={data.raw_answer}
                evidence={analysis?.evidence_text ?? ""}
              />
            ) : (
              <p>尚未采集到回答，不提供示例原文。</p>
            )}
            <div className="citations">
              {data.citation_urls.map((url: string) => (
                <p key={url}>
                  <a href={url} target="_blank" rel="noopener noreferrer">
                    {url}
                  </a>
                </p>
              ))}
            </div>
          </div>
          <div className="card">
            <h2>当前分析</h2>
            {analysis ? (
              <>
                <p>{analysis.summary || "分析未产出结论"}</p>
                <p>
                  实际模型：{analysis.model_name} · 版本：
                  {analysis.prompt_version} · {when(analysis.created_at)}
                </p>
                <p>
                  提及：{analysis.brand_mentioned ? "是" : "否"} · 推荐：
                  {analysis.recommended ? "是" : "否"} · 校验：
                  {analysis.validation_status}
                </p>
                {analysis.validation_errors.length > 0 && (
                  <p className="error-text">
                    {analysis.validation_errors.join("；")}
                  </p>
                )}
              </>
            ) : (
              <p>暂无分析结果。原文不等于已完成真实模型分析。</p>
            )}
          </div>
          <div className="card">
            <h2>历次采集（原文不覆盖）</h2>
            {data.attempts.map((a: AnyObj) => (
              <details key={a.id}>
                <summary>
                  第 {a.attempt_no} 次 · {labels[a.status] ?? a.status} ·{" "}
                  {when(a.finished_at)} · {a.provider_model || "无模型记录"}
                </summary>
                <p>
                  来源：{labels[a.source_kind] ?? a.source_kind ?? "无来源"} ·{" "}
                  {a.source_label} · 响应 ID：{a.provider_response_id || "—"}
                </p>
                <p>
                  采集时间：{when(a.collected_at)} · 耗时：
                  {a.latency_ms == null ? "—" : `${a.latency_ms} ms`}
                </p>
                {a.source_url && (
                  <a
                    href={a.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    提交者声明来源
                  </a>
                )}
                <p className="error-text">{a.failure_reason}</p>
                <pre className="raw-answer">{a.raw_answer || "没有原文"}</pre>
                <pre>提供商返回 usage：{JSON.stringify(a.usage)}</pre>
              </details>
            ))}
          </div>
          <div className="card">
            <h2>历次分析</h2>
            {data.analyses.map((a: AnyObj) => (
              <details key={a.id}>
                <summary>
                  #{a.id} · {a.model_name} · {a.validation_status} ·{" "}
                  {when(a.created_at)}
                </summary>
                <p>{a.summary}</p>
                <p>{a.evidence_text}</p>
                <pre>{JSON.stringify(a.validation_errors)}</pre>
              </details>
            ))}
          </div>
        </>
      )}
    </main>
  );
}

function Manage({ meta, actions }: { meta: Meta; actions: Actions }) {
  const [entity, setEntity] = useState("brands"),
    [editing, setEditing] = useState<number | undefined>(),
    [form, setForm] = useState<AnyObj>({
      name: "",
      brand_id: "",
      product_id: "",
      question_text: "",
      intent_type: "monitoring",
      asset_type: "brand",
      enabled: true,
    });
  const rows = meta[entity as keyof Meta];
  const field = (key: string, value: any) => setForm({ ...form, [key]: value });
  const bodyFor = (r: AnyObj) =>
    entity === "brands"
      ? { name: r.name, enabled: r.enabled }
      : entity === "products"
        ? { name: r.name, brand_id: Number(r.brand_id), enabled: r.enabled }
        : entity === "assets"
          ? {
              name: r.name,
              brand_id: Number(r.brand_id),
              product_id: r.product_id ? Number(r.product_id) : null,
              asset_type: r.asset_type,
              enabled: r.enabled,
            }
          : {
              question_text: r.question_text,
              intent_type: r.intent_type,
              enabled: r.enabled,
            };
  const reset = () => {
    setEditing(undefined);
    setForm({
      name: "",
      brand_id: "",
      product_id: "",
      question_text: "",
      intent_type: "monitoring",
      asset_type: "brand",
      enabled: true,
    });
  };
  return (
    <main>
      <div className="actions">
        {[
          ["brands", "品牌"],
          ["products", "产品"],
          ["assets", "监测资产"],
          ["intents", "监测问题"],
        ].map(([key, title]) => (
          <Button
            variant={entity === key ? "default" : "secondary"}
            key={key}
            onClick={() => {
              setEntity(key);
              reset();
            }}
          >
            {title}
          </Button>
        ))}
      </div>
      {actions.operate && (
        <form
          className="card form-grid"
          onSubmit={async (e) => {
            e.preventDefault();
            if (
              await actions.act(() => api.save(entity, bodyFor(form), editing))
            )
              reset();
          }}
        >
          <h2>{editing ? `编辑 #${editing}` : "新增真实业务配置"}</h2>
          {entity !== "intents" ? (
            <Field label="名称">
              <input
                aria-label="名称"
                value={form.name}
                onChange={(e) => field("name", e.target.value)}
                required
                maxLength={entity === "brands" ? 120 : 160}
              />
            </Field>
          ) : (
            <>
              <Field label="监测问题">
                <textarea
                  aria-label="监测问题"
                  value={form.question_text}
                  onChange={(e) => field("question_text", e.target.value)}
                  required
                  maxLength={5000}
                />
              </Field>
              <Field label="问题类别">
                <input
                  value={form.intent_type}
                  onChange={(e) => field("intent_type", e.target.value)}
                  required
                  maxLength={160}
                />
              </Field>
            </>
          )}
          {["products", "assets"].includes(entity) && (
            <Field label="所属品牌">
              <FormSelect
                label="所属品牌"
                required
                value={String(form.brand_id)}
                onChange={(v) =>
                  setForm({ ...form, brand_id: v, product_id: "" })
                }
                options={meta.brands.filter((b) => b.enabled)}
              />
            </Field>
          )}
          {entity === "assets" && (
            <>
              <Field label="资产类型">
                <select
                  value={form.asset_type}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      asset_type: e.target.value,
                      product_id: "",
                    })
                  }
                >
                  <option value="brand">品牌</option>
                  <option value="product">产品</option>
                </select>
              </Field>
              {form.asset_type === "product" && (
                <Field label="关联产品">
                  <FormSelect
                    label="关联产品"
                    required
                    value={String(form.product_id ?? "")}
                    onChange={(v) => field("product_id", v)}
                    options={meta.products.filter(
                      (p) =>
                        p.enabled &&
                        String(p.brand_id) === String(form.brand_id),
                    )}
                  />
                </Field>
              )}
            </>
          )}
          <div className="actions">
            <Button type="submit" disabled={actions.busy}>
              保存
            </Button>
            {editing && (
              <Button type="button" variant="ghost" onClick={reset}>
                取消编辑
              </Button>
            )}
          </div>
        </form>
      )}
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>名称 / 问题</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>{row.id}</td>
                <td>{row.name ?? row.question_text}</td>
                <td>{row.enabled ? "启用" : "已归档"}</td>
                <td>
                  {actions.operate && (
                    <>
                      <Button
                        variant="ghost"
                        onClick={() => {
                          setEditing(row.id);
                          setForm({ ...form, ...row });
                        }}
                      >
                        编辑
                      </Button>
                      <Button
                        variant="ghost"
                        disabled={actions.busy}
                        onClick={() =>
                          actions.act(() =>
                            api.save(
                              entity,
                              { ...bodyFor(row), enabled: !row.enabled },
                              row.id,
                            ),
                          )
                        }
                      >
                        {row.enabled ? "归档" : "恢复"}
                      </Button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && (
          <p>还没有配置。请填入你实际监测的品牌、产品或问题。</p>
        )}
      </div>
    </main>
  );
}

function Configuration({ data, actions }: { data: AnyObj; actions: Actions }) {
  return (
    <main>
      <div className="banner info">
        密钥只在服务器环境变量或挂载文件中配置，不经浏览器保存。配置后重启 API
        与 Worker。API 回答不代表平台网页端回答。
      </div>
      <div className="card">
        <h2>官方平台接口</h2>
        <table>
          <thead>
            <tr>
              <th>平台</th>
              <th>配置模型</th>
              <th>密钥状态</th>
              <th>采集状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {data.platforms.map((p: AnyObj) => (
              <tr key={p.code}>
                <td>{p.name}</td>
                <td>{p.model}</td>
                <td>{p.configured ? "已配置（未代表调用验收）" : "未配置"}</td>
                <td>{p.enabled ? "已启用" : "已停用"}</td>
                <td>
                  {actions.admin && (
                    <Button
                      variant="secondary"
                      disabled={actions.busy || !p.configured}
                      onClick={() =>
                        actions.act(() => api.connector(p.code, !p.enabled))
                      }
                    >
                      {p.enabled ? "停用" : "启用"}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <h2>真实模型分析</h2>
        <p>
          模型：{data.analysis.model} ·{" "}
          {data.analysis.configured ? "已配置" : "未配置，不能进行真实分析"}
        </p>
        <p className="small muted">
          服务器变量：LLM_API_KEY / LLM_BASE_URL / LLM_MODEL；采集使用各自
          OPENAI_API_KEY、GEMINI_API_KEY、PERPLEXITY_API_KEY。
        </p>
      </div>
      <div className="card">
        <h2>执行边界</h2>
        <p>
          业务时区：{data.business_timezone} · 每批上限：{data.max_batch_tasks}{" "}
          · 每个工作流平台每日调用上限：{data.daily_call_limit} · 平台同时执行：
          {data.platform_concurrency}
        </p>
        <p>采集和分析均可能计费；失败重试也计入调用上限。</p>
        <table>
          <thead>
            <tr>
              <th>工作流平台</th>
              <th>业务日期</th>
              <th>已发起调用</th>
            </tr>
          </thead>
          <tbody>
            {data.quotas.map((q: AnyObj) => (
              <tr key={`${q.provider}-${q.business_date}`}>
                <td>{q.provider}</td>
                <td>{q.business_date}</td>
                <td>{q.calls}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </main>
  );
}

const planBody = (p: AnyObj, enabled: boolean) => ({
  name: p.name,
  asset_ids: p.asset_ids,
  intent_ids: p.intent_ids,
  platform_codes: p.platform_codes,
  schedule_time: p.schedule_time,
  enabled,
});
function Plans({
  meta,
  config,
  actions,
}: {
  meta: Meta;
  config: AnyObj;
  actions: Actions;
}) {
  const query = useQuery({ queryKey: ["plans"], queryFn: api.plans });
  const [name, setName] = useState(""),
    [time, setTime] = useState("09:00"),
    [assets, setAssets] = useState<number[]>([]),
    [intents, setIntents] = useState<number[]>([]),
    [platforms, setPlatforms] = useState<string[]>([]);
  const count = assets.length * intents.length * platforms.length;
  const select = <T,>(values: T[], value: T) =>
    values.includes(value)
      ? values.filter((v) => v !== value)
      : [...values, value];
  return (
    <main>
      <QueryError error={query.error} />
      {actions.operate && (
        <form
          className="card form-grid"
          onSubmit={(e) => {
            e.preventDefault();
            actions.act(() =>
              api.save("plans", {
                name,
                asset_ids: assets,
                intent_ids: intents,
                platform_codes: platforms,
                schedule_time: time,
                enabled: false,
              }),
            );
          }}
        >
          <h2>创建监测计划（默认暂停）</h2>
          <Field label="计划名称">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={160}
            />
          </Field>
          <Field label={`每日执行时间（${config.business_timezone}）`}>
            <input
              type="time"
              value={time}
              onChange={(e) => setTime(e.target.value)}
              required
            />
          </Field>
          <fieldset>
            <legend>监测资产</legend>
            {meta.assets
              .filter((a) => a.enabled)
              .map((a) => (
                <label key={a.id}>
                  <input
                    type="checkbox"
                    checked={assets.includes(a.id)}
                    onChange={() => setAssets(select(assets, a.id))}
                  />
                  {a.name}
                </label>
              ))}
          </fieldset>
          <fieldset>
            <legend>问题</legend>
            {meta.intents
              .filter((i) => i.enabled)
              .map((i) => (
                <label key={i.id}>
                  <input
                    type="checkbox"
                    checked={intents.includes(i.id)}
                    onChange={() => setIntents(select(intents, i.id))}
                  />
                  {i.question_text}
                </label>
              ))}
          </fieldset>
          <fieldset>
            <legend>已配置并启用的平台</legend>
            {config.platforms.map((p: AnyObj) => (
              <label key={p.code}>
                <input
                  type="checkbox"
                  disabled={!p.configured || !p.enabled}
                  checked={platforms.includes(p.code)}
                  onChange={() => setPlatforms(select(platforms, p.code))}
                />
                {p.name}
                {!p.enabled || !p.configured ? "（不可用）" : ""}
              </label>
            ))}
          </fieldset>
          <p>
            每批 {count} 个任务，正常流程约 {count * 2} 次真实 API
            请求，重试可能增加。上限 {config.max_batch_tasks} 个任务。
          </p>
          {!config.analysis.configured && (
            <p className="error-text">分析接口未配置，不能提交监测计划。</p>
          )}
          <Button
            type="submit"
            disabled={
              actions.busy ||
              !count ||
              count > config.max_batch_tasks ||
              !config.analysis.configured
            }
          >
            创建暂停计划
          </Button>
        </form>
      )}
      <div className="card">
        <h2>现有计划</h2>
        {query.data?.map((p) => (
          <div className="plan-row" key={p.id}>
            <h3>
              {p.name} · #{p.id}
            </h3>
            <p>
              {p.enabled ? "每日自动执行" : "已暂停"} · {p.schedule_time} · 下次{" "}
              {when(p.next_run_at)} · 每批{" "}
              {p.asset_ids.length *
                p.intent_ids.length *
                p.platform_codes.length}{" "}
              个任务
            </p>
            {p.last_error && (
              <p className="error-text">最近调度错误：{p.last_error}</p>
            )}
            {actions.operate && (
              <div className="actions">
                <Button
                  disabled={actions.busy}
                  onClick={() =>
                    window.confirm(
                      "立即执行会提交真实采集与分析任务，可能产生费用，同日相同业务任务会去重。是否继续？",
                    ) && actions.act(() => api.executePlan(p.id))
                  }
                >
                  立即执行
                </Button>
                <Button
                  variant="secondary"
                  disabled={actions.busy}
                  onClick={() =>
                    (p.enabled ||
                      window.confirm(
                        "启用后每日自动调用真实 API，可能持续产生费用。是否继续？",
                      )) &&
                    actions.act(() =>
                      api.save("plans", planBody(p, !p.enabled), p.id),
                    )
                  }
                >
                  {p.enabled ? "暂停" : "启用每日执行"}
                </Button>
              </div>
            )}
          </div>
        ))}
        {query.data?.length === 0 && (
          <p>没有计划。先完成业务配置和服务器 API 配置。</p>
        )}
      </div>
    </main>
  );
}

function Imports({ config, actions }: { config: AnyObj; actions: Actions }) {
  const [file, setFile] = useState<File | null>(null),
    [preview, setPreview] = useState<AnyObj | null>(null),
    [analyze, setAnalyze] = useState(false);
  return (
    <main>
      <div className="card">
        <h2>导入你实际采集的原始回答</h2>
        <p>
          支持 UTF-8 CSV 或 JSON 数组；每批最多 {config.max_batch_tasks}{" "}
          行，最大 5 MB。系统不接受预制分析结论、指标或有效完成标记。
        </p>
        <p className="small muted">
          必填：asset_id、intent_id、platform、business_date、raw_answer、collected_at（带时区）、source_label；可选：source_url、citation_urls（JSON
          数组）、provider_model。先在资产与问题页创建对应 ID。
        </p>
        <p className="small muted">
          platform 使用平台配置中的 chatgpt / gemini /
          perplexity；导入来源为提交者声明，不等于平台真实性已独立认证。
        </p>
        {actions.operate ? (
          <>
            <Field label="真实数据文件">
              <input
                type="file"
                aria-label="真实数据文件"
                accept=".csv,.json"
                onChange={(e) => {
                  setFile(e.target.files?.[0] ?? null);
                  setPreview(null);
                }}
              />
            </Field>
            <label className="check-line">
              <input
                type="checkbox"
                disabled={!config.analysis.configured}
                checked={analyze}
                onChange={(e) => setAnalyze(e.target.checked)}
              />
              导入后调用真实模型分析（可能计费）
            </label>
            <div className="actions">
              <Button
                variant="secondary"
                disabled={!file || actions.busy}
                onClick={async () => {
                  const result = await actions.act(() =>
                    api.upload(file!, true),
                  );
                  if (result) setPreview(result);
                }}
              >
                预校验
              </Button>
              <Button
                disabled={
                  !file || !preview || preview.errors.length > 0 || actions.busy
                }
                onClick={() =>
                  window.confirm(
                    `确认这些记录来自你的实际采集，并了解导入来源未经系统独立认证？${analyze ? "将发起真实模型分析并可能计费。" : "本次只导入原文，不生成分析结论。"}`,
                  ) &&
                  actions.act(() => api.upload(file!, false, analyze), true)
                }
              >
                确认导入
              </Button>
            </div>
          </>
        ) : (
          <p>只读账号不能导入。</p>
        )}
        {preview && (
          <div>
            <p>
              总行数 {preview.total} · 有效 {preview.valid} · 错误{" "}
              {preview.errors.length}
            </p>
            {preview.errors.map((e: AnyObj) => (
              <p className="error-text" key={e.row}>
                第 {e.row} 行：{e.message}
              </p>
            ))}
          </div>
        )}
      </div>
    </main>
  );
}

function Incidents({ actions }: { actions: Actions }) {
  const [page, setPage] = useState(1),
    [status, setStatus] = useState("open");
  const query = useQuery({
    queryKey: ["incidents", status, page],
    queryFn: () => api.incidents(status, page),
  });
  return (
    <main>
      <div className="actions">
        <select
          aria-label="异常状态"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
        >
          <option value="open">未关闭</option>
          <option value="resolved">已关闭</option>
          <option value="">全部</option>
        </select>
        {actions.operate && (
          <Button
            disabled={actions.busy}
            onClick={() => actions.act(api.inspect, true)}
          >
            运行真实时钟巡检
          </Button>
        )}
      </div>
      <QueryError error={query.error} />
      <div className="card">
        {query.data?.items.map((i) => (
          <div className="plan-row" key={i.id}>
            <h3>
              #{i.id} · {labels[i.incident_type] ?? i.incident_type} ·{" "}
              {i.status}
            </h3>
            {i.task_id && (
              <Link to={`/tasks/${i.task_id}`}>查看任务 #{i.task_id}</Link>
            )}
            <pre>{JSON.stringify(i.detail, null, 2)}</pre>
            {actions.operate && i.status === "open" && (
              <div className="actions">
                {(i.incident_type === "snapshot_mismatch"
                  ? [["resync_snapshot", "重同步快照"]]
                  : [
                      ["retry_collect", "真实补采"],
                      ["reparse", "真实重解析"],
                      ["mark_invalid", "标记无效"],
                    ]
                ).map(([action, title]) => (
                  <Button
                    variant="secondary"
                    key={action}
                    disabled={actions.busy}
                    onClick={() =>
                      window.confirm(
                        `${title}会修改业务状态${["retry_collect", "reparse"].includes(action) ? "并可能产生真实 API 费用" : ""}，是否继续？`,
                      ) && actions.act(() => api.resolve(i.id, action), true)
                    }
                  >
                    {title}
                  </Button>
                ))}
              </div>
            )}
          </div>
        ))}
        {query.data?.items.length === 0 && (
          <p>没有符合条件的异常，不预埋故障数据。</p>
        )}
        <Pager data={query.data} page={page} setPage={setPage} />
      </div>
    </main>
  );
}
function Jobs({ actions }: { actions: Actions }) {
  const [page, setPage] = useState(1),
    [status, setStatus] = useState("");
  const query = useQuery({
    queryKey: ["jobs", page, status],
    queryFn: () => api.jobs(page, status),
    refetchInterval: 3000,
  });
  return (
    <main>
      <p className="muted">
        离开页面不取消任务；刷新后记录仍在。租约过期的执行由 Worker
        有界恢复，外部接口不承诺绝对只计费一次。
      </p>
      <select
        aria-label="执行状态"
        value={status}
        onChange={(e) => {
          setStatus(e.target.value);
          setPage(1);
        }}
      >
        <option value="">全部</option>
        {["queued", "running", "succeeded", "failed"].map((s) => (
          <option value={s} key={s}>
            {labels[s]}
          </option>
        ))}
      </select>
      <QueryError error={query.error} />
      <div className="card">
        {query.data?.items.map((j) => (
          <details key={j.id} open={j.status === "failed"}>
            <summary>
              <State value={j.status} /> {j.job_type} · {j.id} ·{" "}
              {when(j.created_at)} · {j.progress}%
            </summary>
            <p>
              提交人：{j.actor} · 执行次数：{j.attempts} · 完成：
              {when(j.finished_at)}
            </p>
            <p className="error-text">{j.error}</p>
            <pre>{JSON.stringify(j.result, null, 2)}</pre>
            {actions.operate && j.status === "failed" && (
              <Button
                disabled={actions.busy}
                onClick={() =>
                  window.confirm(
                    "重试可能重新调用外部 API 并产生费用，是否继续？",
                  ) && actions.act(() => api.retryJob(j.id), true)
                }
              >
                重试失败执行
              </Button>
            )}
          </details>
        ))}
        {query.data?.items.length === 0 && <p>暂无执行记录。</p>}
        <Pager data={query.data} page={page} setPage={setPage} />
      </div>
    </main>
  );
}
function Audits() {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["audits", page],
    queryFn: () => api.audits(page),
  });
  return (
    <main>
      <QueryError error={query.error} />
      <div className="card">
        {query.data?.items.map((a) => (
          <details key={a.id}>
            <summary>
              {when(a.created_at)} · {a.actor} · {a.action} · {a.target_type} #
              {a.target_id}
            </summary>
            <p>操作前</p>
            <pre>{JSON.stringify(a.before, null, 2)}</pre>
            <p>操作后</p>
            <pre>{JSON.stringify(a.after, null, 2)}</pre>
          </details>
        ))}
        {query.data?.items.length === 0 && <p>暂无审计记录。</p>}
        <Pager data={query.data} page={page} setPage={setPage} />
      </div>
    </main>
  );
}
function Users({ actions }: { actions: Actions }) {
  const query = useQuery({ queryKey: ["users"], queryFn: api.users });
  const [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [role, setRole] = useState("viewer");
  return (
    <main>
      <QueryError error={query.error} />
      <form
        className="card form-grid"
        onSubmit={async (e) => {
          e.preventDefault();
          if (
            await actions.act(() =>
              api.save("users", { username, password, role }),
            )
          ) {
            setPassword("");
            setUsername("");
          }
        }}
      >
        <h2>分配团队账号</h2>
        <Field label="新账号">
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
            minLength={3}
            maxLength={80}
            autoComplete="off"
          />
        </Field>
        <Field label="初始密码（至少 12 字符）">
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={12}
            maxLength={256}
            autoComplete="new-password"
          />
        </Field>
        <Field label="权限">
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            {["viewer", "operator", "admin"].map((r) => (
              <option value={r} key={r}>
                {labels[r]}
              </option>
            ))}
          </select>
        </Field>
        <Button type="submit" disabled={actions.busy}>
          创建账号
        </Button>
      </form>
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>账号</th>
              <th>权限</th>
              <th>状态</th>
              <th>管理</th>
            </tr>
          </thead>
          <tbody>
            {query.data?.map((u) => (
              <tr key={u.id}>
                <td>{u.username}</td>
                <td>
                  <select
                    aria-label={`${u.username} 权限`}
                    value={u.role}
                    disabled={actions.busy}
                    onChange={(e) =>
                      window.confirm(
                        "修改权限将使该账号的现有会话失效，是否继续？",
                      ) &&
                      actions.act(() =>
                        api.save(
                          "users",
                          { role: e.target.value, enabled: u.enabled },
                          u.id,
                        ),
                      )
                    }
                  >
                    {["viewer", "operator", "admin"].map((r) => (
                      <option value={r} key={r}>
                        {labels[r]}
                      </option>
                    ))}
                  </select>
                </td>
                <td>{u.enabled ? "启用" : "禁用"}</td>
                <td>
                  <Button
                    variant="secondary"
                    disabled={actions.busy}
                    onClick={() =>
                      actions.act(() =>
                        api.save(
                          "users",
                          { role: u.role, enabled: !u.enabled },
                          u.id,
                        ),
                      )
                    }
                  >
                    {u.enabled ? "禁用" : "启用"}
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="small muted">服务端禁止禁用或降级最后一名管理员。</p>
      </div>
    </main>
  );
}
