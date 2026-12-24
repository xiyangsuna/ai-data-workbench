# 团队版依赖与借用决策

日期：2026-12-24。替代原有 8 小时笔试/144 条回放数据约束下的选型说明；当前行为以代码和 README 为准。不用未复核的 stars 或“已集成”计划项作为事实。

## 已实际采用

| 依赖 | 用途 | 取舍 |
|---|---|---|
| FastAPI / Pydantic | API、权限依赖、严格导入 schema | 复用既有技术栈，不手写 HTTP 解析 |
| SQLAlchemy / psycopg | 关系模型、PostgreSQL、SQL 聚合与分页 | 团队部署 PostgreSQL，本地单 Worker 测试 SQLite |
| Alembic | 固定数据库迁移，空库与旧库升级 | 不再用 create_all 冒充生产 schema 升级 |
| httpx | 官方平台与真实分析协议 | 固定接口/服务端管理员端点、有界重试和脱敏错误；MockTransport 仅在 tests |
| argon2-cffi | 密码哈希 | 不存明文，不自造密码哈希算法 |
| python-multipart | 有限 CSV/JSON 上传 | 仅原文导入，严格字段/行数/体积限制 |
| tzdata / zoneinfo | Windows 与容器业务时区 | UTC 存储、业务时区计算计划与截止 |
| React / React Router | 组件与 URL 页面/详情直达 | 不再靠 view 状态维持页面路由 |
| TanStack Query | 查询缓存、刷新与任务状态 | 不持久化密钥或会话 Cookie 到 localStorage |
| Radix / cva / Lucide / Tailwind | 现有 UI 原语、按钮与台账视觉 | 保留既有界面体系，不引入另一套大组件库 |
| Recharts | 懒加载任务流程图 | 精确平台值提供表格，未生成虚构图表数据 |
| Docker / PostgreSQL / Nginx | 本地团队部署形态 | 服务分离、同源代理；真实容器验收仍需启动 Docker 引擎 |

依赖版本范围与锁文件见 `backend/requirements.txt`、`frontend/package-lock.json`。前端有 npm 锁文件，后端目前是范围依赖，生产发布前应生成受审计的精确版本锁并固定镜像 digest；不能把范围文件当作可重复生产发布保证。

## 自研薄层

- 官方协议适配、数据来源元信息与证据验证；不做第三方平台网页爬虫。
- SQLAlchemy Job 表＋独立 Worker，PostgreSQL SKIP LOCKED/事务锁领取、租约和唯一 active_key；复用既有任务与审计模型，不引入额外 broker。
- 业务计划、实际时钟巡检、四类修复动作；保留数据库中的真实状态与历史。
- 会话存储与角色/CSRF边界，用成熟 Argon2 存密码；不扩展为自建 OAuth/SSO 框架。

## 本轮未引入

- Celery/Redis/Temporal/Kubernetes：小团队目标没有必要增加基础设施；当前数据库队列需要 PostgreSQL 并发实测，不能宣称适合无限规模。
- Instructor/tenacity/respx：当前使用 httpx＋Pydantic/显式校验与有限重试；不要文档宣称不存在的依赖已集成。
- LangChain/多 Agent：本轮为固定真实数据工作流，没有模型自主调用任意工具需求。
- 浏览器平台采集：官方 API 与用户数据导入已确认，不冒充网页端结果。
- 自动告警、计费、SSO/MFA、自动备份轮换和多租户：仍属明确未实现边界。

## 验证约束

测试 HTTP 替身只是协议与错误行为验证，不能当成真实平台结果。Docker 配置验证不是镜像构建/容器运行验证；SQLite通过不是 PostgreSQL 通过。本机目前没有接口密钥、Docker 引擎未运行，生产发布前必须完成外部小额调用、并发、备份恢复及真实浏览器闭环验收。
