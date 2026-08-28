# M2 代码评审与整改清单

评审日期：2026-08-28  
评审基点：`9365ff9`  
评审范围：基点之后的 T-08、T-12、T-13、T-15 实现及 M1 整改相关提交。  
测试现状：`.venv\Scripts\python -m pytest -q` 通过，38 个测试全部通过。

## 一、必须修复的规格问题

### P1：plan 模式绕过危险命令确认

位置：`agent/tools/executor.py:73-85`、`agent/tui/app.py:167-180`

T-10 要求 plan 执行阶段的权限行为与 auto 相同。当前计划执行时
`state.mode` 仍为 `PLAN`，而执行器只在 `Mode.AUTO` 下检查危险 bash，导致计划批准后
执行 `rm`、`sudo`、`git push` 等命令不会再次确认。

整改：让 plan 执行阶段复用 auto 的危险命令权限门，并保留 ask/auto 当前语义。补充
测试验证 plan 模式危险命令会确认、拒绝不会调用 handler。

### P1：新增四个路径工具缺少 cwd 沙箱

位置：`agent/tools/edit_file.py:22-27`、`glob_tool.py:21-24`、
`grep_tool.py:23-38`、`list_dir.py:23-30`

工具设计文档要求所有路径工具在 `resolve()` 后检查路径是否位于工作目录内。当前四个
工具可读写或枚举绝对路径和 `../../` 路径。

整改：统一检查 `Path.cwd().resolve()` 与目标路径的包含关系，越界时返回
`ToolResult(status="error")`，错误信息明确说明拒绝访问项目目录外路径。补充每个工具
的越界测试，并用 `monkeypatch.chdir(tmp_path)` 测试相对路径。

### P1：计划步骤失败判定不完整

位置：`agent/tui/app.py:180-193`

T-14 要求每步执行后标记 `done` 或 `failed`，失败信息注入 messages。当前只有返回文本
包含“最大步骤数”时才标记失败；普通工具返回 `status="error"` 时，计划仍可能被标记为
完成，模型也收不到明确的步骤失败通知。

整改：让计划执行能够感知本步骤中的工具错误或执行异常，失败时标记 `failed`，并将错误
注入后续模型上下文；成功时才标记 `done`。补充成功、工具失败、达到最大步数三种测试。

## 二、规格回归与契约问题

### P2：危险命令模式覆盖回归

位置：`agent/tools/executor.py:18-27`

上一版本保护了 `| python` 管道模式，本轮重构 `DANGEROUS_PATTERNS` 时将其删除。
`echo ... | python` 因此不再触发 auto 确认。

整改：恢复该模式，并补充模式覆盖测试。

### P2：拒绝错误文本不符合 T-10 契约

位置：`agent/tools/executor.py:70-85`

T-10 约定错误文本为 `用户拒绝执行此操作`，当前 ask 返回 `用户拒绝执行`，auto 返回
`用户拒绝执行危险命令`。如果上层或测试依赖稳定错误文本，会产生不兼容。

整改：统一对外契约，或明确区分内部详细原因与稳定错误码/错误消息，并补测试固定契约。

### P2：`list_dir(depth=0)` 与设计文档不一致

位置：`agent/tools/list_dir.py:25-30,36-38`

设计文档规定 depth=0 显示顶层条目。当前递归入口立即返回，只输出根目录。

整改：修正深度边界，并补充 depth=0、默认深度和最大深度测试。

## 三、规范问题

1. `edit_file`、`glob`、`grep`、`list_dir` 缺少路径包含检查，违反 AGENTS.md 文件安全规则。
2. `make_handler`、`Planner.__init__`、`_build_registry`、`_start_prompt_session`、
   `_handle_plan_mode` 等函数缺少完整类型注解。
3. 计划编辑流程使用 `open()`、`os.unlink()`，应统一使用 `pathlib.Path`。
4. `grep` 对单个文件读取异常直接 `continue`，违反工具异常不得静默吞掉的规则；应记录并
   返回可诊断的错误结果，或明确设计为可观测的跳过结果。
5. `LLMClient.stream()` 只包裹创建 stream 的异常，迭代 chunk 时发生的 API 异常未统一转换。

## 四、建议验收标准

- `pytest -q` 全部通过，并新增上述边界和回归测试。
- plan/auto/ask 三种模式的危险命令权限行为有集成测试。
- 八个工具都拒绝 cwd 外路径。
- 计划步骤不会把工具错误误标记为完成。
- 流式 API 连接和迭代阶段异常均能由 TUI 统一展示。
- 不引入与本轮需求无关的重构，不修改凭据或会话数据。

## 五、给全新 Claude Session 的整改 Prompt

```text
你在 AstroCode 仓库中负责实现代码整改。请先完整阅读 AGENTS.md、docs/TICKETS.md、
docs/SPEC.md、docs/design-docs/tools-design.md、docs/design-docs/plan-mode-design.md，
再阅读 docs/review/M2-review-findings.md。本次目标是逐项修复该评审文档中的问题，不要
只为了让现有测试通过而绕过真实行为。

请按以下顺序工作：
1. 修复 plan 模式，使计划执行阶段的危险 bash 权限与 auto 一致；无确认回调时默认拒绝。
2. 为 edit_file、glob、grep、list_dir 增加 cwd 路径沙箱检查，拒绝绝对路径和 ../../ 越界路径。
3. 修复计划步骤失败判定：工具错误或执行异常必须标记 failed，并把错误注入后续上下文；
   只有成功才标记 done。
4. 恢复 `| python` 危险命令模式，统一拒绝执行错误契约。
5. 修复 list_dir(depth=0) 的设计语义。
6. 补齐本轮新增生产函数的类型注解，计划编辑文件操作改用 pathlib.Path，处理流式迭代
   阶段 API 异常；不要静默吞掉 grep 读取异常。
7. 为每个修复补充外部行为测试，测试文件路径使用 monkeypatch.chdir(tmp_path) 和相对路径。

约束：不使用 agent 框架；不修改 .env 或泄露 API key；不做无关重构；遵守 AGENTS.md 的
路径安全、异常处理和模块依赖规则。完成后运行 `.venv\\Scripts\\python -m pytest -q`
以及必要的专项测试，报告修改文件、关键行为和测试结果。若发现规范与 T-02 的
RuntimeError 契约冲突，请保留公开契约并在报告中说明，不要擅自扩大范围。
```

