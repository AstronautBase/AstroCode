# M3 代码评审与整改清单

评审日期：2026-08-28  
评审基点：`09f3c2d`（M2 整改完成后的基线）  
当前 HEAD：`f760740`  
评审范围：T-17～T-22 记忆层、会话持久化、上下文压缩、项目记忆和相关命令实现。  
测试现状：`.venv\Scripts\python -m pytest -q` 全部通过。  
备注：工作区另有未提交的 `agent/tui/commands.py` 改动，本报告以已提交 diff 为主。

## 一、必须优先修复的规格问题

### P1：自动命名不满足 T-19

位置：`agent/tui/app.py:117-130`

当前实现没有传递 `max_tokens=20`，名称截取为最多 20 个字符而不是要求的 10 个中文字；
生成调用同步阻塞输入循环；失败回退使用 `session_id[-6:]`，与要求的 `id[:6]` 不一致。

整改要求：支持轻量命名调用，名称最终严格限制为 10 个字符以内；失败时使用规定格式
`{date}-session-{id[:6]}`。如暂不引入线程，至少明确同步实现的限制并避免额外阻塞影响主流程。

### P1：System Prompt 长度限制未实现

位置：`agent/memory/prompt_builder.py:20-47`；`docs/TICKETS.md:304-315`

T-22 要求 system prompt 总长度不超过 `context_window` 的 10%，但 Builder 没有接收或检查
context window，也没有截断策略。过大的 `project_memory` 或 `full_summary` 可能挤占上下文。

整改要求：引入明确的 token/字符预算，在组装后限制 system prompt 大小；优先保留角色定义、
项目记忆和当前模式，摘要超限时截断或降级，并补充边界测试。

### P1：压缩未保证 token 数低于原来的 50%

位置：`agent/memory/compressor.py:35-69`

实现只在 prompt 中要求摘要不超过 500 字，没有检查压缩结果是否低于原 token 数的 50%，也
没有超限后的截断或重试。当前测试仅断言结果比原始短，未覆盖 50% 门槛。

整改要求：压缩后显式计算 token 估算值；若未低于 50%，应截断摘要、再次压缩或返回可诊断
错误。补充刚好超限、摘要过长等测试。

### P1：SessionStore.list() 排序依据错误

位置：`agent/memory/session.py:93-107`

接口和设计文档要求按会话 `updated_at` 降序排列，但实现按文件系统 `st_mtime` 排序。文件
复制、恢复或测试时两者可能不一致，导致 `/sessions` 显示顺序错误。

整改要求：解析 JSON 后按 ISO 格式 `updated_at` 排序，并为不同文件 mtime/updated_at 的
场景补测试。

## 二、会话与记忆完整性问题

### P2：计划没有真正持久化

位置：`agent/tui/app.py:220-259`、`agent/memory/session.py:51-61`

计划执行时只设置 `state.current_plan`，保存 Session 时没有写入 `session.plan`；执行结束后
又清空 current plan，因此会话 JSON 中的 `plan` 可能始终为 `null`，恢复后也无法查看计划。

整改要求：保存当前计划及步骤状态；`/resume` 时恢复 `session.plan`，并让状态渲染与恢复后的
计划保持一致。

### P2：L2 工作记忆遗漏 key_decisions 和 todo_items

位置：`agent/memory/working_memory.py:36-65`

`to_system_prompt_section()` 和 `has_content` 没有处理 `key_decisions`、`todo_items`；
`update()` 也没有同步 todo 状态。虽然字段存在于 dataclass 和 JSON 中，但不会进入后续
system prompt，记忆层信息不完整。

整改要求：格式化输出所有需要注入的工作记忆字段，并明确 `todo_write` 与 L2 todo_items
之间的同步策略；补充 prompt 输出和序列化往返测试。

### P2：项目记忆写入后不会刷新

位置：`agent/core/loop.py:46-51`、`agent/tui/app.py:37-44`

`project_memory.md` 只在启动时加载到 `loop.project_memory`。Agent 后续通过
`write_file("project_memory.md", ...)` 更新文件后，后续 system prompt 仍使用旧内容。

整改要求：写入项目记忆后刷新内存缓存，或在每轮构建 system prompt 前重新读取；补充写入后
下一轮 LLM 请求可看到新内容的集成测试。

## 三、安全与代码规范问题

1. `SessionStore.load()` 直接使用 `/resume` 输入构造文件路径，未限制在 sessions 目录内，
   存在 `../` 或绝对路径穿越风险。[session.py](../../agent/memory/session.py:68)
2. `compress()`、`WorkingMemory.update()`、`SessionStore.__init__()`、
   `CommandRouter.__init__()` 等新增/变更函数缺少完整类型注解。
3. `/resume` 遇到非法 mode 时使用 `except KeyError: pass`，违反禁止静默吞错规则。
4. 新增 `prompt_builder.py` 没有按项目约定初始化 logger。
5. 部分新增测试直接检查内部可变字段和 `loop.messages`，不完全符合只测外部行为原则。

## 四、建议验收标准

- `pytest -q` 全部通过，并新增命名长度、fallback、压缩 50%、排序、路径穿越和记忆注入测试。
- system prompt 始终不超过 `context_window * 10%` 的预算。
- `/sessions` 严格按 `updated_at` 降序展示。
- `/resume` 不能读取 sessions 目录外文件。
- 计划、工作记忆、todo 和项目记忆在写入、压缩、保存、恢复后保持一致。
- 不使用静默 `pass`，新增生产函数补齐类型注解，异常保持可诊断。


