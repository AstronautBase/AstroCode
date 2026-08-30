# M4-M5 代码评审与整改清单

评审日期：2026-08-30  
评审基点：`f760740`  
当前 HEAD：`5043b28`  
评审范围：基点之后的 M3 整改、M4（T-23～T-28）和 M5（T-29～T-34）提交。工作区未提交的设计文档、计划和既有评审文件不纳入结论。  
规格来源：`docs/TICKETS.md`、`docs/SPEC.md`、`docs/design-docs/skill-system.md`、`docs/design-docs/subagent-system.md`；仓库没有 `docs/agents/issue-tracker.md`。  
验证：`.venv\Scripts\python -m pytest -q` → **177 passed**；`compileall` 通过。`git diff --check` 发现提交文档中的 trailing whitespace/EOF 空行，见 Standards P2。

## Standards

### P1：生产代码仍有大量不完整类型标注

位置示例：`agent/tools/load_skill.py:28`、`agent/tui/app.py:148,677,687`、`agent/tui/commands.py:27`、`agent/memory/compressor.py:29`、`agent/core/loop.py:32`、`agent/plan/planner.py:33`、`agent/subagent/runner.py:33-41`、`agent/tools/dispatch_subagent.py:46-54`。

`AGENTS.md` 要求函数参数和返回值必须有类型注解；当前新增构造器、工厂函数和回调仍使用缺失注解、`object` 或裸 `Callable`，导致接口契约无法由静态检查验证。

整改：为公开及内部函数补齐具体参数/返回类型，使用 `LLMClient`、`ToolRegistry`、`Config`、`Renderer` 等真实类型（必要时 `TYPE_CHECKING`），避免用 `object` 掩盖依赖。

### P1：grep 读取异常被静默转换为空结果

位置：`agent/tools/grep_tool.py:26-37`。

`_search_file()` 捕获所有 `Exception` 后只记录日志并返回 `[]`。权限错误、编码或 I/O 故障会被上层误认为“无匹配”，违反工具异常契约（工具失败应返回 `ToolResult(status="error")`），也会误导模型继续做错误决策。

整改：让读取失败形成可诊断的错误结果；至少不能把异常和“无匹配”混为一谈，并限制捕获范围。

### P1：LLM API 异常类型不符合项目契约

位置：`agent/llm/client.py:35-39,88-92,115-117`。

客户端把 API 和流式迭代异常统一包装成内置 `RuntimeError`，而 `AGENTS.md` 要求抛出项目自定义异常，由主循环/TUI 统一展示。Planner、压缩器等直接调用方因此拿不到统一的 `LLMError` 契约。

整改：在 LLM 客户端统一抛出项目自定义异常，并让各调用层按同一类型处理；保留原异常作为 cause。

### P1：计划编辑器流程违反文件操作和错误处理规范

位置：`agent/tui/app.py:568-620`。

计划编辑使用 `tempfile.NamedTemporaryFile`、`subprocess.call` 和 `os.environ` 拼接临时文件/编辑器流程，绕过项目要求的 `pathlib.Path` 路径管理；除 `FileNotFoundError` 外的编辑器失败既不记录也不向用户报告，可能继续读取未编辑或不完整文件。

整改：用 `Path` 管理临时文件生命周期，显式检查编辑器退出码/异常并给出可恢复提示，避免静默继续。

### P2：新增测试检查内部实现而非外部行为

位置：`tests/skills/test_skill_system.py:32,110,247-259`、`tests/subagent/test_subagent.py:75-114`。

测试断言 `entry.path`、对象 identity、`loop.messages`，并 monkeypatch `AgentLoop.__init__` 检查内部参数。这些断言会锁定实现细节，不能有效验证用户可观察的输入→输出契约。

整改：改为通过工具返回值、持久化文件、最终回复和可观察副作用验证；仅保留必要的依赖注入 mock。

### P2：Skill/目录扫描仍隐藏配置或权限故障

位置：`agent/skills/loader.py:62-68,91-95`、`agent/tools/list_dir.py:43-46`。

