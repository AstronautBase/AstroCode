"""Subagent 系统测试：roles、SubagentRunner、dispatch_subagent 工具。"""

from __future__ import annotations

import pytest

from agent.subagent.roles import BUILTIN_ROLES, build_system_prompt


# ── T-32: roles.py ──────────────────────────────────────────────────────────


class TestBuildSystemPrompt:
    def test_with_known_role(self):
        prompt = build_system_prompt(role="code_review", goal="审查这个文件")
        assert "code_review" in prompt
        assert "审查这个文件" in prompt

    def test_with_no_role(self):
        prompt = build_system_prompt(role=None, goal="完成某任务")
        assert "完成某任务" in prompt
        assert "编程助手" in prompt

    def test_context_appended(self):
        prompt = build_system_prompt(role=None, goal="goal", context="重要背景信息")
        assert "重要背景信息" in prompt
        assert "背景信息" in prompt

    def test_empty_context_not_appended(self):
        prompt = build_system_prompt(role=None, goal="goal", context="")
        assert "背景信息" not in prompt

    def test_none_context_not_appended(self):
        prompt = build_system_prompt(role=None, goal="goal", context=None)
        assert "背景信息" not in prompt

    def test_all_builtin_roles_defined(self):
        for role in ["code_review", "test_writer", "doc_writer", "refactor"]:
            assert role in BUILTIN_ROLES
            prompt = build_system_prompt(role=role, goal="测试目标")
            assert len(prompt) > 10


# ── T-32: SubagentRunner ──────────────────────────────────────────────────────


class TestSubagentRunner:
    def test_depth_limit_raises_runtime_error(self):
        """depth >= MAX_DEPTH 时 run() 立即抛 RuntimeError。"""
        from agent.subagent.runner import MAX_DEPTH, SubagentRunner

        runner = SubagentRunner(
            llm_client=None,
            registry=None,
            config=None,
            system_prompt="test",
            depth=MAX_DEPTH,
        )
        with pytest.raises(RuntimeError, match="嵌套深度"):
            runner.run("任何目标")

    def test_run_uses_max_steps(self):
        """SubagentRunner 使用 self.max_steps 而非 config.max_steps。"""
        from unittest.mock import MagicMock, patch

        from agent.core.config import Config
        from agent.subagent.runner import SubagentRunner

        # 必须使用真正的 dataclass，dataclasses.replace() 才能正常工作
        mock_config = Config(
            api_key="test", base_url="http://test", model="test",
            max_steps=50,
        )

        # 记录传入 AgentLoop 的 config.max_steps
        captured = {}

        def fake_loop_init(self, config, state, registry, **kwargs):
            captured["max_steps"] = config.max_steps
            self.config = config
            self.state = state
            self.registry = registry
            self.llm = MagicMock()
            from agent.memory.working_memory import WorkingMemory
            self.working_memory = WorkingMemory()
            self.messages = []
            self.project_memory = ""
            self.skill_registry = None
            self.on_token = kwargs.get("on_token", lambda t: None)
            self.on_tool_start = kwargs.get("on_tool_start", lambda n, a: None)
            self.on_tool_end = kwargs.get("on_tool_end", lambda n, r, s: None)
            self._confirm_callback = None
            from agent.tools.executor import ToolExecutor
            self.executor = ToolExecutor(state, registry)

        def fake_loop_run(self, goal):
            return "子 agent 完成"

        with (
            patch("agent.core.loop.AgentLoop.__init__", fake_loop_init),
            patch("agent.core.loop.AgentLoop.run", fake_loop_run),
        ):
            runner = SubagentRunner(
                llm_client=MagicMock(),
                registry=MagicMock(),
                config=mock_config,
                system_prompt="test",
                max_steps=10,  # 与 config.max_steps=50 不同
                depth=0,
            )
            result = runner.run("test goal")

        assert captured["max_steps"] == 10
        assert result == "子 agent 完成"


# ── T-33: dispatch_subagent 工具 ─────────────────────────────────────────────


