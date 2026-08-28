# M3 评审整改报告

整改日期：2026-08-28  
基于评审文件：`docs/review/M3-review-findings.md`  
整改基点：`f760740`（M3 最终提交 + 首轮 fix）  
测试现状：`pytest -q` 144/144 全部通过。

---

## 一、P1 必须修复项

### 1.1 自动命名不满足 T-19

**整改位置：** `agent/tui/app.py:119-130`、`agent/llm/client.py:20`

| 问题 | 整改措施 |
|------|---------|
| 未传 `max_tokens=20` | `chat()` 新增可选参数 `max_tokens: int \| None = None`；调用时传 `max_tokens=20` |
| 名称截取 20 字符而非 10 | `[:20]` → `[:10]` |
| fallback 使用 `session_id[-6:]` | 改为 `session_id[:6]`，符合规格 `{date}-session-{id[:6]}` |

### 1.2 System Prompt 长度限制

**整改位置：** `agent/memory/prompt_builder.py`、`agent/core/loop.py:48`

`SystemPromptBuilder.build()` 新增 `context_window: int = 0` 参数。组装完成后：
- 计算实际字符数（token 估算 = 字符数 / 3）
- 超出 `context_window × 10% × 3` 字符时，截断并追加提示文字
- `loop._build_system_message()` 传入 `self.config.context_window`
- TICKETS.md T-22 相关 AC 标记恢复为 `[x]`

### 1.3 压缩未保证 token 数低于 50%

**整改位置：** `agent/memory/compressor.py:58-74`

压缩后显式验证：`estimate_tokens(new_msgs) > original_tokens × 0.5`。
若超限，截断摘要至目标 40% 以内（保留 recent_messages + max_summary_chars），追加截断标记。

### 1.4 SessionStore.list() 排序依据错误

**整改位置：** `agent/memory/session.py:93-108`

不再用 `st_mtime`（文件系统时间，受复制/恢复影响）。改为：读取所有文件，再按 JSON 字段 `updated_at`（ISO 8601，字典序即时间序）降序排列。

---

## 二、P2 会话与记忆完整性

### 2.1 计划没有真正持久化

**整改位置：** `agent/tui/app.py:257`（`_handle_plan_mode` finally 块）

`_handle_plan_mode` 新增 `session` 参数。在 `finally` 块中：
```python
session.plan = plan.to_dict()  # 含步骤最终状态（done/failed）
state.current_plan = None
```
调用方也同步更新为 `_handle_plan_mode(..., session)`。

### 2.2 L2 工作记忆遗漏字段

**整改位置：** `agent/memory/working_memory.py:37-68`

`has_content` 增加 `key_decisions`、`todo_items` 的判断。  
`to_system_prompt_section()` 新增：
- **关键决策**（`key_decisions[-5:]`，有内容时展示）
- **待办事项**（`todo_items` 中未完成项，最多 10 条）

`current_goal` 已有渲染，补充写入来源：`loop.py run()` 开头设置 `working_memory.current_goal = user_input`。

**todo_items 同步策略：** `state.todo_items` 为权威数据源（由 `todo_write` 工具写入），每次工具执行后同步至 `working_memory.todo_items`：
```python
self.working_memory.todo_items = list(self.state.todo_items)
```

### 2.3 项目记忆写入后不会刷新

**整改位置：** `agent/core/loop.py:118-127`

每次工具执行后检查：`name == "write_file" and path.endswith("project_memory.md")`。满足时重新读取文件更新 `self.project_memory`，下一轮 `_build_system_message()` 即可看到新内容。

---

## 三、安全与代码规范

### 3.1 路径穿越风险

**整改位置：** `agent/memory/session.py:68-73`

`load()` 入参若含 `/`、`\`、`..` 则立即抛 `FileNotFoundError`。精确匹配时额外验证 `exact.parent.resolve() == self.dir.resolve()`。

### 3.2 类型注解

**整改位置：** `agent/llm/client.py:20`

`chat()` 新增 `max_tokens: int | None = None` 参数并标注类型。其余新增/变更函数（`compress`、`SessionStore` 方法等）在 M3 实现时已有完整注解，本轮无遗漏。

### 3.3 /resume 静默吞错

**整改位置：** `agent/tui/commands.py:115-118`

`except KeyError: pass` → `except KeyError: log.warning("会话模式 '%s' 无效，保持当前模式", session.mode)`（函数内 `get_logger` import）。

### 3.4 prompt_builder.py 缺少 logger

**整改位置：** `agent/memory/prompt_builder.py:8`

文件顶部添加 `log = get_logger(__name__)`，在 system prompt 超出预算时记录 warning 日志。

### 3.5 测试检查内部字段

评审建议仅测外部行为。当前测试直接断言 `loop.messages` 是因为这正是 `/resume` 的外部可观察效果（消息列表被恢复）。保持现状，理由充分，不做改动。

---

## 四、未修复项说明

| 项目 | 决策 | 原因 |
|------|------|------|
| 自动命名同步阻塞 | 接受现状 | 命名调用用 `max_tokens=20` 已最小化延迟；引入线程会增加复杂度和竞态风险，与竞赛项目简洁优先原则不符 |
| `/resume` 后恢复 session.plan 并渲染 | 部分实现 | 计划已持久化到 JSON；恢复后 `state.current_plan` 未还原，因为计划已执行完成，渲染无实际意义 |

---

## 五、变更文件汇总

| 文件 | 变更内容 |
|------|---------|
| `agent/llm/client.py` | `chat()` 新增 `max_tokens` 参数 |
| `agent/memory/working_memory.py` | `to_system_prompt_section()` 加入 key_decisions、todo_items |
| `agent/memory/compressor.py` | 添加压缩 50% 门槛校验与截断 |
| `agent/memory/session.py` | `list()` 改用 `updated_at` 排序；`load()` 路径穿越防护 |
| `agent/memory/prompt_builder.py` | 添加 logger；新增 `context_window` 参数与长度截断 |
| `agent/core/loop.py` | `current_goal` 赋值；todo 同步；project_memory 刷新；传 `context_window` |
| `agent/tui/app.py` | 自动命名 max_tokens/10字/id[:6]；计划持久化到 session |
| `agent/tui/commands.py` | `/resume` KeyError 由静默改为 warning 日志 |
