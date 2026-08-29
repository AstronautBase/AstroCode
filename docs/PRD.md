# PRD：AstroCode 编程智能体

**版本**：v1.0  
**状态**：待开发  
**截止时间**：2026 年 9 月 2 日  
**负责人**：项目开发者  

---

## 1. 背景与目标

### 1.1 背景

软件工程领域的 AI coding agent（如 Claude Code、OpenCode、Cursor Agent）已成为开发者日常工具，但其底层机制——如何管理对话历史、如何定义并执行本地工具、如何在不确定状态下做决策——对大多数开发者而言仍是黑箱。

本项目要求从零独立实现一个 coding agent，禁止使用任何 agent 框架（LangChain、AutoGen 等），目的是深度理解 agent 的运行原理，并具备在面试中对每一处设计决策进行辩护的能力。

### 1.2 产品目标

| 目标 | 度量标准 |
|------|----------|
| 完成推免项目提交要求 | 2026-09-02 前提交仓库 + README + 视频 |
| 演示完整编程任务端到端执行 | 2分钟视频覆盖 plan→审批→执行→恢复 全流程 |
| 代码可被评委理解与审问 | 每个核心模块有清晰的设计决策可陈述 |
| 功能完整，无框架依赖 | 对话历史、工具执行、循环终止、错误处理均自行实现 |

### 1.3 成功指标（北极星）

**主指标**：评委面试中能清晰解释 agent 的每一个设计决策（定性）  
**支撑指标**：
- 能完成至少一个真实编程任务（如重构函数、修复 bug、新增功能）
- plan 模式下用户审批→执行的完整流程无崩溃
- 上下文压缩触发后 agent 仍能继续完成任务

---

## 2. 用户与场景

### 2.1 主要用户

**主用户：开发者（即项目开发者本人 + 评委）**
- 具备 Python/软件工程背景
- 熟悉终端操作
- 目标：让 agent 完成具体的编程任务（重构、调试、新增功能）

### 2.2 核心使用场景

**场景 A：自主编程任务（auto 模式）**  
用户输入"帮我给 utils.py 添加类型注解"，agent 自主读取文件、分析、修改、运行类型检查，最终报告完成。用户在过程中可观察但不需干预。

**场景 B：有监督的复杂任务（plan 模式）**  
用户输入"重构认证模块"，agent 先生成结构化计划，用户审批或修改后 agent 逐步执行，用户可实时看到每步状态变化。

**场景 C：高风险操作（ask 模式）**  
用户在生产代码目录下工作，希望对每个写操作都有确认机会。agent 在每次 `write_file`/`bash` 执行前弹出预览等待确认。

**场景 D：长任务分次完成（会话恢复）**  
用户昨天开始的重构任务未完成，今天启动 agent 后用 `/resume` 恢复会话，agent 重新加载历史上下文继续工作。

**场景 E：复用行为模板（Skill）**  
用户在项目 `.astro/skills/review/SKILL.md` 中定义了代码审查规范，每次只需输入 `/review` 即可触发，agent 按预设 prompt 执行审查，无需重复描述要求。

**场景 F：子任务隔离执行（Subagent）**  
用户要求 agent 同时实现功能并写测试，主 agent 在写完代码后自主调用 `dispatch_subagent(role="test_writer", ...)` 将写测试任务交给独立 subagent，两个上下文互不干扰。

---

## 3. 功能需求

### 3.1 功能优先级矩阵

| 功能 | 优先级 | 理由 |
|------|--------|------|
| Agent 主循环（LLM 调用 + 工具执行） | P0 | 核心骨架，其他一切依赖它 |
| 8 个本地工具实现 | P0 | 没有工具就不是 agent |
| 三模式系统（ask/plan/auto） | P0 | 项目差异化核心，面试重点 |
| 流式 TUI 输出 | P0 | 演示视频必须好看 |
| Plan 生成与审批流程 | P0 | 项目差异化核心 |
| L2 工作记忆 | P1 | 长任务必需，压缩前提 |
| 上下文压缩 | P1 | 项目说明明确要求"对话历史管理" |
| 会话 JSON 持久化 | P1 | 支撑会话恢复功能 |
| L3 项目记忆（project_memory.md） | P1 | 差异化亮点，实现成本低 |
| 分级 bash 确认 | P1 | 安全必需，ask 模式前提 |
| 会话恢复（/resume） | P2 | 差异化亮点 D，演示加分项 |
| /compact 手动压缩 | P2 | 演示时展示记忆设计 |
| Shift+Tab 模式切换 | P2 | 体验加分，非核心 |
| 斜杠命令集（/sessions 等） | P2 | 易用性，非核心 |
| Skill 系统（`/<name>` + 目录加载 + index 注入） | P2 | 差异化亮点，可复用行为模板 |
| Subagent 系统（dispatch_subagent + 内置角色） | P2 | 差异化亮点，复杂任务子任务隔离 |

