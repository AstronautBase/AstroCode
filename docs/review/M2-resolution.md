# M2 整改记录

整改日期：2026-08-28  
基于评审：`docs/review/M2-review-findings.md`  
测试结果：`.venv\Scripts\python -m pytest -q` → **92 passed**（原 38，新增 54）

---

## 一、必须修复的规格问题

### P1：plan 模式绕过危险命令确认 ✅

**文件**：`agent/tools/executor.py`

**修改**：将危险 bash 检查条件从 `Mode.AUTO` 扩展为 `Mode.AUTO, Mode.PLAN`：

```python
# 修改前
if tool_name == "bash" and self.state.mode == Mode.AUTO:

# 修改后
if tool_name == "bash" and self.state.mode in (Mode.AUTO, Mode.PLAN):
```

plan 执行阶段现在与 auto 模式完全共享危险命令权限门。无确认回调时统一拒绝。

**测试**：`tests/tools/test_m2_fixes.py::TestPlanModeDangerousCommand`（3 条：denied/approved/no_callback）

---

### P1：新增四个路径工具缺少 cwd 沙箱 ✅

**文件**：`agent/tools/edit_file.py`、`glob_tool.py`、`grep_tool.py`、`list_dir.py`

**修改**：每个工具 `resolve()` 后均加入：

```python
cwd = Path.cwd().resolve()
p = Path(path).resolve()
if not p.is_relative_to(cwd):
    return ToolResult(status="error", output="", error="拒绝访问项目目录外的路径")
```

**测试**：`tests/tools/test_m2_fixes.py`（`TestEditFileSandbox`、`TestGlobSandbox`、`TestGrepSandbox`、`TestListDirSandbox`，共 9 条）

同步更新 `tests/tools/test_tools.py` 中 `TestEditFile`、`TestGlob`、`TestGrep`、`TestListDir` 使用 `monkeypatch.chdir(tmp_path)` + 相对路径，符合 AGENTS.md 测试规范。

---

### P1：计划步骤失败判定不完整 ✅

**文件**：`agent/tui/app.py`

**修改**：在 `loop.run()` 前记录消息数量，运行后检查新增 `role="tool"` 消息中是否包含 `[错误]` 前缀：

```python
msg_count_before = len(loop.messages)
result = loop.run(f"[步骤 {step['id']}] {step['desc']}")

reached_max = "最大步骤数" in result
tool_failed = any(
    m.get("role") == "tool" and "[错误]" in m.get("content", "")
    for m in loop.messages[msg_count_before:]
)

if reached_max or tool_failed:
    tracker.fail_step(step["id"])
    loop.messages.append({"role": "user", "content": f"步骤 {step['id']} 失败：..."})
else:
    tracker.complete_step(step["id"])
```

**测试**：`tests/plan/test_plan_execution.py::TestPlanExecutionLogic`（4 条：success/max_steps/tool_error/ok_msg）

---

## 二、规格回归与契约问题

### P2：危险命令模式覆盖回归（| python）✅

**文件**：`agent/tools/executor.py`

**修改**：在 `DANGEROUS_PATTERNS` 中恢复 `"| python"` 条目：

```python
"| python":     "| python",
```

**测试**：`tests/tools/test_m2_fixes.py::TestPipePythonPattern`（2 条：in_patterns/triggers_confirmation）

---

### P2：拒绝错误文本统一契约 ✅

**文件**：`agent/tools/executor.py`

**修改**：统一 ask 模式和 auto/plan 模式的拒绝消息均为 `"用户拒绝执行此操作"`：

| 场景 | 修改前 | 修改后 |
|------|--------|--------|
| ask 模式用户拒绝 | `用户拒绝执行` | `用户拒绝执行此操作` |
| auto/plan 模式用户拒绝 | `用户拒绝执行危险命令` | `用户拒绝执行此操作` |
| 无回调拒绝（ask） | 不变 | 保留原文（含"回调"关键词，已有测试覆盖） |
| 无回调拒绝（auto/plan） | `auto 模式下无确认回调...` | `无确认回调，拒绝执行危险命令` |

**测试**：`tests/tools/test_m2_fixes.py::TestUnifiedRejectionMessage`（2 条）

---

### P2：`list_dir(depth=0)` 与设计文档不一致 ✅

**文件**：`agent/tools/list_dir.py`

**修改**：将 `_tree` 内部停止条件从 `current_depth >= max_depth` 改为 `current_depth >= max(max_depth, 1)`，使 depth=0 时展示顶层条目（等同 depth=1）而非仅输出根目录：

```python
# 修改前
if current_depth >= max_depth:
    return

# 修改后
if current_depth >= max(max_depth, 1):
    return
```

depth=0 语义：显示顶层条目（直接子项），不递归进子目录。  
depth ≥ 1 语义：不变，与原实现一致。

**测试**：`tests/tools/test_m2_fixes.py::TestListDirDepth`（4 条：depth=0/depth=1/depth=2/default）

---

## 三、规范问题

### 类型注解补齐 ✅

**文件**：`agent/tui/app.py`

补齐以下函数签名：
- `_build_registry(state: AgentState) -> "ToolRegistry"`
- `_make_confirm_callback() -> "Callable[[str], str]"`
- `_start_prompt_session(state: AgentState, loop: AgentLoop, router: "CommandRouter", renderer: "Renderer") -> None`
- `_handle_plan_mode(user_input: str, loop: AgentLoop, renderer: "Renderer", state: AgentState, console: "Console") -> None`

---

### 计划编辑改用 pathlib ✅

**文件**：`agent/tui/app.py`

临时文件操作从 `open()` + `os.unlink()` 改为 `pathlib.Path.read_text()` + `Path.unlink(missing_ok=True)`。

---

### grep 静默吞错修复 ✅

**文件**：`agent/tools/grep_tool.py`

单个文件读取失败时不再静默 `continue`，改为：
1. 通过 `log.warning(...)` 记录诊断信息
2. 在结果中追加 `{fp}:0:[读取失败: {e}]` 行，使失败对调用方可观测

---

### 流式迭代异常处理 ✅

**文件**：`agent/llm/client.py`

`for chunk in stream_iter:` 迭代块包裹在 `try/except` 中，迭代阶段发生的 API 异常统一转换为 `RuntimeError`，与连接失败路径保持一致。

---

## 四、验收状态

| 标准 | 状态 |
|------|------|
| `pytest -q` 全部通过 | ✅ 92 passed |
| plan/auto/ask 危险命令集成测试 | ✅ |
| 8 个路径工具都拒绝 cwd 外路径 | ✅（read_file/write_file 已有，4 个新增） |
| 计划步骤工具错误不误标为完成 | ✅ |
| 流式 API 连接和迭代阶段异常均能展示 | ✅ |
| 未引入无关重构 | ✅ |
| 未修改凭据或会话数据 | ✅ |
