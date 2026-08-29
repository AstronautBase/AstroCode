"""Skill 系统测试：SkillLoader、SkillRegistry、load_skill 工具、system prompt 注入。"""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.skills.builtins import BUILTIN_SKILLS
from agent.skills.loader import SkillEntry, SkillLoader
from agent.skills.registry import SkillRegistry


# ── T-29: SkillLoader & SkillRegistry ───────────────────────────────────────


class TestSkillLoader:
    def test_load_index_includes_builtins(self, tmp_path):
        """不存在外部目录时，内置 skill 均已加载。"""
        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        for name in BUILTIN_SKILLS:
            assert name in index, f"内置 skill '{name}' 缺失"

    def test_load_index_builtin_entry_has_description(self, tmp_path):
        """内置 skill 的 description 非空。"""
        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        for name, info in BUILTIN_SKILLS.items():
            entry = index[name]
            assert entry.description == info["description"]
            assert entry.path is None  # 内置 skill path 为 None

    def test_load_index_project_skill_overrides_builtin(self, tmp_path):
        """项目级 skill 覆盖同名内置 skill。"""
        skill_dir = tmp_path / ".astro" / "skills" / "commit"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            '---\ndescription: 自定义 commit skill\n---\n自定义 commit 内容',
            encoding="utf-8",
        )
        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        assert index["commit"].description == "自定义 commit skill"
        assert index["commit"].path is not None

    def test_load_index_nonexistent_dirs_skip_silently(self, tmp_path):
        """不存在的目录静默跳过，不报错。"""
        loader = SkillLoader()
        # tmp_path 内没有 .astro/skills，~/.astrocode/skills 可能不存在
        # 只需确保不抛异常
        index = loader.load_index(tmp_path)
        assert isinstance(index, dict)

    def test_load_content_builtin(self, tmp_path):
        """加载内置 skill 内容，返回非空字符串。"""
        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        entry = index["commit"]
        content = loader.load_content(entry)
        assert len(content) > 0

    def test_load_content_file_skill(self, tmp_path):
        """加载文件 skill 内容，去除 frontmatter 后返回正文。"""
        skill_dir = tmp_path / ".astro" / "skills" / "myscill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\ndescription: 测试 skill\n---\n## 正文内容\n这是 skill 正文。",
            encoding="utf-8",
        )
        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        entry = index["myscill"]
        content = loader.load_content(entry)
        assert "## 正文内容" in content
        assert "description:" not in content
        assert "---" not in content

    def test_load_content_crlf_handling(self, tmp_path):
        """CRLF 换行的 SKILL.md 能正确解析 frontmatter。"""
        skill_dir = tmp_path / ".astro" / "skills" / "crlf_skill"
        skill_dir.mkdir(parents=True)
        content_bytes = b"---\r\ndescription: CRLF test\r\n---\r\n## Body\r\nContent here."
        (skill_dir / "SKILL.md").write_bytes(content_bytes)
        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        assert "crlf_skill" in index
        assert index["crlf_skill"].description == "CRLF test"
        entry = index["crlf_skill"]
        body = loader.load_content(entry)
        assert "## Body" in body


class TestSkillRegistry:
    def _make_registry(self, tmp_path) -> SkillRegistry:
        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        return SkillRegistry(index, loader)

    def test_list_names_includes_builtins(self, tmp_path):
        reg = self._make_registry(tmp_path)
        names = reg.list_names()
        for name in BUILTIN_SKILLS:
            assert name in names

    def test_get_content_caches(self, tmp_path):
        reg = self._make_registry(tmp_path)
        c1 = reg.get_content("commit")
        c2 = reg.get_content("commit")
        assert c1 is c2  # 同一对象（缓存命中）

    def test_get_content_missing_raises_key_error(self, tmp_path):
        reg = self._make_registry(tmp_path)
        with pytest.raises(KeyError):
            reg.get_content("nonexistent_skill_xyz")

    def test_get_entry_missing_raises_key_error(self, tmp_path):
        reg = self._make_registry(tmp_path)
        with pytest.raises(KeyError):
            reg.get_entry("nonexistent_skill_xyz")

    def test_to_index_prompt_format(self, tmp_path):
        reg = self._make_registry(tmp_path)
        prompt = reg.to_index_prompt()
        assert "## 可用 Skills" in prompt
        assert "commit:" in prompt
        assert "review:" in prompt


# ── T-30: load_skill 工具 ────────────────────────────────────────────────────


class TestLoadSkillTool:
    def _make_registry(self, tmp_path) -> SkillRegistry:
        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        return SkillRegistry(index, loader)

    def test_load_existing_skill(self, tmp_path):
        from agent.tools.load_skill import make_handler
        reg = self._make_registry(tmp_path)
        handler = make_handler(reg)
        result = handler("commit")
        assert result.status == "ok"
        assert len(result.output) > 0

    def test_load_missing_skill_returns_error(self, tmp_path):
        from agent.tools.load_skill import make_handler
        reg = self._make_registry(tmp_path)
        handler = make_handler(reg)
        result = handler("nonexistent_xyz")
        assert result.status == "error"
        assert "nonexistent_xyz" in result.error


# ── T-30: SystemPromptBuilder skill_registry 注入 ────────────────────────────


class TestSystemPromptBuilderWithSkills:
    def test_skill_index_appended_when_registry_provided(self, tmp_path):
        from agent.core.state import AgentState, Mode
        from agent.memory.prompt_builder import SystemPromptBuilder
        from agent.memory.working_memory import WorkingMemory

        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        reg = SkillRegistry(index, loader)

        state = AgentState(mode=Mode.AUTO)
        wm = WorkingMemory()
        prompt = SystemPromptBuilder.build(state, wm, skill_registry=reg)
        assert "## 可用 Skills" in prompt
        assert "commit" in prompt

    def test_no_skill_section_when_registry_none(self):
        from agent.core.state import AgentState, Mode
        from agent.memory.prompt_builder import SystemPromptBuilder
        from agent.memory.working_memory import WorkingMemory

        state = AgentState(mode=Mode.AUTO)
        wm = WorkingMemory()
        prompt = SystemPromptBuilder.build(state, wm, skill_registry=None)
        assert "## 可用 Skills" not in prompt