### 3.2 P0 功能详细需求

#### 3.2.1 Agent 主循环

**需求描述**：agent 接收用户输入，循环调用 LLM，执行工具，直到任务完成。

**输入**：用户自然语言请求  
**输出**：流式文本 + 工具执行结果展示

**核心行为**：
- 维护 `messages` 列表，每轮追加 assistant 消息和 tool_result
- 模型返回无 `tool_call` 时停止循环（主终止条件）
- 步数超过 `MAX_STEPS`（默认 50）时强制停止（兜底条件）
- 工具执行错误以 `tool_result` 形式返回给模型，不中断循环

**验收标准**：
- [ ] 给定"打印 hello world 到文件"任务，agent 能自主创建文件并报告完成
- [ ] 工具返回错误后，agent 尝试修正而非崩溃
- [ ] 超过 MAX_STEPS 后 agent 停止并告知用户

#### 3.2.2 8 个本地工具

| 工具 | 核心参数 | 关键验收标准 |
|------|----------|-------------|
| `read_file` | path, start_line?, end_line? | 支持行号范围读取；文件不存在返回错误 |
| `write_file` | path, content | 创建不存在的目录；覆写已有文件前 ask 模式需确认 |
| `edit_file` | path, old_string, new_string | old_string 不唯一时报错；不修改文件其余内容 |
| `bash` | command, timeout? | 返回 stdout+stderr+exit_code；超时终止 |
| `glob` | pattern, path? | 返回匹配文件列表；无匹配返回空列表而非错误 |
| `grep` | pattern, path, flags? | 支持正则；返回文件名+行号+匹配行 |
| `list_dir` | path, depth? | 树状结构输出；过滤 .git 等隐藏目录 |
| `todo_write` | action, items | action: add/complete/remove/list；持久化到会话 JSON |

#### 3.2.3 三模式系统

**ask 模式**
- 每次 `write_file`/`edit_file`/`bash` 执行前显示操作内容
- 用户输入 `y` 继续，`n` 跳过（agent 收到"用户拒绝"的 tool_result）
- 验收：ask 模式下 bash 命令未经确认不得执行

**plan 模式**
- 用户提交请求后，agent 首先只生成计划（一次 LLM 调用），不执行任何工具
- 计划以 JSON 格式生成，渲染为人类可读的编号步骤列表
- 显示 `[y] 执行 / [n] 取消 / [e] 编辑` 提示
- `[e]` 打开 `$EDITOR`（或 `vi`）让用户编辑计划 JSON，保存后按修改执行
- 执行时每步状态实时更新：`☐ → ⚙ → ✓/✗`
- 验收：plan 模式下 agent 在计划审批前不修改任何文件

**auto 模式**
- agent 直接执行，不询问（危险 bash 命令除外，见分级确认）
- 验收：auto 模式下"创建并运行一个 Python 脚本"可以在 0 次用户确认下完成

#### 3.2.4 TUI 界面

**布局**：
```
┌─ 滚动输出区 ─────────────────────────────────────┐
│ User: 帮我重构 utils.py                            │
│                                                    │
│ Assistant: 好的，我将分三步完成...（流式打字机）   │
│                                                    │
│   📋 计划 (3 步)                                   │
│   ✓  1. 读取 utils.py 了解现有结构                 │
│   ⚙  2. 分析函数职责（执行中）                    │
│   ☐  3. 重写并写回文件                            │
│                                                    │
│   ▶ bash("python -m pytest tests/") [点击展开]     │
│                                                    │
├─ 状态栏（固定）──────────────────────────────────┤
│  [auto] my-project            Shift+Tab: 切换模式  │
├─ 输入框（固定）──────────────────────────────────┤
│  > │                                               │
└───────────────────────────────────────────────────┘
```

**验收标准**：
- [ ] LLM 回复逐 token 流式打印，不等待完成后一次性输出
- [ ] 工具调用显示为折叠条目，可展开查看参数和返回值
- [ ] 底部状态栏固定显示当前模式和会话名
- [ ] Shift+Tab 在 ask/plan/auto 间循环切换，状态栏即时更新

### 3.3 P1 功能详细需求

#### 3.3.1 三层记忆机制

