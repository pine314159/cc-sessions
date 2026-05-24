# CCR 右侧详情面板实现计划

> **给 agentic worker：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项执行。本计划使用 checkbox（`- [ ]`）跟踪。若用户没有明确要求提交 git commit，跳过所有提交步骤。

**Goal:** 让 `ccr search` 在选择结果时，右侧稳定显示当前高亮项的结构化详情，同时保留 raw transcript 切换能力。

**Architecture:** 保留现有 `fzf --preview` 主链路，只调整 preview 数据契约、详情文本渲染和 preview window 参数。所有改动集中在 `src/ccr/search.py`、`src/ccr/cli.py`、`src/ccr/ui.py` 及对应测试，避免影响搜索、恢复、复制、打开等现有行为。

**Tech Stack:** Python 3.11、SQLite、fzf、pytest

---

## 文件结构与职责

### 需要修改的文件

- `src/ccr/models.py:42-50`
  - 扩展 `SearchHit`，让 preview 能拿到真实的 `first_user_prompt`
- `src/ccr/search.py:71-86, 89-191, 194-247`
  - 查询 `first_user_prompt`
  - 组装更完整的 `SearchHit`
  - 将 `build_preview_text()` 改成结构化详情渲染器
- `src/ccr/cli.py:104-120`
  - `_preview` 子命令向 `build_preview_text()` 传完整字段
- `src/ccr/ui.py:26-47`
  - 显式设置 `--preview-window=right:50%:wrap`
- `tests/test_search.py:121-255`
  - 扩展 preview 命中项与详情文本测试
- `tests/test_actions_ui.py:98-106, 273-300`
  - 增加 preview window 和 `_preview` 传参断言

### 本次不改的文件

- `src/ccr/indexer.py`
  - `first_user_prompt` 已写入 SQLite，无需改 schema
- `src/ccr/actions.py`
  - resume / copy / open 路径不受影响

## 架构图

```mermaid
flowchart LR
    A[fzf 当前高亮项] --> B[ccr.cli _preview session_id]
    B --> C[get_hit_by_session_id]
    C --> D[SearchHit 含 first_user_prompt]
    D --> E[build_preview_text 结构化详情]
    E --> F[右侧 preview 面板]

    A --> G[Enter / ctrl-y / ctrl-o]
    G --> H[现有动作逻辑不变]
```

## 模块关系图

```mermaid
classDiagram
    class SearchHit {
        +session_id: str
        +title: str
        +project_slug: str
        +git_branch: str | None
        +last_active_at: str
        +why_matched: str
        +snippet: str
        +source_file: str
        +first_user_prompt: str | None
    }

    class Search {
        +search_sessions(...)
        +get_hit_by_session_id(...)
        +build_preview_text(...)
    }

    class CLI {
        +main(argv)
    }

    class UI {
        +build_fzf_command(query)
    }

    CLI --> Search : 请求 preview 文本
    Search --> SearchHit : 读取命中项字段
    UI --> CLI : 通过 _preview 调用详情渲染
```

## 目录树

```text
src/
  ccr/
    cli.py
    models.py
    search.py
    ui.py

tests/
  test_actions_ui.py
  test_search.py
```

## 实施顺序图

```mermaid
flowchart TD
    T1[Task 1 扩展 SearchHit 数据契约] --> T2[Task 2 渲染结构化详情并接入 CLI]
    T2 --> T3[Task 3 固定右侧 preview window]
    T3 --> T4[Task 4 回归验证]
```

### Task 1: 扩展 preview 数据契约

**Files:**
- Modify: `tests/test_search.py:121-132`
- Modify: `tests/test_actions_ui.py:12-23`
- Modify: `src/ccr/models.py:42-50`
- Modify: `src/ccr/search.py:71-86, 126-143, 199-216`
- Test: `tests/test_search.py`

- [ ] **Step 1: 先写失败测试，要求 `get_hit_by_session_id()` 返回真实 `first_user_prompt`**

```python
def test_get_hit_by_session_id_returns_preview_friendly_hit(tmp_path) -> None:
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    hit = get_hit_by_session_id(paths, "sess-1")

    assert hit.session_id == "sess-1"
    assert hit.title == "redis timeout in prod"
    assert hit.first_user_prompt == "redis timeout in prod"
    assert hit.why_matched == "selected session_id=sess-1"
    assert "redis timeout in prod" in hit.snippet
    assert hit.source_file.endswith("session-1.jsonl")
```

