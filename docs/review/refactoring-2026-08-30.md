# M4-M5 Review 整改记录

整改日期：2026-08-30  
评审文件：`docs/review/M4-M5-review-findings.md`  
整改范围：所有 P1 问题，部分 P2 问题（由本轮完成）

---

## Standards 整改

### S-1：grep 静默吞异常（P1）

**问题**：`_search_file()` 捕获所有异常后返回 `[]`，调用方误认为"无匹配"。

**整改**：`_search_file()` 改为直接抛异常；`handler()` 逐文件捕获并收集失败列表。
- 有匹配 + 有失败文件 → `status=ok`，输出附带 `[以下文件读取失败]` 段落
- 全部文件均失败 → `status=error`

**文件**：`agent/tools/grep_tool.py`

---

### S-2：LLM API 异常类型不符合契约（P1）

**问题**：`client.py` 包装异常为内置 `RuntimeError`；`loop.py` 本地定义 `LLMError` 无法被客户端使用。

**整改**：
- `LLMError` 移至 `agent/llm/client.py`（定义紧邻 `LLMClient`）
- `client.py` 三处 `RuntimeError` → `LLMError`
- `loop.py` 删除本地 `LLMError`，改为 `from agent.llm.client import LLMClient, LLMError`
- `tui/app.py` 更新导入来源

**文件**：`agent/llm/client.py`、`agent/core/loop.py`、`agent/tui/app.py`

---

### S-3：缺少 `tool_call.id` 导致 KeyError（P1）

**问题**：`_execute_tool_calls()` 在 `_parse_tool_call()` 成功后直接使用 `tc["id"]`，模型返回缺失 id 时 KeyError 终止循环。

**整改**：`tc_id = tc.get("id") or f"call_{name}"`，用 fallback id 继续处理。

**文件**：`agent/core/loop.py:144`

---

### S-4：计划编辑器绕过 pathlib / 不检查退出码（P1）

**问题**：用 `NamedTemporaryFile` + `os.environ` 拼接流程，编辑器非零退出码被静默忽略。

**整改**：
- 改用 `tempfile.mkstemp()` + `Path` 管理临时文件生命周期
- 平台默认编辑器：Windows 用 `notepad`，否则用 `vi`
- 捕获并显示 `RuntimeError`（非零退出码）和 `FileNotFoundError`（编辑器不存在）

**文件**：`agent/tui/app.py:_handle_plan_mode`

---

### S-5：上下文压缩不保证 ≤ 50%（P1）

**问题**：截断摘要后未再次验证；当 recent_messages 本身已超预算时仍超标。

**整改**：截断摘要后重新估算；若仍超 50%，将 recent 窗口从 10 条缩至 5 条并记录 warning。

**文件**：`agent/memory/compressor.py`

---

## Spec 整改

### P-1：ESC 取消当前轮次（T-23 P1）

**问题**：运行中 Ctrl+C 直接调用 `pt_app.exit()`，退出整个 TUI。

**整改**（用户要求使用 ESC 而非 Ctrl+C）：
- `AgentLoop` 新增 `_cancel_event: threading.Event` 和 `cancel()` 方法
- `run()` 每步开头检查 `_cancel_event.is_set()`，触发时提前返回并清事件
- `_make_keybindings()` 新增 `@kb.add("escape", filter=Condition(lambda: self._is_running))`，运行中按 ESC 调用 `loop.cancel()` 并显示提示
- Ctrl+C 保持原行为（清空输入框或退出）
- `docs/TICKETS.md` T-23 AC 同步更新

**文件**：`agent/core/loop.py`、`agent/tui/app.py`、`docs/TICKETS.md`

---

### P-2：嵌套深度保护失效（P1）

**问题**：子 agent 复用父 registry（含 `current_depth=0` 的闭包），孙级 agent 绕过 `MAX_DEPTH=2` 检查。

**整改**：
- `ToolRegistry` 新增 `without(*names)` 方法，返回移除指定工具的副本
- `SubagentRunner.run()` 用 `child_registry = self.registry.without("dispatch_subagent")`；子 agent 不能继续派发

**文件**：`agent/tools/registry.py`、`agent/subagent/runner.py`

---

### P-3：ask 模式下 subagent 绕过写操作确认（P1）

**问题**：`SubagentRunner.run()` 强制 `Mode.AUTO`，且无 `confirm_callback`。

**整改**：
- `SubagentRunner` 新增 `parent_state`（读取运行时 mode）和 `confirm_callback` 字段
- `run()` 用 `parent_state.mode` 初始化子 `AgentState`，并将 `confirm_callback` 传入 `AgentLoop`
- `dispatch_subagent.make_handler()` 新增 `parent_state` / `confirm_callback` 参数并透传至 `SubagentRunner`
- `_build_registry()` 新增 `confirm_ref`（长度为 1 的列表），`run()` 在 app 创建后将回调写入；子 agent 通过 `lambda p: confirm_ref[0](p)` 延迟绑定

**文件**：`agent/subagent/runner.py`、`agent/tools/dispatch_subagent.py`、`agent/tui/app.py`

---

### P-4：父子 agent 使用不同 LLMClient 实例（P1）

**问题**：`_build_registry` 单独创建 LLMClient 传给 dispatch handler，`AgentLoop.__init__` 也自建一个，两者不同实例。

**整改**：
- `AgentLoop.__init__` 新增可选 `llm_client: LLMClient | None` 参数；非 None 时直接使用
- `_build_registry()` 新增 `llm_client` 参数；传入时共享，否则自建（向后兼容）
- `run()` 统一创建 `shared_llm = LLMClient(config)` 并传给 registry 和 AgentLoop

**文件**：`agent/core/loop.py`、`agent/tui/app.py`

---

## 代码精简（同期完成）

见 `docs/review/refactoring-2026-08-29.md`：删除 `stream.py` stub、移除未使用的 `log` 声明、`SystemPromptBuilder` 类壳 → 模块级函数、`to_dict/from_dict` boilerplate 简化、`get_logger` 包装删除。

---

## 未整改项（评审遗留）

| 条目 | 原因 |
|------|------|
| P1 类型标注不完整 | 涉及所有公开函数，计划作为独立 ticket 补齐 |
| P2 测试检查内部实现 | 待重构测试，不影响功能 |
| P2 Skill/目录扫描隐藏配置错误 | 下一轮整改 |
| P2 命令状态变更未立即持久化 | 下一轮整改 |
| P2 dispatch_subagent 展示格式 | 下一轮整改 |
| P2 宽字符折行 | 下一轮整改 |
| P2 SkillEntry.path 语义 | 下一轮整改 |
| P2 子 agent todo 泄漏 | 下一轮整改 |
| P2 whitespace hygiene | 下一轮整改 |