**L1：对话历史**
- 原始 `messages` 数组（OpenAI 格式）
- 直接送 LLM，token 超预算时被部分替换

**L2：工作记忆**
- 结构化字段：`current_goal`、`completed_steps`、`key_decisions`、`failed_attempts`、`todo_items`
- 每次工具调用完成后增量更新（不调用 LLM）
- 压缩时 LLM 生成 `full_summary`，旧 L1 消息替换为注入 system prompt 的摘要消息
- 验收：压缩后 agent 仍能正确回答"你之前做了什么"

**L3：项目记忆**
- 读取项目目录下 `project_memory.md`（不存在则跳过）
- 文件内容注入 system prompt（位于其他内容之前）
- agent 可通过 `write_file` 工具修改此文件
- 验收：在 `project_memory.md` 中写入"代码风格：使用 4 空格缩进"，新会话中 agent 遵守此约定

#### 3.3.2 上下文压缩

**触发条件**：估算 messages token 数（`len(json.dumps(messages)) / 3`）超过 `context_window * CONTEXT_BUDGET_RATIO`（默认 0.7）

**压缩流程**：
1. 保留最近 10 条消息不压缩（保持近期上下文完整）
2. 用 LLM 将其余消息总结为 L2 `full_summary`
3. 旧消息替换为单条 `system` 角色的摘要消息
4. 更新 session JSON

**验收标准**：
- [ ] 压缩后 messages 长度明显减少
- [ ] 压缩后 agent 在同一任务中能继续正确操作
- [ ] `/compact` 命令可手动触发同样流程

#### 3.3.3 会话持久化

**Session JSON 结构**：
```json
{
  "id": "sess_20260801_abc123",
  "name": "重构认证模块",
  "created_at": "2026-08-01T10:00:00",
  "updated_at": "2026-08-01T10:45:00",
  "mode": "plan",
  "messages": [...],
  "working_memory": { "current_goal": "...", "completed_steps": [...] },
  "plan": { "goal": "...", "steps": [...] },
  "trusted_commands": ["pytest", "git status"],
  "todo_items": [...]
}
```

**存储路径**：`sessions/{id}.json`（相对于项目根目录）

**会话命名**：首次 LLM 回复后调用一次轻量 LLM 请求生成 ≤10 字的名称，用户可通过 `/rename <name>` 修改

**验收**：
- [ ] 退出后重启，`/resume <name>` 能恢复完整对话历史和工作记忆
- [ ] `/sessions` 列出所有历史会话（含名称、时间、步数）

#### 3.3.4 分级 bash 确认

**触发规则**：包含以下模式的命令首次执行时询问：
- 删除操作：`rm`、`rmdir`、`del`
- 权限提升：`sudo`、`su`
- 网络写操作：`git push`、`curl -X POST`、`wget -O`
- 管道执行：`| bash`、`| sh`、`| python`

**用户选择**：
- `[y] 此次执行`：仅本次
- `[a] 信任此类命令`：本会话内同类命令不再询问
- `[n] 拒绝`：返回拒绝 tool_result 给模型

**验收**：`rm -rf ./tmp` 首次执行时弹出确认，选 `[a]` 后同会话内再次执行 `rm` 不再询问

---

## 4. 非功能需求

### 4.1 配置

所有敏感配置通过 `.env` 文件提供（不入库，加入 `.gitignore`）：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `OPENAI_API_KEY` | 必填 | 模型 API key |
| `OPENAI_BASE_URL` | 必填 | OpenAI 兼容端点 |
| `MODEL_NAME` | 必填 | 如 `deepseek-chat` |
| `DEFAULT_MODE` | `auto` | 启动默认模式 |
| `MAX_STEPS` | `50` | 单轮任务最大步数 |
| `CONTEXT_BUDGET_RATIO` | `0.7` | 压缩触发阈值 |
| `CONTEXT_WINDOW` | `128000` | 模型 context window 大小 |

### 4.2 错误处理原则

- 工具执行错误：包装为 `tool_result` 送回模型，不抛异常中断循环
- LLM API 错误（超时、限速）：展示友好错误信息，允许用户重试
- JSON 解析错误（工具调用参数）：返回结构化错误描述给模型

### 4.3 性能预期

- 首 token 延迟：取决于模型，agent 本身无额外延迟
- 工具执行：本地操作 < 100ms；bash 命令按实际耗时
- 会话保存：每轮对话后异步写入 JSON（不阻塞主循环）

---

## 5. 项目边界（Out of Scope）

以下内容**明确不在**本次实现范围：

