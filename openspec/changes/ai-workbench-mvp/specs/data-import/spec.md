# 真实数据接入

## ADDED Requirements

### Requirement: 原始回答导入
系统 SHALL 接受 UTF-8 CSV/JSON 原文、已存在业务 ID、平台/日期/带时区采集时间及来源声明，先预校验再确认导入；拒绝预制分析/指标，来源标记 imported，不宣称独立认证来源真实性。

#### Scenario: 无效行拒绝整批
- WHEN 一行引用不存在资产或含额外分析结论字段
- THEN 返回行号错误，整批没有业务数据写入

#### Scenario: 重复记录
- WHEN 同一规范化原文记录再次导入
- THEN 不重复创建 Task/Attempt，也不覆盖历史

### Requirement: 官方平台采集
系统 SHALL 只调用配置并启用的官方平台接口，保留原文、实际模型、引用与响应元信息；不能把 API 回答称为网页端回答。

#### Scenario: 未配置平台
- WHEN 没有密钥或平台已停用
- THEN 拒绝采集，不能生成离线回答或假引用

### Requirement: 历史隔离
系统 SHALL 保留旧数据库数据，来源未知/模拟记录标记 legacy，默认不进入真实指标。

#### Scenario: 旧库升级
- WHEN 对已有演示记录进行迁移
- THEN 原文与历史仍在，真实任务列表和统计不包含 legacy
