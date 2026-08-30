# AstroCode 代码重构报告

重构日期：2026-08-29  
基线 commit：`7c1f15a`（T-23/T-24/T-25 完成后）  
重构范围：全库代码质量提升，不涉及功能变更  
测试验证：`pytest` 146 passed，无失败

---

## 一、重构总览

| 文件 | 主要问题 | 改动类型 |
|------|----------|----------|
| `agent/core/loop.py` | `run()` 过长（79 行），局部 import，职责混杂 | 提取私有方法 |
| `agent/tui/app.py` | 会话保存逻辑重复，`log` 定义在函数内，局部 `Path` 导入 | 提取辅助函数，模块化日志 |
| `agent/tui/commands.py` | handlers 字典在方法内每次重建，魔数，局部 logger | 类属性化，常量引用，模块级日志 |
| `agent/tools/grep_tool.py` | 错误信息混入搜索结果，嵌套循环 | 提取 `_search_file` |
| `agent/tools/todo_write.py` | if-elif 分发，重复 guard | 调度字典，内部函数 |
| `agent/tools/executor.py` | `DANGEROUS_PATTERNS` 键值重复，权限逻辑嵌套 | frozenset，提取权限方法 |
| `agent/plan/planner.py` | LLM 调用/解析/重试三合一，重试次数魔数 | 提取方法，类常量 |
| `agent/memory/compressor.py` | 魔数散落5处，`import dataclasses` 在函数末尾 | 命名常量，导入规范化 |
| `agent/memory/working_memory.py` | `_MAX_ITEMS` 与实际显示行数不一致 | 新增 `_RECENT_DISPLAY` 常量 |
| `agent/llm/client.py` | delta 累积逻辑8行内联，字典构造重复 | 提取静态/实例方法 |

---

## 二、逐文件变更详情

### 2.1 `agent/core/loop.py`

**问题**：`run()` 方法 79 行，混合了压缩检查、tool_call 解析、工具执行、记忆刷新四个职责；`import json` 和 `from pathlib import Path` 内嵌于方法体，违反模块规范。

**变更**：
- 将 `import json` 和 `from pathlib import Path` 移至文件顶部
- 提取 `_check_and_compress() -> None`：封装压缩触发逻辑
- 提取 `_parse_tool_call(tc: dict) -> tuple[str, dict]`：解析单个 tool_call，失败时抛 `ValueError`
- 提取 `_refresh_project_memory_if_needed(name, args, result) -> None`：write_file 后刷新 L3 缓存
- 提取 `_execute_tool_calls(tool_calls: list[dict]) -> None`：循环执行所有工具调用
- `run()` 方法缩减至 32 行，圈复杂度从 ~14 降至 ~5

**前后对比**：
```
重构前：run() 79 行，4层嵌套，4个职责
重构后：run() 32 行，2层嵌套，1个职责（主循环控制流）
         + 4个私有方法，每个单一职责
```

---

### 2.2 `agent/tui/app.py`

**问题**：
1. `log = get_logger(__name__)` 定义在 `run()` 函数内部（局部变量），内部匿名函数无法使用，导致出现 `from agent.core.logger import get_logger as _get_logger` hack
2. 会话持久化代码（7行）在 `_start_prompt_session` 中直接书写
3. `_handle_plan_mode` 中使用 `from pathlib import Path as _Path` 局部导入，而文件顶部已有 `from pathlib import Path`

**变更**：
- 将 `log = get_logger(__name__)` 提升为模块级变量
- 新增辅助函数 `_sync_session_state(session, state, loop) -> None`，统一会话状态同步
- 将 `_start_prompt_session` 中重复的7行赋值替换为 `_sync_session_state(session, state, loop)`
- 移除 `_handle_plan_mode` 中的 `from pathlib import Path as _Path`，改用顶部已导入的 `Path`
- 移除 `_get_logger` hack，改用模块级 `log`

---

### 2.3 `agent/tui/commands.py`

**问题**：
1. `dispatch()` 每次调用时在方法内部重建 handlers 字典（7个条目）
2. `_cmd_compact` 中硬编码数字 `10` 表示 RECENT_KEEP，与 compressor 模块不联动
3. `_cmd_resume` 中使用局部 `from agent.core.logger import get_logger as _get_logger`

**变更**：
- 添加模块级 `log = get_logger(__name__)`
- 将 handlers 字典提取为类属性 `_HANDLERS: dict[str, str]`（存储方法名字符串），`dispatch()` 改为 `getattr(self, method_name)(args)` 调用
- `_cmd_compact` 中的魔数 `10` 改为从 `agent.memory.compressor` 导入 `RECENT_KEEP`
- 移除局部 `_get_logger` hack，改用模块级 `log`

---

### 2.4 `agent/tools/grep_tool.py`

**问题**：`handler` 内联了「读文件→搜索→追加结果」的嵌套循环，文件读取失败时将错误字符串混入搜索结果列表，破坏了输出的语义一致性。

