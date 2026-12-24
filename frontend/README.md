# AI 数据采集与分析工作台（前端）

React + Vite + TypeScript 单页工作台，白底「巡检台账」视觉：指标台账条、证据荧光笔高亮、印章红只标异常。组件层：Tailwind CSS v4（utilities 与设计 token 共存）+ shadcn/ui 风格组件（`src/components/ui.tsx`，Radix Select/Progress/Separator + cva）+ Lucide 图标；数据层 TanStack Query（总览/健康缓存与失效）；任务表 TanStack Table（列定义、当前页排序，服务端分页）；图表 Recharts（漏斗/平台提及率，`React.lazy` 拆包）。

## 运行

```bash
npm install
npm run dev    # http://localhost:5173，/api 代理到 http://localhost:8000
npm run build  # tsc 类型检查 + 生产构建到 dist/
```

后端需先启动在 8000 端口（见 `../backend`）。所有数据来自真实 `/api/v1`，无前端假数据；后端未启动时页面明确提示连接失败。

## 页面

- 总览：应有/有效完成/异常/完成率/提及率/推荐率（脚注写明分母口径）、按平台提及率对比（带分子/分母可复算）、品牌/产品/平台/日期筛选、「加载测试数据」「运行巡检」（异步 job 轮询进度）。
- 任务列表：业务键、资产、平台、日期、提问、执行/分析/健康三维状态、尝试次数、最近失败原因；状态筛选与分页。
- 任务详情：原始回答中证据原文荧光笔高亮（证据非子串时明确警告）、结构化结论、引用链接、attempt 历史时间线、历次解析对比、重新解析（mock/live）、补采重试。
- 异常中心：incident 按类型分组，修复动作（补采/重解析/标记无效/重同步快照），展示修复前后状态。

写操作均带 `Idempotency-Key` 并禁用按钮防重复点击；失败展示后端 message。
