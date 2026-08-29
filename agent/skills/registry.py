"""Skill 注册表：索引管理 + 按需加载 + 内容缓存。"""

from __future__ import annotations

from agent.core.logger import get_logger
from agent.skills.loader import SkillEntry, SkillLoader

log = get_logger(__name__)


class SkillRegistry:
    def __init__(self, index: dict[str, SkillEntry], loader: SkillLoader) -> None:
        self._index = index          # name -> SkillEntry
        self._loader = loader
        self._cache: dict[str, str] = {}   # name -> 已加载的 prompt 正文

    def list_names(self) -> list[str]:
        return list(self._index.keys())

    def get_entry(self, name: str) -> SkillEntry:
        """返回 SkillEntry，skill 不存在时抛 KeyError。"""
        if name not in self._index:
            raise KeyError(f"Skill '{name}' 不存在")
        return self._index[name]

    def get_content(self, name: str) -> str:
        """返回 skill 的完整 prompt 正文，首次加载后缓存。skill 不存在时抛 KeyError。"""
        if name not in self._index:
            raise KeyError(f"Skill '{name}' 不存在")
        if name not in self._cache:
            entry = self._index[name]
            self._cache[name] = self._loader.load_content(entry)
            log.debug("已缓存 skill '%s' 内容（%d 字符）", name, len(self._cache[name]))
        return self._cache[name]

    def to_index_prompt(self) -> str:
        """
        返回可注入 system prompt 的 skill 列表文本。
        格式：## 可用 Skills\n- name: description\n...
        """
        if not self._index:
            return ""
        lines = ["## 可用 Skills"]
        for name, entry in self._index.items():
            desc = entry.description or "（无描述）"
            lines.append(f"- {name}: {desc}")
        lines.append("\n使用 load_skill 工具获取某个 skill 的完整内容，或输入 /<skill-name> 直接激活。")
        return "\n".join(lines)