class TestDispatchSubagentTool:
    def _make_mock_handler(self, expected_result="子任务完成"):
        """构造一个 mock dispatch_subagent handler，SubagentRunner.run 返回固定结果。"""
        from unittest.mock import MagicMock, patch

        from agent.core.config import Config
        from agent.tools.dispatch_subagent import make_handler

        mock_config = MagicMock(spec=Config)
        mock_config.max_steps = 50
        mock_config.model = "test-model"
        mock_config.api_key = "test"
        mock_config.base_url = "http://test"
        mock_config.context_window = 4096
        mock_config.context_budget_ratio = 0.7
        mock_config.log_level = "INFO"

        handler = make_handler(
            llm_client=MagicMock(),
            registry=MagicMock(),
            config=mock_config,
            current_depth=0,
        )
        return handler, expected_result

    def test_unknown_role_returns_error(self):
        from unittest.mock import MagicMock
        from agent.tools.dispatch_subagent import make_handler

        handler = make_handler(
            llm_client=MagicMock(),
            registry=MagicMock(),
            config=MagicMock(),
            current_depth=0,
        )
        result = handler(goal="某任务", role="nonexistent_role_xyz")
        assert result.status == "error"
        assert "nonexistent_role_xyz" in result.error

    def test_known_roles_accepted(self):
        """已知角色不触发 role 验证错误（实际执行通过 mock）。"""
        from unittest.mock import MagicMock, patch

        from agent.tools.dispatch_subagent import make_handler
        from agent.subagent.runner import SubagentRunner

        handler = make_handler(
            llm_client=MagicMock(),
            registry=MagicMock(),
            config=MagicMock(),
            current_depth=0,
        )
        for role in BUILTIN_ROLES:
            with patch.object(SubagentRunner, "run", return_value="ok"):
                result = handler(goal="test", role=role)
            assert result.status == "ok", f"role={role} 应当被接受"

    def test_no_role_accepted(self):
        """role=None 正常执行。"""
        from unittest.mock import MagicMock, patch

        from agent.tools.dispatch_subagent import make_handler
        from agent.subagent.runner import SubagentRunner

        handler = make_handler(
            llm_client=MagicMock(),
            registry=MagicMock(),
            config=MagicMock(),
            current_depth=0,
        )
        with patch.object(SubagentRunner, "run", return_value="完成"):
            result = handler(goal="完成某任务")
        assert result.status == "ok"
        assert result.output == "完成"

    def test_depth_limit_returns_error(self):
        """SubagentRunner 深度超限时返回 error ToolResult。"""
        from unittest.mock import MagicMock

        from agent.core.config import Config
        from agent.subagent.runner import MAX_DEPTH
        from agent.tools.dispatch_subagent import make_handler

        real_config = Config(
            api_key="test", base_url="http://test", model="test",
            max_steps=50,
        )
        handler = make_handler(
            llm_client=MagicMock(),
            registry=MagicMock(),
            config=real_config,
            current_depth=MAX_DEPTH,  # 已达上限
        )
        result = handler(goal="test")
        assert result.status == "error"
        assert "深度" in result.error or "MAX_DEPTH" in result.error or "上限" in result.error


# ── T-31: CommandRouter 动态 skill 路由 ──────────────────────────────────────


class TestCommandRouterSkill:
    def _make_router(self, tmp_path):
        from unittest.mock import MagicMock

        from agent.core.state import AgentState, Mode
        from agent.skills.loader import SkillLoader
        from agent.skills.registry import SkillRegistry
        from agent.tui.commands import CommandRouter

        state = AgentState(mode=Mode.AUTO)
        loop = MagicMock()
        loop.messages = []
        renderer = MagicMock()

        loader = SkillLoader()
        index = loader.load_index(tmp_path)
        skill_registry = SkillRegistry(index, loader)

        router = CommandRouter(state, loop, renderer, skill_registry=skill_registry)
        return router, loop, renderer

    def test_known_skill_command_returns_content(self, tmp_path):
        """/commit 返回 skill 内容（str），由调用方传给 loop.run()，不预注入 messages。"""
        router, loop, renderer = self._make_router(tmp_path)
        result = router.dispatch("/commit")
        assert isinstance(result, str) and len(result) > 0
        # 无 extra_text 时不预注入 messages，由 loop.run() 负责追加
        assert len(loop.messages) == 0
        renderer.print_status.assert_called()

    def test_known_skill_with_extra_text(self, tmp_path):
        """/commit 补充说明：skill 内容注入 messages，返回 extra_text。"""
        router, loop, renderer = self._make_router(tmp_path)
        result = router.dispatch("/commit 补充说明")
        # skill 内容已注入 messages，extra_text 作为返回值
        assert isinstance(result, str)
        assert result == "补充说明"
        assert len(loop.messages) == 1  # skill 内容已注入
        assert loop.messages[0]["role"] == "user"

    def test_unknown_command_shows_error(self, tmp_path):
        """未知命令既不是内置命令也不是 skill，显示错误提示。"""
        router, loop, renderer = self._make_router(tmp_path)
        router.dispatch("/totally_unknown_cmd_xyz")
        renderer.print_error.assert_called()


# ── Task-8: todo 隔离 ─────────────────────────────────────────────────────────


class TestTodoIsolation:
    def test_subagent_todo_does_not_affect_parent(self):
        """子 agent 调用 todo_write 后，父 agent 的 todo_items 不变。"""
        from agent.tools.todo_write import make_handler
        from agent.core.state import AgentState, Mode

        parent_state = AgentState(mode=Mode.AUTO)
        parent_state.todo_items = []

        parent_handler = make_handler(parent_state)
        parent_handler(action="add", items=["父级任务"])
        assert len(parent_state.todo_items) == 1

        child_todos: list[dict] = []
        child_handler = make_handler(child_todos)
        child_handler(action="add", items=["子级任务"])

        assert len(parent_state.todo_items) == 1
        assert parent_state.todo_items[0]["text"] == "父级任务"
        assert len(child_todos) == 1
        assert child_todos[0]["text"] == "子级任务"

    def test_make_handler_with_plain_list(self):
        """make_handler 接受纯 list[dict] 时正常工作。"""
        from agent.tools.todo_write import make_handler

        store: list[dict] = []
        handler = make_handler(store)
        result = handler(action="add", items=["任务1"])
        assert result.status == "ok"
        assert len(store) == 1

    def test_make_handler_with_state_still_works(self):
        """make_handler 接受 AgentState 时向后兼容。"""
        from agent.tools.todo_write import make_handler
        from agent.core.state import AgentState, Mode

        state = AgentState(mode=Mode.AUTO)
        handler = make_handler(state)
        result = handler(action="add", items=["任务"])
        assert result.status == "ok"
        assert len(state.todo_items) == 1
