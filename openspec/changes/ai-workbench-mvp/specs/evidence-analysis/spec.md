# 真实证据分析

## ADDED Requirements

### Requirement: 真实模型分析
系统 SHALL 对真实来源原始回答调用已配置真实模型，保存模型/版本/时间和每次分析，校验 evidence 为原文子串、citation 为采集来源子集及结论逻辑；运行时不提供 Mock 模式。

#### Scenario: 未配置分析
- WHEN 没有分析接口配置
- THEN 明确不可分析，可以仅保存导入原文，不生成结论或有效完成

#### Scenario: 证据校验失败
- WHEN 证据非原文子串或引用越界
- THEN 保留失败分析与原文，任务不进入有效完成

#### Scenario: 新分析失败
- WHEN 当前 attempt 的最新分析失败
- THEN 不能回退使用旧成功分析掩盖失败
