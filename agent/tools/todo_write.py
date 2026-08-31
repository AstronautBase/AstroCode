"""工具：管理 agent 的 todo 列表（存于会话状态）。"""

from __future__ import annotations
from agent.tools.executor import ToolResult

SCHEMA = {
    "name": "todo_write",
    "description": "管理任务列表。支持 add/complete/remove/list 操作。",
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["add", "complete", "remove", "list"],
                "description": "操作类型",
            },
            "items": {
                "type": "array",
                "items": {"type": "string"},
                "description": "add 时为任务文本列表；complete/remove 时为 ID 列表（整数字符串）或任务文本（按子串匹配）",
            },
        },
        "required": ["action"],
    },
}


def make_handler(store):
    """
    返回绑定了 store 的 handler。
    store 可以是有 .todo_items 属性的 AgentState（向后兼容），也可以是直接的 list[dict]（子 agent 隔离使用）。
    """
    # 闭包在装配阶段绑定 todo 的所有者：父 agent 使用 AgentState，子 agent
    # 使用独立 list。对模型暴露的 handler 签名因此无需感知状态来源。
    if hasattr(store, "todo_items"):
        def _get() -> list:
            return store.todo_items
        def _set(v: list) -> None:
            store.todo_items = v
    else:
        def _get() -> list:
            return store
        def _set(v: list) -> None:
            store.clear()
            store.extend(v)

    def _resolve_ids(items: list, todos: list) -> set[int]:
        """将 items 解析为 todo ID 集合：先尝试整数转换，失败则按文本子串匹配。"""
        ids: set[int] = set()
        for item in items:
            try:
                ids.add(int(item))
            except (ValueError, TypeError):
                text = str(item).strip()
                for t in todos:
                    if text in t["text"]:
                        ids.add(t["id"])
                        break
        return ids

    def _list_todos(_items: list | None) -> ToolResult:
        todos = _get()
        if not todos:
            return ToolResult(status="ok", output="（Todo 列表为空）")
        lines = [
            f"[{'x' if t['done'] else ' '}] {t['id']}. {t['text']}"
            for t in todos
        ]
        return ToolResult(status="ok", output="\n".join(lines))

    def _add_todos(items: list | None) -> ToolResult:
        if not items:
            return ToolResult(status="error", output="", error="add 操作需要提供 items")
        todos = _get()
        next_id = max((t["id"] for t in todos), default=0) + 1
        added = []
        for text in items:
            todos.append({"id": next_id, "text": str(text), "done": False})
            added.append(f"{next_id}. {text}")
            next_id += 1
        return ToolResult(status="ok", output="已添加：\n" + "\n".join(added))

    def _complete_todos(items: list | None) -> ToolResult:
        if not items:
            return ToolResult(status="error", output="", error="complete 操作需要提供 items（ID 列表）")
        todos = _get()
        ids = _resolve_ids(items, todos)
        completed = []
        for t in todos:
            if t["id"] in ids:
                t["done"] = True
                completed.append(str(t["id"]))
        if not completed:
            return ToolResult(status="error", output="", error=f"未找到 ID：{items}")
        return ToolResult(status="ok", output=f"已完成：{', '.join(completed)}")

    def _remove_todos(items: list | None) -> ToolResult:
        if not items:
            return ToolResult(status="error", output="", error="remove 操作需要提供 items（ID 列表）")
        todos = _get()
        ids = _resolve_ids(items, todos)
        before = len(todos)
        _set([t for t in todos if t["id"] not in ids])
        removed = before - len(_get())
        return ToolResult(status="ok", output=f"已删除 {removed} 项")

    _dispatch = {
        "list": _list_todos,
        "add": _add_todos,
        "complete": _complete_todos,
        "remove": _remove_todos,
    }

    def handler(action: str, items: list | None = None) -> ToolResult:
        # 单一入口按 action 分派，schema 的 enum 与内部操作可以直接对应。
        try:
            fn = _dispatch.get(action)
            if fn is None:
                return ToolResult(status="error", output="", error=f"未知 action：{action}，支持 add/complete/remove/list")
            return fn(items)
        except Exception as e:
            return ToolResult(status="error", output="", error=str(e))

    return handler
