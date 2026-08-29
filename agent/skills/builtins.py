"""内置 Skill 定义：commit、review、test、refactor。"""

from __future__ import annotations

from agent.core.logger import get_logger

log = get_logger(__name__)

# 每个内置 skill 包含 description 和 prompt 正文
BUILTIN_SKILLS: dict[str, dict[str, str]] = {
    "commit": {
        "description": "生成规范的 git commit 消息并提交",
        "content": """\
## Skill: commit

分析当前 git diff（已暂存或未暂存），生成符合规范的 commit 消息，然后执行 git commit。

步骤：
1. 运行 `git diff --cached` 和 `git status` 了解改动
2. 分析改动类型（feat/fix/refactor/docs/test/chore 等）
3. 生成简洁的 commit 消息（中文或英文均可，标题不超过 72 字符）
4. 执行 `git add -A` 和 `git commit -m "<消息>"`

如果工作区无改动，告知用户并停止。
""",
    },
    "review": {
        "description": "对当前改动或指定代码进行代码审查",
        "content": """\
## Skill: review

对指定代码或当前 git diff 进行系统性代码审查。

审查维度：
1. **正确性**：逻辑是否正确，边界条件是否处理
2. **安全性**：是否存在注入、路径穿越、敏感信息泄漏等风险
3. **可读性**：命名是否清晰，代码结构是否合理
4. **性能**：是否存在明显的性能问题
5. **测试覆盖**：关键路径是否有测试

输出格式：
- 总体评价（1-2 句话）
- 问题列表（按严重程度排序：Critical / Major / Minor）
- 改进建议

若无指定代码，审查 `git diff HEAD` 的内容。
""",
    },
    "test": {
        "description": "为指定代码生成测试用例",
        "content": """\
## Skill: test

为指定的函数、模块或功能生成测试用例。

步骤：
1. 阅读目标代码，理解功能和接口
2. 识别测试场景：正常路径、边界条件、错误场景
3. 使用 pytest 编写测试，遵循项目现有测试风格
4. 测试文件放置在对应的 `tests/` 子目录下
5. 运行测试确认通过

测试原则：
- 只测外部行为（输入→输出），不测私有方法
- 文件操作使用 `tmp_path` fixture 隔离
- 优先集成测试，必要时 mock 外部依赖
""",
    },
    "refactor": {
        "description": "重构指定代码，提升可读性和可维护性",
        "content": """\
## Skill: refactor

对指定代码进行重构，提升代码质量。

重构原则：
1. **小步重构**：每次改动都保持测试通过
2. **不改行为**：重构不应改变外部可观测的行为
3. **提升可读性**：改善命名、消除魔法数字、减少嵌套
4. **消除重复**：提取公共逻辑，减少代码重复
5. **单一职责**：拆分过大的函数或类

步骤：
1. 先运行测试，确认基线通过
2. 进行小步重构
3. 每步重构后运行测试确认
4. 总结改动内容
""",
    },
}
