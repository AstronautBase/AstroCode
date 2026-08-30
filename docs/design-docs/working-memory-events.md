# WorkingMemory 事件模型设计决策

**日期**：2026-08-30  
**状态**：已实现

## 问题

旧 `WorkingMemory` 的 `completed_steps` 和 `failed_attempts` 是字符串列表，语义缺失，LLM 无法从 system prompt 中知道哪些文件被改动、测试是否通过。`key_decisions` 字段从不被填充。

## 决策

采用事件日志（`events: list[WorkingEvent]`）加派生快照（`changed_files`、`verification_status`、`last_test`）的双层结构：

- **事件日志**：细粒度操作记录，上限 50 条，超限淘汰旧事件
- **快照字段**：持久化当前状态，不随事件淘汰而丢失

## 关键约束

- `update()` 签名保持不变（`tool_name, tool_args, result`），兼容 `AgentLoop._execute_tool_calls` 无需修改
- `emit()` 是统一写入路径，`update()` 内部也调用 `emit()`
- 旧 Session JSON（含 `completed_steps`）通过 `from_dict()` 自动迁移

## 未实现

- 事件持久化到独立存储（当前跟随 Session JSON 序列化）
- 事件流式推送到 TUI（当前只在循环结束后展示摘要）