读取失败或目录权限错误只 warning/跳过，最终表现为 skill 不存在或目录内容缺失。该行为降低可诊断性；属于基线判断项，但在配置错误时会造成误判。

整改：返回结构化错误或在索引/工具结果中明确标记失败项，至少保留可追踪的错误上下文。

### P2：提交内容存在 whitespace hygiene 问题

`git diff --check f760740...HEAD` 报告 `docs/PRD.md`、`docs/TICKETS.md`、`docs/review/M3-review-resolution.md` 的 trailing whitespace 和 EOF 空行。提交前应清理这些无意义差异，避免后续 patch/格式化噪声。

## Spec

### P1：嵌套深度保护在真实注册路径中失效

位置：`agent/tui/app.py:726-744`、`agent/tools/dispatch_subagent.py:96-105`、`agent/subagent/runner.py:48-51,65`。

T-32/子 agent 设计要求最大嵌套层数为 2，且子 agent 不能继续无限派发。应用只在启动时创建一个 `dispatch_subagent` 闭包（`current_depth=0`），子 agent 又复用同一个 `ToolRegistry`；递归调用时该闭包仍把深度设置为 1，因此 `depth >= MAX_DEPTH` 只会拦截直接以 depth=2 构造的 runner，无法阻止真实的孙级派发。

整改：为每个深度构造带正确 `current_depth` 的 handler，或在子 agent registry 中移除 `dispatch_subagent`；增加主→子→孙的端到端测试。

### P1：subagent 没有复用父 agent 的 LLMClient 实例

位置：`agent/tui/app.py:729-737`、`agent/subagent/runner.py:62-70`。

设计明确要求复用父 agent 的 `LLMClient`。`_build_registry()` 另行创建 `LLMClient(config)` 并闭包捕获，而父 `AgentLoop` 随后又创建自己的 client；这会破坏依赖注入、mock 和连接/配置的一致性，虽可能“看起来”连接同一 API。

整改：在父 loop/client 创建后绑定 dispatch handler，或提供可更新的 client 引用，确保父子使用同一实例。

### P1：ask 模式下 subagent 可绕过写操作确认

位置：`agent/subagent/runner.py:61-69`。

子 agent 强制创建 `AgentState(mode=Mode.AUTO)`，且未传入父级确认回调。父 agent 处于 `ask` 模式时，子 agent 的 `write_file`/`edit_file` 不会逐次询问；危险 bash 还可能因缺少回调而被拒绝。该行为违反 ask 模式“每个写操作/bash 执行前确认”的用户契约。

整改：继承父级 mode 和 confirmation callback，或明确建立同等安全的子 agent权限门；补充 ask 模式派发写操作的集成测试。

### P1：运行中的 Ctrl+C 会直接退出 TUI，不能中断当前轮次

位置：`agent/tui/app.py:440-446`。

T-23 要求 Ctrl+C 中断当前 agent 轮次而不退出程序。当前按键处理只检查输入框是否有文本；输入框为空时无论 `_is_running` 是否为真都调用 `self._pt_app.exit()`。LLM/工具执行期间按 Ctrl+C 会结束整个 TUI，而不是取消当前请求。

整改：增加当前轮次的取消事件/线程协作；运行中 Ctrl+C 只停止本轮并恢复输入，空闲时才退出。

### P1：上下文压缩没有真正保证结果小于原 token 的 50%

位置：`agent/memory/compressor.py:68-85`。

实现以 `_MIN_SUMMARY_TOKENS = 50` 为下限计算截断长度，但没有在截断后再次验证；当最近 10 条消息本身已占用较大比例，或原历史较短时，`new_msgs` 仍可能超过 `original_tokens * 0.5`，与 T-20 的硬性验收条件不符。

整改：截断后重新估算并循环压缩/继续截断；若保留窗口本身已超预算，应采用更小的 recent window 或返回明确失败，而不是声称已满足比例。

### P1：缺少 `tool_call.id` 时主循环仍会中断

位置：`agent/core/loop.py:118-143`。

