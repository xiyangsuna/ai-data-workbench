# GitHub 借用决策 — AI 数据采集与分析工作台（笔试项目）

> 日期：2026-12-24 · 数据来源：GitHub API 实时查询（stars / license / pushed_at，2026-12-24 当日）
> 原则（铁律）：有成熟开源就直接集成，绝不重复造轮子；自研只写薄适配层；借用决策落文档。
> 约束前提（决定「集成还是只学」的标尺，来自 `docs/design-2026-12-24.md`）：
> 1. **约 8 小时开发、72 小时提交**，评审本地一键可跑（SQLite 零依赖优先），新增常驻进程/中间件 = 评审跑不起来 = 直接扣分。
> 2. **不爬第三方 AI 平台**：ChatGPT/Gemini/Perplexity 仅为维度标签，数据源是 seed_all.json 离线回放 + recovery_fixtures 补采。任何爬虫/浏览器自动化框架一律不用。
> 3. 数据量 144 个逻辑任务；扩展到 10 万条/天只写设计说明，不编码。
> 4. 已有实现：FastAPI + SQLAlchemy + Pydantic + httpx（backend），React + Vite + TypeScript 手写 CSS（frontend），状态机/巡检/校验链在 `backend/app/services.py`、`analyzer.py`。借用不得触发推倒重写，只做增量替换薄层。

## 0. 结论速览

| 领域 | ✅ 直接集成（本期） | 📖 只学设计（不引入依赖） | ❌ 明确不用 |
|---|---|---|---|
| 数据源采集/连接器（离线回放） | respx（测试层回放 httpx）、Pydantic（已集成，导入校验） | dlt、Airbyte、Meltano/Singer、VCR.py | Scrapy/Crawl4AI/Playwright 等一切爬取第三方 AI 平台的方案 |
| 任务队列 | 无新增（保留 DB job 表）；APScheduler 仅当要演示定时巡检时集成 | Huey、Procrastinate、Celery、Temporal | RQ/arq/Dramatiq（需 Redis 或许可证/活跃问题，见 §2） |
| 状态机 | 无新增（DB 三维状态 + 服务层迁移守卫） | python-statemachine、transitions、XState | viewflow（AGPL-3.0） |
| 巡检 | 无新增（确定性规则引擎自研薄层） | Great Expectations、Healthchecks、Uptime Kuma | Soda Core（已转 Elastic License 2.0） |
| AI 结构化解析 | Pydantic 结构化输出（已集成）；Instructor（Live 演示时集成）；tenacity（Live 调用重试） | Guardrails AI、Outlines、Pydantic AI | LangChain（过重，题目明确不上多 Agent 编排） |
| 前端组件 | TanStack Query、Recharts | shadcn/ui、Radix、Ant Design、MUI、ECharts、Tailwind、TanStack Table | —（无许可证雷区，取舍纯看工时/体积） |

一句话：**本期新增依赖只加 3 个前端/测试薄件（TanStack Query、Recharts、respx）+ Live 时 2 个后端薄件（Instructor、tenacity）**；其余成熟项目全部「学其设计、写进 ≤2 页设计说明的扩展路径」，不为 144 条数据引入平台级依赖。

## 1. 数据源采集 / 连接器（离线回放，不爬第三方 AI 平台）

题目明确「不要求自行爬取第三方 AI 平台」。连接器的正确形态是：**统一 Connector 接口 + 离线回放实现**（seed 文件 / recovery_fixtures 作为数据源），未来真实接入时换实现不换接口。

