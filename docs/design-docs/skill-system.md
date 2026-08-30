# Skill 系统设计

设计日期：2026-08-29  
状态：草稿

---

## 一、问题与动机

当前 AstroCode 的能力完全依赖 LLM 的通用推理，缺乏可复用的"专项行为模板"。Skill 系统允许用户（或项目）定义一组预设 prompt，在需要时一键注入对话，使 agent 立即以特定角色/风格执行任务。

典型场景：
- `/commit` — agent 按规范生成并提交 git commit
- `/review` — agent 以资深工程师视角进行代码审查
- `/refactor` — agent 以重构专家视角改善代码质量

---

## 二、Skill 目录结构

Skill 以**目录**为单位组织，目录名即命令名。支持两级目录：

```
~/.astrocode/skills/          # 全局 skill（用户级，跨项目通用）
├── commit/
│   └── SKILL.md
├── review/
│   ├── SKILL.md
│   └── checklist.md          # 供 agent 在 SKILL.md 中引用的参考资料
└── refactor/
    ├── SKILL.md
    └── examples/
        └── before_after.py

{cwd}/.astro/skills/          # 项目级 skill（仅当前项目生效）
└── deploy/
    ├── SKILL.md
    └── deploy_checklist.md
```

**优先级**：同名 skill 时，项目级覆盖全局级。

---

## 三、SKILL.md 格式

```markdown
---
description: 生成符合规范的 git commit message 并执行提交
---

你是一名遵循 Conventional Commits 规范的工程师。

请执行以下步骤：
1. 用 `git diff --staged` 查看暂存区变更
2. 根据变更内容生成简洁的 commit message（格式：type(scope): subject）
3. 用 bash 工具执行 `git commit -m "..."`

commit type 规范：feat / fix / docs / refactor / test / chore
```

**frontmatter 字段**：

| 字段 | 必填 | 说明 |
|------|------|------|
| `description` | 推荐 | 一句话描述，出现在 skill index 中供 agent 判断是否触发 |

frontmatter 可省略。若无 `description`，skill index 中该条目显示为"(无描述)"。

---

## 四、加载机制（两阶段）

### 阶段 1 — 启动时构建 Index

`SkillLoader` 在 agent 启动时扫描两个目录，构建 skill index：

```python
{
  "commit":  {"description": "生成规范的 git commit message 并执行提交", "path": "~/.astrocode/skills/commit"},
  "review":  {"description": "对代码进行全面审查，找出潜在问题",        "path": "{cwd}/.astro/skills/review"},
  "deploy":  {"description": "执行部署流程并验证结果",                  "path": "{cwd}/.astro/skills/deploy"},
}
```

`SystemPromptBuilder` 将 index 注入 system prompt：

```
## 可用 Skills
以下 skills 已加载，你可以通过 load_skill(name) 获取完整 prompt：
- commit: 生成规范的 git commit message 并执行提交
- review: 对代码进行全面审查，找出潜在问题
- deploy: 执行部署流程并验证结果

如果用户的任务与某个 skill 高度相关，主动加载并遵循其指引。
```

### 阶段 2 — 按需全量加载

Agent 调用 `load_skill(name)` 工具，返回 SKILL.md 的完整内容（去除 frontmatter 后的 prompt 正文）。Agent 据此调整自己的后续行为。

**agent 自主触发场景**：用户说"帮我提交代码"，agent 判断 `commit` skill 相关，主动调用 `load_skill("commit")` 获取完整指引。

---

## 五、用户显式触发（`/<skill-name>`）

用户输入 `/<skill-name>` 时：

1. `CommandRouter` 查动态 skill 注册表，识别为 skill 命令
2. 加载对应 SKILL.md 的完整内容
3. 将 skill 内容以 **user message** 形式注入对话（agent 视其为用户发来的任务指令）
4. 用户在 `/<skill-name>` 后跟的文本（如 `/review 请关注安全性`）是**普通用户提示词**，作为紧随其后的对话上下文，与 skill 注入无关

示例：

```
用户输入：/review 请重点关注安全性
注入消息：[SKILL.md 的 prompt 正文]
后续消息：请重点关注安全性
```

Agent 先处理 skill prompt，再结合用户追加的提示词执行。

---

## 六、模块设计

### `agent/skills/loader.py` — SkillLoader

```python
@dataclass
class SkillEntry:
    name: str
    description: str
    path: Path           # SKILL.md 所在目录

class SkillLoader:
    def load_index(self, cwd: Path) -> dict[str, SkillEntry]:
        """扫描全局和项目目录，返回 skill index（项目级覆盖同名全局）"""

    def load_content(self, entry: SkillEntry) -> str:
        """读取 SKILL.md，去除 frontmatter，返回 prompt 正文"""
```

### `agent/skills/registry.py` — SkillRegistry

```python
class SkillRegistry:
    def __init__(self, index: dict[str, SkillEntry]): ...

    def list_names(self) -> list[str]: ...
    def get_description(self, name: str) -> str: ...
    def get_content(self, name: str) -> str:
        """全量加载 SKILL.md 内容，首次加载后缓存"""
    def to_index_prompt(self) -> str:
        """生成注入 system prompt 的 skill index 文本"""
```

### `agent/tools/load_skill.py` — load_skill 工具

```python
SCHEMA = {
    "name": "load_skill",
    "description": "加载指定 skill 的完整 prompt 内容，用于了解如何执行特定类型任务",
    "parameters": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "skill 名称"}
        },
        "required": ["name"]
    }
}

def make_handler(skill_registry: SkillRegistry) -> callable:
    def handler(name: str) -> ToolResult: ...
    return handler
```

---

## 七、内置 Skill 示例

项目内置以下 skill，以 Python dict 形式定义在 `agent/skills/builtins.py` 中（避免文件路径依赖，便于项目克隆后开箱即用）。用户可在 `{cwd}/.astro/skills/` 或 `~/.astrocode/skills/` 中创建同名目录覆盖。

| 名称 | 描述 |
|------|------|
| `commit` | 生成符合 Conventional Commits 规范的提交信息并执行 |
| `review` | 全面代码审查（bug、安全性、可维护性） |
| `test` | 为指定模块生成 pytest 测试，覆盖边界情况 |
| `refactor` | 识别重构点并改善代码结构，保持外部行为不变 |

**加载优先级**（从高到低）：项目级 `.astro/skills/` > 全局 `~/.astrocode/skills/` > 内置 Python dict

---

## 八、与 Subagent 的关系

SKILL.md 就是 prompt，其中可以自然地写"请派一个 subagent 去做 X"——agent 会照着执行，调用 `dispatch_subagent` 工具。Skill 系统本身不感知 subagent，两者通过主 agent 的推理自然联动。

---

## 九、测试接缝

1. `SkillLoader.load_index(cwd)` — 给定模拟目录结构，验证项目级覆盖全局级、无目录时返回空
2. `SkillLoader.load_content(entry)` — 验证 frontmatter 被正确去除，正文完整返回
3. `SkillRegistry.to_index_prompt()` — 验证输出包含所有 skill 名称和描述
4. `load_skill` 工具 handler — skill 不存在时返回 error ToolResult
5. CommandRouter — `/<skill-name>` 触发时注入正确内容，未知命令走原有错误提示

---

## 十、Out of Scope（本设计范围内不实现）

- Skill 参数化（`$ARGS`、`$INPUT` 模板替换）——skill prompt 是静态文本，动态性由 agent 推理提供
- Skill 版本管理
- Skill 共享/发布平台
- Skill 执行权限控制（工具子集限制）
