"""L2 工作记忆：结构化字段，每次工具调用后增量更新。"""

from __future__ import annotations

from dataclasses import dataclass, field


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
        raise NotImplementedError  # T-17 实现

    def to_system_prompt_section(self) -> str:
        """格式化为注入 system prompt 的文本片段。"""
        raise NotImplementedError  # T-17 实现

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