- [ ] **Step 2: 跑单测，确认它先失败**

Run: `pytest tests/test_search.py::test_get_hit_by_session_id_returns_preview_friendly_hit -v`

Expected: FAIL，报 `SearchHit` 没有 `first_user_prompt` 或查询结果未提供该字段。

- [ ] **Step 3: 最小实现，扩展 `SearchHit` 与查询字段**

`src/ccr/models.py`

```python
@dataclass(frozen=True)
class SearchHit:
    session_id: str
    title: str
    project_slug: str
    git_branch: str | None
    last_active_at: str
    why_matched: str
    snippet: str
    source_file: str
    first_user_prompt: str | None
```

`src/ccr/search.py`

```python
def _row_to_hit(
    row: tuple[str, str | None, str, str | None, str | None, str | None, str, str | None],
    *,
    why_matched: str,
) -> SearchHit:
    session_id, title, project_slug, git_branch, last_active_at, snippet, source_file, first_user_prompt = row
    return SearchHit(
        session_id=session_id,
        title=title or "(untitled)",
        project_slug=project_slug,
        git_branch=git_branch,
        last_active_at=last_active_at or "",
        why_matched=why_matched,
        snippet=_clean_snippet(snippet),
        source_file=source_file,
        first_user_prompt=first_user_prompt,
    )
```

把两个 SQL 查询都补上 `s.first_user_prompt`：

```sql
SELECT
    s.session_id,
    s.title,
    s.project_slug,
    s.git_branch,
    s.last_active_at,
    COALESCE(ranked.snippet, s.summary, s.first_user_prompt, ''),
    s.source_file,
    s.first_user_prompt
```

以及：

```sql
SELECT
    s.session_id,
    s.title,
    s.project_slug,
    s.git_branch,
    s.last_active_at,
    COALESCE(s.summary, s.first_user_prompt, ''),
    s.source_file,
    s.first_user_prompt
```

同步更新 `tests/test_actions_ui.py` 里的 helper，避免 dataclass 构造报错：

```python
def _make_hit(*, session_id: str = SESSION_ID, source_file: str = "/tmp/demo/session.jsonl") -> SearchHit:
    return SearchHit(
        session_id=session_id,
        title="redis timeout in prod",
        project_slug="demo",
        git_branch="master",
        last_active_at="2026-05-10T10:10:05Z",
        why_matched='matched query "redis timeout"',
        snippet="redis timeout in prod",
        source_file=source_file,
        first_user_prompt="想找 redis timeout 那次",
    )
```

- [ ] **Step 4: 再跑单测，确认数据契约已通**

Run: `pytest tests/test_search.py::test_get_hit_by_session_id_returns_preview_friendly_hit -v`

Expected: PASS

- [ ] **Step 5: 提交（仅当用户明确要求提交）**

```bash
git add tests/test_search.py src/ccr/models.py src/ccr/search.py
git commit -m "feat: enrich ccr preview hit payload"
```

### Task 2: 渲染结构化详情并接入 CLI `_preview`

**Files:**
- Modify: `tests/test_search.py:139-255`
- Modify: `tests/test_actions_ui.py:273-300`
- Modify: `src/ccr/search.py:219-247`
- Modify: `src/ccr/cli.py:104-120`
- Test: `tests/test_search.py`, `tests/test_actions_ui.py`

- [ ] **Step 1: 先写失败测试，定义结构化详情文本格式**

把 `tests/test_search.py` 中 `test_build_preview_text_no_raw_omits_raw_section()` 改成：

