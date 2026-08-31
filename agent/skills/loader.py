"""Skill 加载器：扫描目录，解析 SKILL.md frontmatter，构建 SkillEntry 索引。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import logging

from agent.skills.builtins import BUILTIN_SKILLS

log = logging.getLogger(__name__)

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)


@dataclass
class SkillEntry:
    """Skill 的轻量索引项；正文延迟加载，内置 skill 用 path=None 表示。"""
    name: str
    description: str
    path: Path | None  # None 表示内置 skill（content 存于 builtins）


class SkillLoader:
    """
    扫描 skill 目录，加载 SkillEntry 索引。
    优先级：项目级 ({cwd}/.astro/skills/) > 全局 (~/.astrocode/skills/) > 内置
    """

    def load_index(self, cwd: Path) -> dict[str, SkillEntry]:
        """
        扫描 skill 目录，返回 name -> SkillEntry 映射。
        项目级同名 skill 覆盖全局，全局覆盖内置。
        """
        # 先建立最低优先级的内置项，再依次扫描全局和项目目录；同名赋值
        # 即覆盖旧项，因此扫描顺序直接表达了优先级。
        entries: dict[str, SkillEntry] = {}

        # 内置 skill（最低优先级）
        for name, info in BUILTIN_SKILLS.items():
            entries[name] = SkillEntry(
                name=name,
                description=info.get("description", ""),
                path=None,
            )

        # 全局 skill 目录
        global_dir = Path.home() / ".astrocode" / "skills"
        self._scan_dir(global_dir, entries)

        # 项目级 skill 目录（最高优先级）
        project_dir = cwd / ".astro" / "skills"
        self._scan_dir(project_dir, entries)

        log.info("Skill index 加载完成，共 %d 个 skill", len(entries))
        return entries

    def _scan_dir(self, directory: Path, entries: dict[str, SkillEntry]) -> None:
        """扫描目录下的 SKILL.md 文件，写入 entries（覆盖同名）。"""
        # 索引阶段只读 frontmatter，不加载正文，避免启动时把所有 skill 都
        # 注入上下文；模型真正需要时再由 SkillRegistry 按名称加载。
        if not directory.exists():
            return
        for skill_file in directory.glob("*/SKILL.md"):
            name = skill_file.parent.name
            try:
                text = skill_file.read_text(encoding="utf-8")
                description = self._parse_description(text)
                entries[name] = SkillEntry(name=name, description=description, path=skill_file)
                log.debug("已加载 skill 文件: %s (desc=%s)", skill_file, description[:40])
            except OSError as e:
                log.warning("读取 skill 文件失败 %s: %s", skill_file, e)

    def _parse_description(self, text: str) -> str:
        """从 SKILL.md 的 YAML frontmatter 解析 description 字段。"""
        m = _FRONTMATTER_RE.match(text)
        if not m:
            return ""
        for line in m.group(1).splitlines():
            if line.startswith("description:"):
                value = line[len("description:"):].strip().strip('"').strip("'")
                return value
        return ""

    def load_content(self, entry: SkillEntry) -> str:
        """
        加载 skill 的完整 prompt 正文（去除 YAML frontmatter）。
        内置 skill 直接返回 builtins 中的 content。
        """
        if entry.path is None:
            # 内置 skill
            info = BUILTIN_SKILLS.get(entry.name, {})
            return info.get("content", "")

        try:
            text = entry.path.read_text(encoding="utf-8")
        except OSError as e:
            log.warning("读取 skill 内容失败 %s: %s", entry.path, e)
            return ""

        # 去除 frontmatter，返回的纯正文才是可以直接交给 LLM 的指导内容。
        m = _FRONTMATTER_RE.match(text)
        if m:
            body = text[m.end():].lstrip("\r\n")
        else:
            body = text
        return body