| 功能 | 排除理由 |
|------|----------|
| Web UI / 浏览器界面 | 项目要求 TUI，Web 增加前后端工作量 |
| RAG / 向量检索 | 128k+ context window 场景下非必需 |
| 跨会话的权限记忆 | trusted commands 仅当前会话有效，简化实现 |
| 多文件 diff 预览 | ask 模式只做简单文本确认，足够演示 |
| CI/CD 集成 | 纯本地工具 |
| 多用户 / 权限管理 | 单用户本地工具 |
| 并行 subagent | 终端输出交织，体验差；串行足够演示 |
| Skill 参数化模板（$ARGS 替换） | 静态 prompt 已够用，动态性由 agent 推理提供 |

---

## 6. 系统架构概览

```
main.py
└── tui/app.py          ← prompt_toolkit 事件循环入口
    ├── tui/renderer.py         ← rich 渲染：流式输出、工具面板、计划进度
    ├── tui/commands.py         ← 斜杠命令路由（含动态 skill 命令）
    └── core/loop.py            ← Agent 主循环
        ├── core/state.py           ← 全局状态（模式、步数、当前计划）
        ├── llm/client.py           ← OpenAI 兼容客户端
        ├── llm/stream.py           ← 流式响应处理
        ├── tools/executor.py       ← 工具执行器（含权限门）
        │   └── tools/*.py          ← 8+2 个工具（含 load_skill, dispatch_subagent）
        ├── plan/planner.py         ← 计划生成（LLM 调用）
        ├── plan/tracker.py         ← 计划步骤状态机
        ├── skills/
        │   ├── loader.py           ← 扫描 skill 目录，解析 SKILL.md
        │   ├── registry.py         ← SkillRegistry：index + 按需全量加载
        │   └── builtins.py         ← 内置 skill 定义（Python dict）
        ├── subagent/
        │   ├── runner.py           ← SubagentRunner：嵌套 AgentLoop
        │   └── roles.py            ← 内置角色模板（code_review 等）
        └── memory/
            ├── working_memory.py   ← L2 增量更新
            ├── session.py          ← JSON 持久化
            └── compressor.py       ← 上下文压缩（LLM 调用）
```

---

## 7. 开发里程碑

| 阶段 | 内容 | 目标日期 |
|------|------|----------|
| M1：骨架 | 主循环 + LLM 调用 + 基础工具（read/write/bash） + 简单 TUI | 尽早完成 |
| M2：核心功能 | 全部 8 工具 + 三模式 + 计划流程 + 流式输出 | M1+3天 |
| M3：记忆层 | L2 工作记忆 + 上下文压缩 + L3 项目记忆 + 会话 JSON | M2+2天 |
| M4：体验打磨 | 会话恢复 + Shift+Tab + 工具折叠展示 + 错误处理完善 | M3+2天 |
| M5：Skill & Subagent | Skill 加载/注册/触发 + Subagent 派发 + 内置角色 + TUI 渲染 | M4+2天 |
| M6：提交准备 | README.txt + 演示视频录制 + 仓库清理 | 2026-09-02 |

---

## 8. 演示视频脚本（参考）

2 分钟视频建议覆盖以下场景（可加速播放）：

1. **（0:00–0:30）plan 模式**：输入"给 calculator.py 添加单元测试"，展示计划生成→用户审批→逐步执行→测试通过全流程
2. **（0:30–1:00）auto 模式**：切换至 auto，输入"重构 utils.py 中重复的代码"，展示 agent 自主读取→修改→验证，工具调用折叠面板可见
3. **（1:00–1:30）/compact + 记忆**：触发 `/compact`，展示上下文压缩，压缩后继续提问验证 agent 仍记得任务背景
4. **（1:30–2:00）会话恢复**：退出后重启，`/resume` 恢复会话，继续之前的任务，简要讲解设计亮点

---

## 9. 风险与应对

| 风险 | 可能性 | 影响 | 应对 |
|------|--------|------|------|
| prompt_toolkit + rich 整合复杂度超预期 | 中 | 高 | M1 先用纯 rich 线性输出，M4 再优化 TUI |
| 上下文压缩逻辑导致 agent 失忆 | 中 | 中 | 保留最近 10 条消息不压缩，压缩后回归测试 |
| 模型不严格遵守工具调用格式 | 低 | 高 | 工具参数解析加防御性代码，错误时返回友好提示 |
| 演示视频时 API 超时 | 低 | 高 | 录制前测试网络，准备备用模型端点 |
| 时间不足导致部分 P2 功能缺失 | 中 | 低 | P2 功能（Shift+Tab、/sessions）可裁剪，不影响核心演示 |
