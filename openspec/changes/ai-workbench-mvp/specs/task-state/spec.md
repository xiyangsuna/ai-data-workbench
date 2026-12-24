# 任务与执行状态

## ADDED Requirements

### Requirement: 三维状态
系统 SHALL 分离 execution/analysis/health，按当前 attempt 及当前最新通过校验的真实分析判断有效完成；非法操作不得改状态。

#### Scenario: 采集成功分析失败
- WHEN API 采集成功而分析失败
- THEN 保留 collected 原文和 analysis_failed，允许只重解析

### Requirement: 持久化执行
系统 SHALL 将任务与参数持久化到 Job，由独立 Worker 原子领取和心跳续租，active_key 避免同对象并行；API 重启不取消任务。

#### Scenario: Worker 中断
- WHEN 租约到期且尝试次数未超限
- THEN 可重领并保留历史，过期执行不得写入结果

#### Scenario: 有限恢复
- WHEN 达到恢复尝试上限
- THEN Job 失败而非无限重试，界面允许有费用确认的人工重试

### Requirement: 计划与限额
系统 SHALL 按业务时区每日生成任务，业务键含问题/资产/平台/日期，受每批/每日请求/并发限额保护。

#### Scenario: 同日重复执行计划
- WHEN 相同业务组合已生成
- THEN 不重复 Task 或自动提交重复采集
