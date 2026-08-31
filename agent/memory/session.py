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
    """可持久化的完整会话：原始消息、L2 记忆、计划和授权状态。"""
    id: str = field(default_factory=lambda: f"sess_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:6]}")
    name: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    mode: str = "auto"
    messages: list[dict] = field(default_factory=list)
    working_memory: WorkingMemory = field(default_factory=WorkingMemory)
    plan: dict | None = None
    plan_path: str | None = None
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
    """以一个 JSON 文件对应一个会话的轻量存储。"""

    def __init__(self, sessions_dir: Path = SESSIONS_DIR):
        self.dir = sessions_dir
        self.dir.mkdir(exist_ok=True)

    def save(self, session: Session) -> None:
        """序列化 Session 到 {id}.json，写入失败时打印警告。"""
        # touch 在保存边界更新时间；调用方无需在每次消息或工具变更时手动维护。
        session.touch()
        path = self.dir / f"{session.id}.json"
        data = {
            "id": session.id,
            "name": session.name,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
            "mode": session.mode,
            "messages": session.messages,
            "working_memory": session.working_memory.to_dict(),
            "plan": session.plan,
            "plan_path": session.plan_path,
            "trusted_commands": session.trusted_commands,
            "todo_items": session.todo_items,
        }
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as e:
            print(f"[警告] 会话保存失败: {e}")

    def load(self, id_or_name: str) -> Session:
        """按完整 ID、ID 前缀或名称加载会话，找不到时抛 FileNotFoundError。"""
        # 安全检查：禁止路径穿越（不允许 / \ .. 等）
        if any(c in id_or_name for c in ("/", "\\", "..")):
            raise FileNotFoundError(f"非法会话标识符: {id_or_name}")

        # 1. 完整 ID 精确匹配
        exact = self.dir / f"{id_or_name}.json"
        if exact.exists() and exact.parent.resolve() == self.dir.resolve():
            return self._parse(exact)

        all_files = list(self.dir.glob("*.json"))

        # 2. ID 前缀匹配
        prefix_matches = [f for f in all_files if f.stem.startswith(id_or_name)]
        if prefix_matches:
            return self._parse(prefix_matches[0])

        # 3. 名称匹配
        for f in all_files:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if data.get("name") == id_or_name:
                    return self._parse(f)
            except (json.JSONDecodeError, OSError):
                continue

        raise FileNotFoundError(f"找不到会话: {id_or_name}")

    def list(self) -> list[SessionSummary]:
        """列出所有会话摘要，按 updated_at 降序（ISO 字符串字典序即时间序）。"""
        summaries: list[SessionSummary] = []
        for path in self.dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                summaries.append(SessionSummary(
                    id=data["id"],
                    name=data.get("name", ""),
                    updated_at=data.get("updated_at", ""),
                    step_count=len(data.get("messages", [])),
                ))
            except (json.JSONDecodeError, KeyError, OSError):
                continue
        summaries.sort(key=lambda s: s.updated_at, reverse=True)
        return summaries

    def _parse(self, path: Path) -> Session:
        """从 JSON 文件解析 Session 对象。"""
        # working_memory 单独交给 from_dict 处理，集中兼容事件模型的历史格式。
        data = json.loads(path.read_text(encoding="utf-8"))
        wm_data = data.pop("working_memory", {})
        fields = {k: v for k, v in data.items() if k in Session.__dataclass_fields__}
        session = Session(**fields)
        session.working_memory = WorkingMemory.from_dict(wm_data)
        return session