```python
def test_build_preview_text_no_raw_omits_raw_section(tmp_path) -> None:
    source_root = tmp_path / "projects"
    source_root.mkdir()
    preview = build_preview_text(
        title="redis timeout in prod",
        why_matched='matched query "redis timeout"; project_slug=demo',
        first_user_prompt="想找 redis timeout 那次",
        snippet="redis timeout in prod",
        project_slug="demo",
        git_branch="master",
        last_active_at="2026-05-10T10:10:05Z",
        source_file=str(source_root / "session.jsonl"),
        session_id="sess-1",
        source_root=source_root,
        raw=False,
    )

    assert "Title" in preview
    assert "redis timeout in prod" in preview
    assert "Why matched" in preview
    assert "First user prompt" in preview
    assert "Meta" in preview
    assert "project: demo" in preview
    assert "branch: master" in preview
    assert "last_active_at: 2026-05-10T10:10:05Z" in preview
    assert "Raw transcript" not in preview
```

把 `tests/test_actions_ui.py` 中 `test_cli_preview_uses_session_lookup_and_build_preview_text()` 的断言改成：

```python
assert calls == [
    {
        "title": hit.title,
        "why_matched": hit.why_matched,
        "first_user_prompt": hit.first_user_prompt,
        "snippet": hit.snippet,
        "project_slug": hit.project_slug,
        "git_branch": hit.git_branch,
        "last_active_at": hit.last_active_at,
        "source_file": hit.source_file,
        "session_id": hit.session_id,
        "source_root": paths.source_root,
        "raw": True,
    }
]
```

- [ ] **Step 2: 跑这两个测试，确认它们先失败**

Run: `pytest tests/test_search.py::test_build_preview_text_no_raw_omits_raw_section tests/test_actions_ui.py::test_cli_preview_uses_session_lookup_and_build_preview_text -v`

Expected: FAIL，原因是 `build_preview_text()` 签名和 `_preview` 传参还没更新。

- [ ] **Step 3: 最小实现，改 `build_preview_text()` 签名和结构化输出**

`src/ccr/search.py`

```python
def _preview_value(value: str | None) -> str:
    return value or "-"


def build_preview_text(
    *,
    title: str,
    why_matched: str,
    first_user_prompt: str | None,
    snippet: str,
    project_slug: str,
    git_branch: str | None,
    last_active_at: str,
    source_file: str,
    session_id: str,
    source_root: "str | Path",
    raw: bool,
) -> str:
    lines = [
        "Title",
        _preview_value(title),
        "",
        "Why matched",
        _preview_value(why_matched),
        "",
        "First user prompt",
        _preview_value(first_user_prompt),
        "",
        "Snippet",
        _preview_value(snippet),
        "",
        "Meta",
        f"project: {_preview_value(project_slug)}",
        f"branch: {_preview_value(git_branch)}",
        f"last_active_at: {_preview_value(last_active_at)}",
        "",
        "Source",
        _preview_value(source_file),
        "",
        "Session",
        _preview_value(session_id),
    ]
    if raw:
        lines.extend(["", "Raw transcript", _read_raw_transcript(source_file, source_root=source_root)])
    return "\n".join(lines)
```

`src/ccr/cli.py`

```python
print(
    build_preview_text(
        title=hit.title,
        why_matched=hit.why_matched,
        first_user_prompt=hit.first_user_prompt,
        snippet=hit.snippet,
        project_slug=hit.project_slug,
        git_branch=hit.git_branch,
        last_active_at=hit.last_active_at,
        source_file=hit.source_file,
        session_id=hit.session_id,
        source_root=paths.source_root,
        raw=args.raw,
    )
)
```

- [ ] **Step 4: 跑 focused tests，确认结构化详情与 CLI 接线通过**

Run: `pytest tests/test_search.py::test_build_preview_text_no_raw_omits_raw_section tests/test_search.py::test_build_preview_text_raw_shows_real_file_content tests/test_search.py::test_build_preview_text_raw_shows_fallback_when_source_missing tests/test_search.py::test_build_preview_text_raw_rejects_escape_path tests/test_actions_ui.py::test_cli_preview_uses_session_lookup_and_build_preview_text -v`

Expected: PASS

- [ ] **Step 5: 提交（仅当用户明确要求提交）**

```bash
git add tests/test_search.py tests/test_actions_ui.py src/ccr/search.py src/ccr/cli.py
git commit -m "feat: render structured ccr preview details"
```

### Task 3: 固定右侧 preview window 行为

**Files:**
- Modify: `tests/test_actions_ui.py:98-106`
- Modify: `src/ccr/ui.py:26-47`
- Test: `tests/test_actions_ui.py`

