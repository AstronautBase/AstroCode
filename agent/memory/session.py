"""会话持久化：Session 数据结构 + JSON 文件读写。"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from agent.memory.working_memory import WorkingMemory

SESSIONS_DIR = Path("sessions")


@dataclass
class Session:
    id: str = field(default_factory=lambda: f"sess_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:6]}")
    name: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    mode: str = "auto"
    messages: list[dict] = field(default_factory=list)
    working_memory: WorkingMemory = field(default_factory=WorkingMemory)
    plan: dict | None = None
    trusted_commands: list[str] = field(default_factory=list)
    todo_items: list[dict] = field(default_factory=list)

    def touch(self) -> None:
        self.updated_at = datetime.now(timezone.utc).isoformat()


@dataclass
class SessionSummary:
    id: str
    name: str
    updated_at: str
    step_count: int


class SessionStore:
    def __init__(self, sessions_dir: Path = SESSIONS_DIR):
        self.dir = sessions_dir
        self.dir.mkdir(exist_ok=True)

    def save(self, session: Session) -> None:
        raise NotImplementedError  # T-18 实现

    def load(self, id_or_name: str) -> Session:
        raise NotImplementedError  # T-18 实现

    def list(self) -> list[SessionSummary]:
        raise NotImplementedError  # T-18 实现