| 项目 | Stars | 许可证 | 最近推送 | 决策 | 理由 |
|---|---|---|---|---|---|
| [dlt-hub/dlt](https://github.com/dlt-hub/dlt) | 6,244 | Apache-2.0 | 2026-12-24 | 📖 只学 | Python 数据加载库，source/resource/destination 分离 + schema 推断 + 增量状态（state）设计正是 Connector 抽象的范本。但为单个 seed_all.json 引入整套 pipeline 框架过重，且会掩盖笔试要考的「主键关联/空字段/重复记录」手工校验。学：连接器接口分层、增量游标写进设计说明的 10 万条/天扩展。 |
| [airbytehq/airbyte](https://github.com/airbytehq/airbyte) | 22,561 | Elastic License 2.0（ELv2，非 OSI 开源） | 2026-12-24 | 📖 只学 | 连接器协议（catalog / state / record 消息流）是行业参照，设计说明可引用其 Connector 协议思路。但平台级部署（多容器）与 ELv2 许可证（禁止托管竞品服务）都不适合笔试集成。 |
| [meltano/meltano](https://github.com/meltano/meltano) | 2,706 | MIT | 2026-12-24 | 📖 只学 | Singer tap/target 规范的现代实现。学 tap（抽取）/target（落库）解耦与 state 书签机制，作为「未来接真实平台官方 API」的接口设计依据；本期不引入。 |
| [kevin1024/vcrpy](https://github.com/kevin1024/vcrpy) | 3,028 | MIT | 2026-12-22 | 📖 只学（概念） | HTTP 录制/回放 cassette 是「离线回放」的经典形态：真实响应录一次、之后确定性回放。本项目的 seed/recovery_fixtures 本质就是业务层 cassette——在 README/设计说明中用这个概念解释离线回放的合法性与可复现性，不必引入库本身（数据源已是文件而非 HTTP）。 |
| [lundberg/respx](https://github.com/lundberg/respx) | 847 | BSD-3-Clause | 2026-07-21 | ✅ 直接集成（dev 依赖） | 专为 httpx 设计的 mock/回放库，与现有 `analyzer.py` 的 httpx Live 调用同栈。用途：测试层回放录制的 LLM 响应，验证结构化解析与证据校验链，零密钥可跑 CI。活跃度一般（半年未推送）但功能面小而稳定，锁定版本即可；风险可控因为只进 tests。 |
| [getsentry/responses](https://github.com/getsentry/responses) | 4,343 | Apache-2.0 | 2026-12-18 | ❌ 不用 | requests 生态的回放库，本项目用 httpx，respx 更贴合，不重复引入。 |
| Scrapy / Crawl4AI / Playwright 爬取方案 | — | — | — | ❌ 明确不用 | 题目明示不爬第三方 AI 平台；且涉及平台 ToS/登录态/反爬，笔试场景纯属自找风险。连接器只对接官方 API（未来）与离线数据包（本期）。 |

**薄适配层（自研部分）**：`Connector` 协议（`fetch(task) -> CollectionRecord`）+ `OfflineReplayConnector`（读 seed/fixtures）两个小文件即可，接口形状借 dlt 的 source/resource 与 Airbyte 的 state 概念；导入校验用已集成的 Pydantic（30,312 stars，MIT，2026-12-22 推送）做 schema 校验，唯一约束/幂等靠 SQLAlchemy（12,375 stars，MIT）+ task_key 唯一键兜底。

## 2. 任务队列

现状：DB job 表 + 状态落库（设计稿 §3/§6）。144 条任务、评审零依赖一键跑，是压倒一切的约束——**任何需要 Redis/RabbitMQ/独立 worker 进程的队列本期都不集成**，只写进设计说明的扩展路径（题目设计说明第 1 问正好要答这个）。

| 项目 | Stars | 许可证 | 最近推送 | 决策 | 理由 |
|---|---|---|---|---|---|
| [coleifer/huey](https://github.com/coleifer/huey) | 6,086 | MIT | 2026-12-22 | 📖 只学（第一升级路径） | 少数支持 **SQLite 后端**的成熟队列，与本项目零依赖定位最契合。若后续要把 job 表换成真队列，Huey 是首选候选；本期不换的原因：仍需独立 consumer 进程，评审启动步骤 +1，且现有 job 表已满足幂等键/进度/失败追查。学：任务重试退避、结果存储、周期任务的 API 形状。 |
| [procrastinate-org/procrastinate](https://github.com/procrastinate-org/procrastinate) | 1,493 | MIT | 2026-12-22 | 📖 只学 | PostgreSQL 原生队列（`FOR UPDATE SKIP LOCKED` + LISTEN/NOTIFY），是「DB 队列」路线的教科书实现。学其领取任务的 SQL 模式写进设计说明（10 万条/天时 PG 队列先行、再拆 broker）；本期 SQLite 优先故不集成。 |
| [celery/celery](https://github.com/celery/celery) | 29,434 | BSD-3-Clause | 2026-12-22 | 📖 只学（扩展答卷） | 行业标准，但需 broker + worker 集群。设计说明写清：何时从 DB 队列迁 Celery（量级/隔离/重试语义触发条件），不编码。 |
| [temporalio/temporal](https://github.com/temporalio/temporal) | 25,253 | MIT | 2026-12-24 | 📖 只学（扩展答卷） | 持久化工作流（状态机 + 重试 + 补偿的终极形态），与本题「故障恢复」主题呼应。设计说明可作为远期演进提及；本期集成等于杀鸡用牛刀且部署极重。 |
| [rq/rq](https://github.com/rq/rq) | 10,717 | BSD-3-Clause | 2026-12-21 | ❌ 不用 | 必须 Redis，零依赖约束下出局；功能子集被 Huey/Celery 覆盖，无独特价值。 |
| [python-arq/arq](https://github.com/python-arq/arq) | 3,026 | MIT | 2026-04-16 | ❌ 不用 | 必须 Redis，且已 8 个月未推送，活跃度掉队。 |
| [Bogdanp/dramatiq](https://github.com/Bogdanp/dramatiq) | 5,346 | **LGPL-3.0** | 2026-11-10 | ❌ 不用 | 需 Redis/RabbitMQ，且 LGPL 对笔试交付物（可能被企业评审复用）是无谓的许可证负担。 |
| [agronholm/apscheduler](https://github.com/agronholm/apscheduler) | 7,797 | MIT | 2026-12-23 | ✅ 条件集成 | 进程内调度（AsyncIOScheduler），无 broker、随 FastAPI 同进程起。若演示要「定时自动巡检」而非只有手动按钮，集成它触发 `run_inspection`，约 20 行薄适配；只做手动巡检则不引入，避免无用依赖。 |

**薄适配层（自研部分）**：job 表领取/幂等/状态回写（已实现），SQL 领取模式借 Procrastinate 的 SKIP LOCKED 思路（PG 时启用，SQLite 靠单进程串行）。

## 3. 状态机

现状：执行/分析/健康三维分离状态存 DB，服务层守卫非法迁移返回 409（设计稿 §2.3/§5）。关键判断：**状态的真相在数据库行上，不在内存对象上**——重启/刷新后状态仍在是 P0 验收项。主流状态机库都是内存对象模型，强行套上反而要写一层 ORM 同步，8 小时内得不偿失。

| 项目 | Stars | 许可证 | 最近推送 | 决策 | 理由 |
|---|---|---|---|---|---|
| [fgmacedo/python-statemachine](https://github.com/fgmacedo/python-statemachine) | 1,348 | MIT | 2026-12-24 | 📖 只学 | 活跃维护、声明式 transition + guard + 条件迁移的写法干净。学：把迁移表写成显式声明数据（from/event/to/guard）而非散落 if-else，本项目服务层用同形状的迁移字典实现，非法迁移统一 409——借的是设计，不是依赖。 |
| [pytransitions/transitions](https://github.com/pytransitions/transitions) | 6,611 | MIT | **2025-09-11** | 📖 只学 | 曾经的事实标准，但已超 1 年未推送，活跃度亮红灯，新项目不应再押注。仅作迁移表设计的对照参考。 |
| [statelyai/xstate](https://github.com/statelyai/xstate) | 30,689 | MIT | 2026-12-24 | 📖 只学 | 前端状态机标杆。但本题纪律是「前端只发动作、状态以 API 返回为准，禁止前端假状态」，在前端再建一套状态机等于双真相源。学其状态可视化思路（如详情页 attempt 时间线），不引入。 |
| [viewflow/viewflow](https://github.com/viewflow/viewflow) | 2,872 | **AGPL-3.0** | 2026-12-13 | ❌ 不用 | Django 生态 + AGPL 强传染许可证，双重不合。 |

**薄适配层（自研部分）**：迁移声明表 + 守卫函数 + audit_log 留痕（已实现于 services.py），形状借 python-statemachine；若未来状态复杂度爆炸（多步补偿流），再评估 Temporal（见 §2）而非内存状态机库。

## 4. 巡检

现状：确定性规则巡检（缺失/失败/卡住/重复/证据不一致/快照差错/逾期，设计稿 §7），不用模型判定。巡检的本质是**数据质量断言 + 心跳超时判定**，成熟项目分别覆盖这两半，但都是平台级重量。

| 项目 | Stars | 许可证 | 最近推送 | 决策 | 理由 |
|---|---|---|---|---|---|
| [fivetran/great_expectations](https://github.com/fivetran/great_expectations)（原 great-expectations 组织已迁移） | 12,009 | Apache-2.0 | 2026-12-23 | 📖 只学 | 数据质量断言的行业参照：Expectation Suite（声明式期望集）+ Checkpoint + Data Docs。学：把巡检规则组织成声明式规则集（规则名/判定/产出 incident 类型一一对应成表），每条规则可单测——本项目 §7 规则表就是这个形状。集成本体过重（依赖树庞大、概念体系为数仓设计），144 条任务用不上。 |
| [sodadata/soda-core](https://github.com/sodadata/soda-core) | 2,477 | **Elastic License 2.0** | 2026-12-23 | ❌ 不用 | 已从 Apache 转 ELv2，非 OSI 开源；且同样是平台级工具。许可证先行排除。 |
| [healthchecks/healthchecks](https://github.com/healthchecks/healthchecks) | 10,645 | BSD-3-Clause | 2026-12-21 | 📖 只学 | Cron 心跳监控：ping / grace period（宽限期）/ 逾期告警语义，正是本题 stuck/overdue 判定的成熟范本。学：stuck 阈值与 overdue 宽限的判定分层（先标风险、过截止再升级），写进巡检规则注释与设计说明。 |
| [louislam/uptime-kuma](https://github.com/louislam/uptime-kuma) | 95,882 | MIT | 2026-12-24 | 📖 只学 | 状态页 UI 参照：异常中心/总览的健康状态呈现（分组、状态徽标、历史条）可借其信息组织方式；本体是独立监控服务，不集成。 |

**薄适配层（自研部分）**：规则表驱动的巡检引擎 + incident 幂等 upsert + 四种修复动作审计（已实现）；规则声明形状借 Great Expectations，超时语义借 Healthchecks。

## 5. AI 结构化解析

现状：统一 `Analyzer` 接口，Mock/Live 同签名，校验链 = JSON schema → evidence 子串 → citation 子集（设计稿 §9）。这是评分权重 20% 的模块，借用要借在「结构化输出可靠性」上，不能借成编排框架。

| 项目 | Stars | 许可证 | 最近推送 | 决策 | 理由 |
|---|---|---|---|---|---|
| [pydantic/pydantic](https://github.com/pydantic/pydantic) | 30,312 | MIT | 2026-12-22 | ✅ 已集成（深化用法） | 已是后端依赖。深化：`AnalysisOutput` 用 Pydantic 模型定义（替代手写 dict 校验），`model_json_schema()` 直接生成给 LLM 的输出 schema，校验失败的错误结构直接落 `validation_errors`。零新增依赖，结构化解析的根基。 |
| [567-labs/instructor](https://github.com/567-labs/instructor) | 14,208 | MIT | 2026-12-22 | ✅ 直接集成（Live 路径） | 在 OpenAI 兼容客户端之上做 Pydantic 结构化输出 + 校验失败自动带错误重试（reask），正是 Live 解析最易翻车的一环（模型输出不合 schema）。薄适配：只包 `live_analyze` 一处，Mock 路径与证据校验链不变；无密钥时不触发，README 注明。注意：Instructor 的重试只解决「格式合规」，evidence 子串/citation 子集校验仍由自研校验链把关，不可被它替代。 |
| [jd/tenacity](https://github.com/jd/tenacity) | 8,853 | Apache-2.0 | 2026-12-01 | ✅ 直接集成（Live 路径） | 声明式重试（指数退避/抖动/条件重试）小而稳。用途：Live API 的网络层重试（超时/429/5xx），与 Instructor 的格式重试分工明确。约 5 行装饰器，替代手写重试循环。 |
| [pydantic/pydantic-ai](https://github.com/pydantic/pydantic-ai) | 21,901 | MIT | 2026-12-24 | 📖 只学（备选） | Pydantic 官方 Agent 框架，结构化输出与依赖注入设计优秀，与现有栈同源。若 Instructor 与所用 OpenAI 兼容端点兼容性出问题，Pydantic AI 是第一备选；本期只学其 result_type/校验器设计，避免同时引入两个结构化层。 |
| [guardrails-ai/guardrails](https://github.com/guardrails-ai/guardrails) | 7,712 | Apache-2.0 | 2026-12-22 | 📖 只学 | 输出护栏/校验器生态。学：校验器链式组合与失败处置策略（reask/fix/exception 分级）的概念，对应本项目 validation_status 分级；本体依赖与 Hub 体系对单次解析过重。 |
| [dottxt-ai/outlines](https://github.com/dottxt-ai/outlines) | 16,067 | Apache-2.0 | 2026-12-01 | 📖 只学 | 约束解码（constrained decoding）保证本地模型输出必合 schema。学其原理写进设计说明（结构化可靠性三路线：约束解码 / 原生 structured outputs / 校验重试）；本项目走 API 路线，本地模型不在范围内，不集成。 |
| [openai/openai-python](https://github.com/openai/openai-python) | 32,441 | Apache-2.0 | 2026-12-23 | 📖 只学（经 Instructor 间接使用） | 官方 SDK 的 structured outputs（`response_format` + Pydantic）是原生路线。现有 httpx 直调 OpenAI 兼容端点可移植性更好（任意兼容厂商）；若锁定单一厂商，再切官方 SDK。Instructor 内部即基于它，等于间接借用。 |
| [langchain-ai/langchain](https://github.com/langchain-ai/langchain) | 151,136 | MIT | 2026-12-24 | ❌ 不用 | 题目与设计稿双重明示：不上多 Agent/编排框架。单次结构化解析引入 LangChain 是典型的过度设计信号，评审视角扣分。 |

**薄适配层（自研部分）**：Analyzer 接口、Mock 确定性抽取、证据校验链、mode/model/prompt_version 落库（已实现）；借来的只有「格式合规重试」与「网络重试」两个正交薄件。

## 6. 前端组件

现状：React 18 + Vite + TypeScript，手写 CSS（styles.css），`api.ts` 手写请求与轮询。前端评分看交互完整与状态真实，不看组件库堆料；借用目标是**异步状态管理与图表**两个手写易错点。

| 项目 | Stars | 许可证 | 最近推送 | 决策 | 理由 |
|---|---|---|---|---|---|
| [TanStack/query](https://github.com/TanStack/query) | 50,830 | MIT | 2026-12-23 | ✅ 直接集成 | 服务端状态管理事实标准：job 轮询（`refetchInterval` 按状态停）、缓存失效（修复/重解析后自动刷新总览与列表）、请求去重与防重复点击的加载态，正是本题 F 项「异步状态变化可见、重复点击不产生错误结果」的前端一半。替代 api.ts 手写轮询/刷新逻辑，薄适配约一个 QueryClient + 各视图 useQuery/useMutation。 |
| [recharts/recharts](https://github.com/recharts/recharts) | 27,959 | MIT | 2026-12-23 | ✅ 直接集成 | React 原生声明式图表，按平台提及率对比条形图（总览 P0 指标）几十行搞定，体积与心智负担都小于 ECharts。只用 BarChart 一件，不全家桶。 |
| [apache/echarts](https://github.com/apache/echarts) | 68,036 | Apache-2.0 | 2026-12-15 | 📖 只学（备选） | 功能最全的图表库，但单图场景体积偏大、命令式 option 配置与 React 声明式风格需桥接。若后续图表需求变复杂（多维下钻），再换 ECharts；本期 Recharts 足够。 |
| [shadcn-ui/ui](https://github.com/shadcn-ui/ui) | 131,457 | MIT | 2026-12-23 | 📖 只学 | 复制粘贴式组件（源码进仓库、无黑盒依赖）的理念极好，白底克制风也契合。但落地需先装 Tailwind + Radix 全套配置，8 小时预算里为已有手写 CSS 的页面整体迁移不划算。学：组件源码自有、按需取件的组织方式；个别徽标/卡片样式可参照其视觉规范手写。 |
| [radix-ui/primitives](https://github.com/radix-ui/primitives) | 19,862 | MIT | 2026-12-24 | 📖 只学 | 无样式可访问性原语（Dialog/Select/Tabs）。若详情抽屉/筛选下拉手写出现焦点管理问题，单取对应 primitive 集成（MIT、按件引入）；本期先手写，不预装。 |
| [ant-design/ant-design](https://github.com/ant-design/ant-design) | 100,731 | MIT | 2026-12-24 | 📖 只学（备选） | 中文企业后台的表格/筛选/分页开箱即用，与任务列表视图高度契合。未选原因：整库引入体积大、视觉风格强绑定、与现有手写页面混搭成本高。若任务列表交互（排序/筛选/分页）手写吃紧，Ant Design Table 是第一备选（或下行 TanStack Table）。 |
| [TanStack/table](https://github.com/TanStack/table) | 28,755 | MIT | 2026-12-23 | 📖 只学（备选） | 无头表格逻辑（排序/分页/筛选状态机），样式自有。与已集成的 TanStack Query 同家族；当前列表为服务端分页+筛选，手写足够，交互变复杂时再集成。 |
| [mui/material-ui](https://github.com/mui/material-ui) | 99,557 | MIT | 2026-12-24 | ❌ 不用 | 与 Ant Design 同类但更偏海外设计语言，本题无独特优势，不重复评估。 |
| [tailwindlabs/tailwindcss](https://github.com/tailwindlabs/tailwindcss) | 99,170 | MIT | 2026-12-09 | ❌ 本期不用 | 本身优秀，但引入 = 全站样式体系迁移，与 shadcn/ui 绑定评估后整体推迟到笔试之后；现有 styles.css 保持。 |

**薄适配层（自研部分）**：三视图布局、三维状态徽标、证据高亮、口径脚注（已实现/在建）；借来的只有服务端状态（Query）与图表（Recharts）两件。

## 7. 已集成基座（存量借用，记录在案）

| 项目 | Stars | 许可证 | 最近推送 | 用途 |
|---|---|---|---|---|
| [fastapi/fastapi](https://github.com/fastapi/fastapi) | 105,576 | MIT | 2026-12-22 | 后端 API 框架 |
| [pydantic/pydantic](https://github.com/pydantic/pydantic) | 30,312 | MIT | 2026-12-22 | 导入校验 + AI 输出 schema |
| [sqlalchemy/sqlalchemy](https://github.com/sqlalchemy/sqlalchemy) | 12,375 | MIT | 2026-12-17 | ORM，SQLite/PG 双兼容 |
| React / Vite / TypeScript | — | MIT | — | 前端基座（package.json 已锁定） |
| httpx | — | BSD-3-Clause | — | Live LLM 调用（OpenAI 兼容端点） |

## 8. 许可证红线汇总（评审/企业复用视角）

- **ELv2（非 OSI 开源，禁止托管竞品）**：Airbyte、Soda Core —— 只学设计，绝不集成进交付物。
- **AGPL-3.0（强传染）**：viewflow —— 不用。
- **LGPL-3.0**：Dramatiq —— 不用（且需 broker）。
- 其余候选均为 MIT / Apache-2.0 / BSD-3-Clause，集成无许可证障碍；Apache-2.0 需保留 NOTICE（如 dlt、tenacity、ECharts 若启用）。

## 9. 落地动作清单（按工时排序，均不改现有架构）

1. 前端：装 `@tanstack/react-query`，job 轮询与修复后刷新切到 Query（替代手写轮询）。
2. 前端：装 `recharts`，总览按平台提及率对比图（分母口径脚注不变）。
3. 测试：装 `respx`（dev），录制/回放 Live 解析响应，校验链测试零密钥可跑。
4. Live 演示前：装 `instructor` + `tenacity`，只包 `live_analyze`；Mock 路径零改动。
5. 可选：装 `apscheduler` 做定时巡检演示（不需要则跳过）。
6. 设计说明（≤2 页）引用：dlt/Airbyte 连接器协议（10 万条/天扩展）、Procrastinate→Celery→Temporal 队列演进、Great Expectations 规则集与 Healthchecks 宽限语义（巡检）、Outlines/Instructor 结构化可靠性路线对比。
7. 明确不做：爬取第三方 AI 平台、引入 broker/中间件、LangChain 编排、前端状态机双真相源、整站组件库迁移。

> 复核方式：上表 stars/许可证/推送日期为 2026-12-24 GitHub API 查询结果；Celery/RQ 许可证经仓库 LICENSE 原文核对为 BSD-3-Clause（API 返回 NOASSERTION），Airbyte/Soda Core 经 LICENSE 原文核对为 Elastic License 2.0，Great Expectations 组织已迁移至 fivetran。交付前如新增依赖，须在本文件补一行决策记录。