- [ ] **Step 1: 先写失败测试，锁定 preview window 参数**

把 `tests/test_actions_ui.py` 中 `test_build_fzf_command_contains_preview_bindings_and_query()` 末尾补上：

```python
assert "--preview-window=right:50%:wrap" in command
```

- [ ] **Step 2: 跑单测，确认它先失败**

Run: `pytest tests/test_actions_ui.py::test_build_fzf_command_contains_preview_bindings_and_query -v`

Expected: FAIL，因为 `build_fzf_command()` 还没加 `--preview-window`。

- [ ] **Step 3: 最小实现，在 `ui.py` 固定右侧 preview window**

`src/ccr/ui.py`

```python
command = [
    "fzf",
    "--ansi",
    "--delimiter=\t",
    "--with-nth=1,2,3,4",
    "--preview-window=right:50%:wrap",
    f"--preview={preview}",
    "--expect=enter,ctrl-y,ctrl-o",
    (
        "--bind=ctrl-t:execute-silent("
        f"if test -f {state_file}; then rm -f {state_file}; "
        f"else printf -- '--raw' > {state_file}; fi"
        ")+refresh-preview"
    ),
    "--bind=ctrl-r:refresh-preview",
]
```

- [ ] **Step 4: 再跑单测，确认参数已锁定**

Run: `pytest tests/test_actions_ui.py::test_build_fzf_command_contains_preview_bindings_and_query -v`

Expected: PASS

- [ ] **Step 5: 提交（仅当用户明确要求提交）**

```bash
git add tests/test_actions_ui.py src/ccr/ui.py
git commit -m "feat: pin ccr preview window layout"
```

### Task 4: 回归验证

**Files:**
- Test: `tests/test_search.py`
- Test: `tests/test_actions_ui.py`
- Verify: 真实运行 `ccr search`

- [ ] **Step 1: 跑 preview 相关 focused tests**

Run: `pytest tests/test_search.py tests/test_actions_ui.py -v`

Expected: PASS

- [ ] **Step 2: 跑全量测试，确认无回归**

Run: `pytest -v`

Expected: PASS

- [ ] **Step 3: 真实运行一次搜索界面，确认右侧随选择刷新**

Run: `python -m ccr.cli search "redis timeout"`

Expected:
- 左侧仍可上下选择
- 右侧显示结构化详情
- `ctrl-t` 能切 raw transcript
- `ctrl-r` 能刷新
- `Enter` / `ctrl-y` / `ctrl-o` 行为不变

- [ ] **Step 4: 记录验证结果，不通过就回到对应任务修正**

```text
如果 focused tests 失败，回 Task 1-3 对应步骤修。
如果真实运行异常，优先检查 _preview 传参与 build_preview_text 输出。
```

- [ ] **Step 5: 提交（仅当用户明确要求提交）**

```bash
git add src/ccr/models.py src/ccr/search.py src/ccr/cli.py src/ccr/ui.py tests/test_search.py tests/test_actions_ui.py
git commit -m "feat: show selected session details in ccr preview"
```

## 自检

### Spec 覆盖检查

- 右侧显示当前高亮项详情：Task 2 + Task 3 覆盖
- 保留现有双栏主链路：Task 2 只改 `_preview` 和渲染，不改动作逻辑
- 保留 raw transcript 切换：Task 2 focused tests 覆盖
- 固定右侧分屏行为：Task 3 覆盖
- 回归验证：Task 4 覆盖

### Placeholder 扫描

- 无 `TODO` / `TBD`
- 所有代码步骤都给了具体代码
- 所有测试步骤都给了具体命令和预期结果

### 类型一致性检查

- `SearchHit.first_user_prompt` 在 Task 1 定义
- `build_preview_text()` 在 Task 2 使用同名字段
- `_preview` 调用参数与 `build_preview_text()` 签名一致

## 完成定义

以下条件都满足，才能说这一版完成：

1. `SearchHit` 能提供真实 `first_user_prompt`
2. `_preview` 右侧默认显示结构化详情
3. `ctrl-t` 仍能切 raw transcript
4. `--preview-window=right:50%:wrap` 已固定
5. `pytest -v` 通过
6. 手动运行 `ccr search` 时，右侧会随当前选择实时刷新详情