`_parse_tool_call()` 成功后，代码直接使用 `tc["id"]`。模型返回缺少 `id` 但其它字段合法的 tool call 时会抛 `KeyError`，未按 T-27 要求转换为 `ToolResult(status="error")` 并继续后续循环。

整改：在解析阶段把 `id` 纳入必需字段校验；缺失时追加带稳定 fallback id 的 error tool message，确保单个 malformed call 不终止整轮。

### P2：dispatch_subagent 工具头部不符合 T-34 的精确展示格式

位置：`agent/tui/renderer.py:31-37,76-82`。

验收要求展示 `▶ dispatch_subagent(role="{role}", goal="{goal[:40]}...")`。通用 `_preview_args()` 只取参数字典中的第一个字符串，最长 60 字，依赖参数顺序，可能只显示 goal 或 context，既不保证 role，也没有 40 字截断规则。

整改：对 `dispatch_subagent` 使用专用 formatter，固定 role/goal 顺序并按 AC 截断；普通工具继续使用通用预览。

### P2：T-34 手动折行按字符数而非终端显示宽度

位置：`agent/tui/app.py:749-808`。

折行逻辑使用 `len()` 计算 token/前缀长度。中日韩全角字符、组合字符及 ANSI 转义序列的显示宽度与 Python 字符数不同，输出可能超过终端宽度，违反“续行带前缀且不溢出”的渲染验收条件。

整改：使用终端 display-width 计算（并忽略 ANSI 控制序列），对宽字符和窄终端补充手动验证。

### P2：SkillEntry.path 与设计契约不一致，frontmatter EOF 边界不完整

位置：`agent/skills/loader.py:14,65`。

设计把 `path` 定义为 SKILL.md 所在目录；实现保存的是 `SKILL.md` 文件路径。现有测试若直接依赖内部字段会掩盖调用方契约差异。此外，frontmatter 正则要求结束分隔线后必须再有换行，合法的 EOF 分隔形式不会被解析。

整改：统一 `path` 语义并更新调用方/测试；允许结束分隔线位于文件末尾的 frontmatter。

### P2：子 agent 的 todo 状态泄漏到父 agent

位置：`agent/tui/app.py:712-715`、`agent/subagent/runner.py:61-68`。

主 registry 注册的 `todo_write.make_handler(state)` 被子 agent 复用；子 agent 虽创建了新 `AgentState`，实际 todo handler 仍闭包绑定父 state，子任务更新 todo 会修改主会话状态，违反 T-32 的上下文隔离原则。

整改：为子 agent 构造独立 todo handler/state，或明确将 todo 作为受控返回值合并，而不是隐式共享。

### P2：命令状态变更没有立即持久化

位置：`agent/tui/commands.py:98-109,210-212`。

`/mode` 和 `/clear` 只修改内存中的 state/messages；只有 `/rename` 显式保存 session。若用户随后退出或崩溃，会话 JSON 仍保留旧模式/旧消息，与会话持久化要求不一致。

整改：为会话状态变更提供统一 save hook，在 `/mode`、`/clear`、`/resume` 等命令完成后立即保存，并补充重启恢复测试。

## 建议验收标准

- 修复所有 P1 后，增加递归深度、ask 权限、Ctrl+C 取消、共享 client、LLM/工具异常和类型检查测试。
- `dispatch_subagent` 在主→子→孙场景最多允许两层，子 agent 不能绕过父级权限或污染父级 todo/记忆。
- TUI 在运行中 Ctrl+C 只取消当前轮次；dispatch 头部和宽字符折行符合 T-34。
- 工具/LLM/skill 失败均返回可诊断错误，不伪装成空结果；生产函数完整标注具体类型。
- 清理 `git diff --check` 报告的空白问题，确保全部测试继续通过。

结论：Standards 7 类问题（P1 4、P2 3，含 whitespace hygiene）；最严重为异常契约、grep 静默失败及类型标注缺失。Spec 11 类问题（P1 6、P2 5）；最严重为嵌套深度保护失效和 ask 模式权限绕过。
