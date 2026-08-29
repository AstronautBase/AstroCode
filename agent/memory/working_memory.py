"""L2 工作记忆：结构化字段，每次工具调用后增量更新。"""

from __future__ import annotations

from dataclasses import dataclass, field

_MAX_ITEMS = 20
_RECENT_DISPLAY: int = 10  # to_system_prompt_section() 中展示最近步骤数


@dataclass
class WorkingMemory:
    current_goal: str = ""
    completed_steps: list[str] = field(default_factory=list)
    key_decisions: list[str] = field(default_factory=list)
    failed_attempts: list[str] = field(default_factory=list)
    todo_items: list[dict] = field(default_factory=list)
    full_summary: str = ""  # 由 Compressor 在压缩时填充

    def update(self, tool_name: str, tool_args: dict, result) -> None:
        """工具调用完成后增量更新记忆字段。"""
        # 生成简短描述（仅取第一个参数值作为预览）
        first_val = next(iter(tool_args.values()), "") if tool_args else ""
        preview = str(first_val)[:60]
        entry = f"{tool_name}({preview})"

        if result.status == "ok":
            self.completed_steps.append(entry)
            if len(self.completed_steps) > _MAX_ITEMS:
                self.completed_steps = self.completed_steps[-_MAX_ITEMS:]
        else:
            fail_entry = f"{tool_name}: {str(result.error)[:100]}"
            self.failed_attempts.append(fail_entry)
            if len(self.failed_attempts) > _MAX_ITEMS:
                self.failed_attempts = self.failed_attempts[-_MAX_ITEMS:]

    def to_system_prompt_section(self) -> str:
        """格式化为注入 system prompt 的文本片段。内容为空时返回空字符串。"""
        has_content = any([
            self.current_goal,
            self.completed_steps,
            self.key_decisions,
            self.failed_attempts,
            self.todo_items,
            self.full_summary,
        ])
        if not has_content:
            return ""

        lines: list[str] = ["## 工作记忆"]

        if self.current_goal:
            lines.append(f"当前目标：{self.current_goal}")

        if self.full_summary:
            lines.append(f"\n历史摘要：\n{self.full_summary}")

        if self.completed_steps:
            lines.append("\n已完成步骤：")
            for s in self.completed_steps[-_RECENT_DISPLAY:]:  # 只展示最近 _RECENT_DISPLAY 条
                lines.append(f"  - {s}")

        if self.failed_attempts:
            lines.append("\n失败尝试：")
            for f in self.failed_attempts[-5:]:
                lines.append(f"  - {f}")

        if self.key_decisions:
            lines.append("\n关键决策：")
            for d in self.key_decisions[-5:]:
                lines.append(f"  - {d}")

        if self.todo_items:
            pending = [t for t in self.todo_items if not t.get("done")]
            if pending:
                lines.append("\n待办事项：")
                for t in pending[:10]:
                    lines.append(f"  ☐ {t.get('text', '')}")

        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "current_goal": self.current_goal,
            "completed_steps": self.completed_steps,
            "key_decisions": self.key_decisions,
            "failed_attempts": self.failed_attempts,
            "todo_items": self.todo_items,
            "full_summary": self.full_summary,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "WorkingMemory":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
