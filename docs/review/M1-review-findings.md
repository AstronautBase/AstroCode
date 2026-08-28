# M1 代码评审与整改清单

评审日期：2026-08-28  
评审范围：提交 `9365ff9` 相对 `9e6e87a` 的差异  
对应进度：`docs/TICKETS.md` 中 T-01～T-07 已标记完成；T-08 及以后仍在开发中。

## 验证现状

当前执行 `pytest -q` 的结果为 **24 passed、1 failed**。失败用例是
`tests/tools/test_tools.py::TestBash::test_timeout`：测试使用 Unix 的 `sleep 60`，
在 Windows shell 下会被当作未知命令，因此没有进入超时分支。

## 必须优先修复

### P0：实际 CLI 绕过权限确认

位置：`agent/core/loop.py:73`、`agent/tools/executor.py:42`、`agent/tools/executor.py:50`

现象：`AgentLoop.run()` 调用 `ToolExecutor.execute()` 时没有传入
`confirm_callback`。执行器只有在回调非空时才询问，因此：

- `/mode ask` 下的 `write_file`、`edit_file`、`bash` 会直接执行；
- auto 模式下的危险 bash 命令也可能直接执行。

整改要求：从 TUI 注入确认回调，并贯通 `CommandRouter`/`Renderer` 到
`AgentLoop`/`ToolExecutor`。没有可用回调时，危险操作应默认拒绝，而不是放行。
补充测试：验证 ask 模式无回调时不会执行 handler；CLI 路径下拒绝和批准都有效。

### P1：bash 错误信息丢失

位置：`agent/tools/bash.py:30`、`agent/tools/executor.py:18`

现象：bash 非零退出时，stderr 和 exit code 放在 `ToolResult.output`，但
`ToolResult.to_tool_message()` 对 error 状态只发送 `error` 字段，而该字段为空。
模型收到的错误可能只有 `[错误] `，无法据此修复命令。

整改要求：错误工具结果传给模型时必须包含 stderr、stdout（如有）和 exit code；
同时保持 `ToolResult.status == "error"`。补充非零退出、stderr 和超时的集成测试。

### P1：危险命令的信任记录不符合“信任此类”

位置：`agent/tools/executor.py:52`、`agent/tools/executor.py:68`

现象：批准后保存的是完整命令字符串，而不是危险命令模式。信任
`rm -rf a` 不会覆盖同类的 `rm -rf b`；简单子串匹配还可能误信任无关命令。

整改要求：定义稳定的命令模式标识（例如 `rm`、`sudo`、`git push`），批准后保存
模式标识，后续按同一模式匹配。实现 `[y] 此次执行 / [a] 信任此类 / [n] 拒绝`，
并补充“同类命令免确认、不同类命令仍确认”的测试。

## 安全与规范问题

### P1：文件路径未限制在项目目录

位置：`agent/tools/read_file.py:24`、`agent/tools/write_file.py:23`

现象：仅调用 `Path.resolve()`，没有检查解析后的路径是否位于工作目录内，
可访问或写入项目外的绝对路径及 `../../` 路径。

整改要求：统一获取工作目录并使用 `Path.is_relative_to()`（或等价的安全检查），
越界时返回明确的 `ToolResult(status="error")`，错误信息为“拒绝访问项目目录外的路径”。

### P2：类型注解和测试边界不统一

多个新增函数缺少参数或返回值注解，例如 `app.py`、`commands.py`、`executor.py`。
部分测试直接断言 `loop.messages` 内部结构，偏离“只测外部行为”的测试约定。

整改要求：为新增公开函数和回调补齐类型注解；将主循环测试改为验证最终回复、工具
调用效果和终止行为，只有在接口契约要求时才检查消息结构。

### P2：LLM 异常类型需要统一

`agent/llm/client.py` 当前抛出内置 `RuntimeError`，而 AGENTS.md 要求使用项目自定义
异常；T-02 又明确要求 `RuntimeError`。需要在规范和实现之间做出一个明确决定，并在
测试中固定该契约。

## 完成标准

整改完成后至少满足：

1. `pytest -q` 全部通过，超时测试使用跨平台命令或 Python 子进程模拟。
2. ask/auto 两种模式的权限门均通过 CLI 实际路径验证，危险操作无回调时默认拒绝。
3. bash 错误结果可被模型读取并包含退出码及诊断输出。
4. 文件工具无法访问项目目录外路径。
5. 新增代码符合 AGENTS.md 的类型注解、错误处理和路径安全规则。