**变更**：
- 提取模块级私有函数 `_search_file(fp: Path, compiled) -> list[str]`
  - 匹配行正常追加结果
  - 读取失败仅调用 `log.warning`，返回空列表（不污染结果）
- `handler` 主体改为单行列表推导式

---

### 2.5 `agent/tools/todo_write.py`

**问题**：`make_handler` 返回的 `handler` 函数内有 if-elif 链分发4种 action，`if not items: return error` 重复3次。

**变更**：
- 在 `make_handler` 内定义4个内部函数：`_list_todos`、`_add_todos`、`_complete_todos`、`_remove_todos`，每个函数负责自己的 guard 检查
- `handler` 改为 `_dispatch` 字典 + `.get(action)` 查找，未知 action 走单一 else 分支

---

### 2.6 `agent/tools/executor.py`

**问题**：
1. `DANGEROUS_PATTERNS: dict[str, str]` 的键和值完全相同（如 `"rm ": "rm "`），语义为集合但使用了字典
2. `execute()` 方法中权限检查 if 嵌套深，ask 模式和 bash 安全检查混在一起

**变更**：
- `DANGEROUS_PATTERNS` 改为 `frozenset[str]`，去掉冗余的值部分
- 从 `execute()` 提取：
  - `_check_ask_mode_permission(tool_name, arguments, confirm_callback) -> ToolResult | None`
  - `_check_bash_safety(tool_name, arguments, confirm_callback) -> ToolResult | None`
- `execute()` 调用两个检查方法，任一返回非 None 则提前返回，逻辑扁平化

---

### 2.7 `agent/plan/planner.py`

**问题**：`generate()` 单方法包含 LLM 调用、JSON 解析、重试逻辑三个层面；重试次数 `2` 硬编码在 `range(2)` 中。

**变更**：
- 添加类常量 `MAX_RETRIES: int = 2`
- 提取 `_call_llm(messages: list[dict]) -> dict`：封装 LLM chat 调用
- 提取 `_parse_response(resp: dict) -> Plan`：JSON 解码 + `Plan.from_dict`，失败时抛 `ValueError`
- `generate()` 改为调用这两个方法，使用 `range(self.MAX_RETRIES)` 控制重试

---

### 2.8 `agent/memory/compressor.py`

**问题**：`compress()` 函数中5处硬编码数字（`10`、`0.5`、`0.4`、`50`、`500`）；`import dataclasses` 位于函数末尾（行83），违反 PEP 8。

**变更**：
- 将 `import dataclasses` 移至文件顶部 import 区
- 在模块顶部定义命名常量：
  ```python
  RECENT_KEEP: int = 10          # 保留最近消息数（已有，保持）
  _TARGET_RATIO: float = 0.5     # 压缩目标大小比例
  _COMPRESSION_RATIO: float = 0.4
  _MIN_SUMMARY_TOKENS: int = 50
  _MAX_SUMMARY_CHARS: int = 500
  ```
- `compress()` 中所有硬编码数字替换为常量引用

---

### 2.9 `agent/memory/working_memory.py`

**问题**：模块级 `_MAX_ITEMS = 20`（列表最大长度）与 `to_system_prompt_section()` 中显示最近10条的 `[-10:]` 语义不同，但没有独立命名，可读性差。

**变更**：
- 在 `_MAX_ITEMS` 下方新增 `_RECENT_DISPLAY: int = 10`
- `to_system_prompt_section()` 中 `[-10:]` 替换为 `[-_RECENT_DISPLAY:]`，语义自解释

---

### 2.10 `agent/llm/client.py`

**问题**：`stream()` 方法内联了8行工具调用 delta 累积逻辑；每次初始化空 tool_call 字典时重复相同的字面量结构。

**变更**：
- 新增静态方法 `_new_tool_call_entry() -> dict`：返回空 tool_call 字典
- 新增实例方法 `_merge_tool_call_delta(self, buf: dict, tc) -> None`：合并单个 delta 到 buf
- `stream()` 中原8行内联逻辑缩减为2行调用

---

## 三、测试验证

```
$ pytest tests/ -x -q
146 passed in 62.38s
```

所有重构变更均通过现有测试套件验证，外部行为保持不变。

---

## 四、未纳入本次重构的事项

以下问题已在报告中识别，但因涉及功能改动或架构调整，留作后续处理：

| 项目 | 原因 |
|------|------|
| `agent/llm/stream.py` 删除或实现 | 涉及功能决策，不属于纯重构 |
| `sessions/` 路径移入 `Config` | 需修改 `Config.from_env()` 接口，影响测试 |
| 为 `ToolCall` 定义 TypedDict | 涉及类型系统重构，范围较大 |
| `app.py` 中 `_handle_plan_mode` 提取为类 | 改动量大，建议单独 ticket |
| 跨模块统一自定义异常层级 | 需要新建 `agent/core/exceptions.py` 并全局替换 |
