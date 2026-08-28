# M1 评审整改记录

整改日期：2026-08-28  
对应评审：[M1-review-findings.md](M1-review-findings.md)  
整改提交：`c268ff7`

---

## P0：权限门未接通

**根因**：`AgentLoop.run()` 调用 `executor.execute(name, args)` 时未传 `confirm_callback`，
执行器判断 `confirm_callback is not None` 永远为 False，导致 ask/auto 模式的权限门被跳过。

**整改**：
- `AgentLoop.__init__` 新增 `confirm_callback: Callable[[str], str] | None = None` 参数，
  存为 `self._confirm_callback`。
- `run()` 中每次工具调用改为 `executor.execute(name, args, self._confirm_callback)`。
- `app.py` 新增 `_make_confirm_callback()` 返回终端 `input()` 回调，并注入 `AgentLoop`。
- 执行器修改：无回调时危险操作**默认拒绝**（不再静默放行），返回 `status="error"` 并说明原因。

---

## P1：bash 错误信息丢失

**根因**：bash 工具把 stderr 和 exit code 写入 `ToolResult.output`；
但 `to_tool_message()` 错误状态只返回 `f"[错误] {self.error}"`，`error` 字段为空字符串，
模型收到的内容无法诊断问题。

**整改**（`executor.py`）：
```python
def to_tool_message(self, tool_call_id: str) -> dict:
    if self.status == "ok":
        content = self.output
    else:
        parts = []
        if self.error:
            parts.append(f"[错误] {self.error}")
        if self.output:
            parts.append(self.output)
        content = "\n".join(parts) if parts else "[错误]"
    return {"role": "tool", "tool_call_id": tool_call_id, "content": content}
```
错误状态下 `error` 描述和 `output`（含 stderr/exit_code）均发送给模型。

---

## P1：信任记录存全命令而非模式

**根因**：`self.state.trusted_commands.append(cmd)` 保存完整命令字符串，
`rm -rf a` 信任后 `rm -rf b` 仍然触发确认，"信任此类"功能失效。

**整改**（`executor.py`）：
- `DANGEROUS_PATTERNS` 改为 `dict`，键 = 模式字符串（如 `"rm "`）。
- 新增 `_matched_patterns(cmd) -> list[str]` 返回命中的模式键列表。
- 选 `a`（信任此类）时，将**模式键**写入 `state.trusted_commands`，而不是全命令。
- `_is_trusted(matched)` 检查所有命中模式是否均已在信任列表中。
- 回调返回值语义：`"y"` = 此次执行，`"a"` = 信任此类，`"n"` = 拒绝。

---

## P1：文件路径未限制在项目目录

**根因**：`read_file`/`write_file` 只调用 `Path.resolve()`，未检查是否在 cwd 内，
可访问/写入项目外路径（绝对路径、`../../` 等）。

**整改**（`read_file.py`、`write_file.py`）：
```python
cwd = Path.cwd().resolve()
p = Path(path).resolve()
if not p.is_relative_to(cwd):
    return ToolResult(status="error", output="", error=f"拒绝访问项目目录外的路径: {path}")
```

**测试注意**：文件工具测试需改用 `monkeypatch.chdir(tmp_path)` + 相对路径，
否则 `tmp_path`（系统临时目录）会被沙盒拒绝，导致所有文件操作测试失败。

---

## 测试修复

- `test_timeout`：将 `sleep 60` 改为 `python -c "import time; time.sleep(60)"`（跨平台）。
- `TestWriteFile`/`TestReadFile`：全部改用 `monkeypatch.chdir(tmp_path)` + 相对路径。
- 新增 `test_rejects_path_outside_cwd`（read_file、write_file 各一个）。
- 新增 `test_error_output_preserved_for_model`（bash 错误信息完整性）。
- 新增 `test_ask_mode_no_callback_defaults_deny`、`test_auto_mode_dangerous_bash_no_callback_denies`。
- 新增 `test_auto_mode_dangerous_bash_trust_all`（"a"选项的模式级免确认）。
- 新增 `TestToolResultToMessage` 验证 `to_tool_message` 错误内容完整性。

整改后：**54 passed（tools 49 + core 5），0 failed**。

---

## 未整改项（P2）

**类型注解不统一**：executor.py 已补全；app.py、commands.py 中部分函数注解未强制补全，
不影响功能，后续迭代中自然修缮。

**LLM 异常类型**：维持 `RuntimeError`，与 T-02 AC 一致，待后续 ticket 统一。
