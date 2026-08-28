# T-08 工具层设计文档

## 概述

本文档记录 AstroCode 5 个新增工具的设计决策：`edit_file`、`glob`、`grep`、`list_dir`、`todo_write`。这 5 个工具与 M1 已有工具（`read_file`、`write_file`、`bash`）共同构成完整的 8 工具集。

所有工具遵循统一规范：
- 每个工具文件包含 `SCHEMA: dict` 和 `handler: callable`
- `handler` 返回 `ToolResult(status, output, error)` 
- 异常捕获后返回 `ToolResult(status="error", error=str(e))`，不向上抛出
- 路径操作使用 `pathlib.Path`，用 `resolve()` 规范化后检查路径安全

---

## edit_file

### 职责

精确替换文件中的字符串，用于精确编辑文件内容而不是整体覆写。

### 接口

```python
handler(path: str, old_string: str, new_string: str) -> ToolResult
```

### 算法

1. 用 `pathlib.Path(path).resolve()` 规范化路径
2. 读取文件完整内容（UTF-8）
3. 计算 `count = content.count(old_string)`
   - `count == 0`：返回 error（"old_string 在文件中未找到"）
   - `count > 1`：返回 error（"old_string 出现 N 次，请提供更多上下文以唯一确定替换位置"）
   - `count == 1`：执行替换
4. `content.replace(old_string, new_string, 1)` 替换第一个匹配
5. 写回文件
6. 返回 `ToolResult(status="ok", output=str(path))`

### 设计决策

- **唯一性检查**：防止意外替换多处，符合 Claude Code 的 Edit 工具行为规范
- **不使用正则**：精确字符串匹配，避免特殊字符转义歧义
- **count() 而非 find()**：一次扫描即可知道出现次数，简洁高效

---

## glob

### 职责

按 glob 模式匹配文件路径，返回文件列表。

### 接口

```python
handler(pattern: str, path: str = ".") -> ToolResult
```

### 算法

1. `base = Path(path or ".").resolve()`
2. `matches = list(base.rglob(pattern))`（使用 `pathlib` 的递归 glob）
3. 若 `matches` 为空：返回 `ToolResult(status="ok", output="无匹配文件")`
4. 将每个路径转为相对路径字符串，换行拼接
5. 返回 `ToolResult(status="ok", output="\n".join(strs))`

### 设计决策

- **无匹配不报错**：符合 T-08 AC，空结果是正常场景
- **返回相对路径**：相对于 base 的相对路径对 LLM 更易读
- **rglob vs glob**：rglob 默认递归，符合"全项目搜索"的使用场景

---

## grep

### 职责

在文件或目录中递归搜索正则表达式，返回匹配行列表。

### 接口

```python
handler(pattern: str, path: str, flags: str = "") -> ToolResult
```

`flags`：支持 `"i"` 忽略大小写、`"m"` 多行模式等（对应 `re.IGNORECASE` 等）。

### 算法

1. 编译正则：`re.compile(pattern, parse_flags(flags))`
2. 判断 `path` 是文件还是目录：
   - 文件：只搜索该文件
   - 目录：`rglob("*")` 遍历，跳过二进制文件（`UnicodeDecodeError` 时跳过）
3. 对每个文件，逐行 `re.search(compiled, line)`
4. 命中则追加 `"文件名:行号:匹配行内容"` 到结果列表
5. 无匹配时返回提示，不报错

### 输出格式

```
path/to/file.py:42:    def handler(path: str, old_string: str) -> ToolResult:
path/to/other.py:17:SCHEMA = {"name": "edit_file", ...}
```

### 设计决策

- **跳过二进制文件**：解码失败时 `continue`，避免崩溃
- **flags 字符串而非枚举**：对 LLM 更易生成（类似 `grep -i`）
- **显示完整行**：不截断，方便 LLM 判断上下文

---

## list_dir

### 职责

以树状结构显示目录内容，过滤无关系统目录。

### 接口

```python
handler(path: str = ".", depth: int = 2) -> ToolResult
```

### 算法

递归构建树字符串：

```
递归函数 _tree(current_path, current_depth, max_depth, prefix):
    若 current_depth > max_depth: return
    entries = sorted(current_path.iterdir())
    过滤掉 IGNORED_NAMES = {".git", "__pycache__", "node_modules", ".venv", ".superpowers"}
    for entry in entries:
        connector = "├── " 或 "└── "（最后一项用 └）
        若 entry.is_dir():
            输出 "{prefix}{connector}{entry.name}/"
            递归调用（depth+1，prefix 用 "│   " 或 "    "）
        else:
            输出 "{prefix}{connector}{entry.name}"
```

### depth 限制

- 默认 2，最大 5（超出 5 时截断为 5）
- depth=0 只显示顶级

### 设计决策

- **过滤 .superpowers**：避免 LLM 看到内部工作目录
- **排序输出**：目录优先，字母排序，提高可读性
- **depth 限制**：防止超深目录导致输出过长

---

## todo_write

### 职责

管理会话级 Todo 列表，支持 add/complete/remove/list 四种操作。

### 接口

```python
handler(action: str, items: list[str] | None = None) -> ToolResult
```

### 状态存储

Todo 列表存储在 `AgentState.todo_items: list[dict]` 中，每项格式：
```python
{"id": int, "text": str, "done": bool}
```

**为什么在 AgentState 而不在文件？**  
T-08 AC 明确要求"存于 session 状态（非文件）"。AgentState 已是会话状态容器，且在 T-18 会话持久化中会随 Session 一起序列化。

### 状态注入方式（闭包）

工具本身无状态，通过在 `app.py` 的 `_build_registry()` 中创建闭包传入 state：

```python
def make_todo_handler(state: AgentState):
    def handler(action: str, items: list[str] | None = None) -> ToolResult:
        todos = state.todo_items  # 通过闭包访问
        ...
    return handler

registry.register("todo_write", make_todo_handler(state), TODO_SCHEMA)
```

### 操作语义

| action | items | 行为 |
|--------|-------|------|
| `add` | `["任务A", "任务B"]` | 为每个字符串创建新 todo，ID 自增 |
| `complete` | `[1, 2]` | 将指定 ID 的 done 设为 True |
| `remove` | `[1]` | 从列表中删除指定 ID 的项 |
| `list` | 无 | 返回所有 todo 的格式化字符串 |

**ID 自增**：`max((item["id"] for item in todos), default=0) + 1`

### 输出格式（list）

```
[x] 1. 已完成的任务
[ ] 2. 待完成的任务
[ ] 3. 另一个任务
```

---

## 路径安全规范

所有涉及文件路径的工具（edit_file、glob、grep、list_dir）在操作前需检查路径是否在项目目录内：

```python
resolved = Path(path).resolve()
# 注：M1 实现中 read_file/write_file 已包含此检查
# M2 新工具同样需要包含
```

（注：当前实现中路径安全检查由各工具自行处理，M3 阶段可考虑统一提取到 ToolExecutor。）
