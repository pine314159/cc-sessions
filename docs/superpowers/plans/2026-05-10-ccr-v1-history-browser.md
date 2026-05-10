# CCR V1 历史对话浏览器 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建一个 macOS 本地 CLI，让用户无需记住 `session_id`，也能从 `~/.claude/projects/**/*.jsonl` 中快速找回、识别并继续历史 Claude Code 会话。

**Architecture:** 方案采用 Python 3.11 + SQLite FTS5 + `fzf`。`Transcript Adapter` 先把真实 JSONL transcript 归一化成可见消息，再由 `Indexer` 原子构建索引库，`Search`/`Preview` 负责召回和判别，`Doctor`/`Actions` 负责健康诊断和安全动作。

**Tech Stack:** Python 3.11、标准库 `argparse`/`json`/`sqlite3`/`subprocess`/`pathlib`/`dataclasses`、pytest、macOS `open`/`pbcopy`、外部依赖 `fzf`、Claude CLI。

---

## 文件结构

### 目标目录树

```text
.
├── pyproject.toml
├── src/ccr/
│   ├── __init__.py
│   ├── cli.py
│   ├── config.py
│   ├── models.py
│   ├── adapter.py
│   ├── indexer.py
│   ├── doctor.py
│   ├── search.py
│   ├── actions.py
│   └── ui.py
└── tests/
    ├── helpers.py
    ├── test_cli.py
    ├── test_adapter.py
    ├── test_indexer.py
    ├── test_doctor.py
    ├── test_search.py
    ├── test_actions_ui.py
    └── test_real_data_smoke.py
```

### 模块关系图

```mermaid
flowchart LR
    A[~/.claude/projects/**/*.jsonl] --> B[adapter.py]
    B --> C[indexer.py]
    C --> D[(index.db / FTS5)]
    C --> E[index.meta.json]
    D --> F[search.py]
    F --> G[ui.py]
    F --> H[actions.py]
    E --> I[doctor.py]
    D --> I
```

```mermaid
classDiagram
    class ParsedSession {
      session_id
      cwd
      git_branch
      project_slug
      source_file
      title
      summary
      first_user_prompt
      messages
      warnings
      incompatible_reason
    }

    class BuildReport {
      indexed_sessions
      indexed_messages
      warning_count
      incompatible_files
    }

    class SearchHit {
      session_id
      title
      project_slug
      git_branch
      last_active_at
      why_matched
      snippet
      source_file
    }

    class HealthReport {
      status
      issues
      warnings
      dependencies
      meta
    }

    ParsedSession --> BuildReport
    BuildReport --> HealthReport
    SearchHit --> HealthReport
```

### 关键职责

- `config.py`：统一 `~/.claude/projects`、`~/.cache/ccr` 等路径。
- `models.py`：定义 `ParsedSession`、`BuildReport`、`SearchHit`、`HealthReport` 等共享类型。
- `adapter.py`：按真实 transcript schema 提取可见消息，过滤 `last-prompt`、`permission-mode`、`attachment`、空文本和工具噪音。
- `indexer.py`：创建 schema、写 `index.db.tmp`、生成 `index.meta.json`、原子替换正式库。
- `doctor.py`：判断 `missing/building/stale/partial/incompatible/corrupt/ready`。
- `search.py`：实现 filter、FTS5 查询、排序、`why_matched`、preview payload。
- `actions.py`：安全执行 `claude -r`、`open`、`pbcopy`。
- `ui.py`：拼装 `fzf` 命令与 preview 子命令。
- `cli.py`：暴露 `ccr doctor/index/search/open` 和私有 `_preview`。

## 实现顺序

```mermaid
flowchart TD
    A[Task 1: 脚手架] --> B[Task 2: Adapter + Models]
    B --> C[Task 3: Indexer + Atomic Swap]
    C --> D[Task 4: Doctor]
    D --> E[Task 5: Search + Preview]
    E --> F[Task 6: Actions + UI + Real-data 验收]
```

### Task 1: 搭项目脚手架

**Files:**
- Create: `pyproject.toml`
- Create: `src/ccr/__init__.py`
- Create: `src/ccr/config.py`
- Create: `src/ccr/cli.py`
- Create: `tests/helpers.py`
- Create: `tests/test_cli.py`

- [ ] **Step 1: 写失败测试，锁 CLI 子命令和空参行为**

```python
# tests/test_cli.py
from ccr.cli import build_parser, main


def test_build_parser_has_expected_commands() -> None:
    parser = build_parser()
    subparsers = next(action for action in parser._actions if action.dest == "command")
    assert set(subparsers.choices) == {"doctor", "index", "search", "open", "_preview"}


def test_main_without_args_returns_zero_and_prints_help(capsys) -> None:
    assert main([]) == 0
    assert "usage: ccr" in capsys.readouterr().out
```

- [ ] **Step 2: 运行测试，确认脚手架尚不存在**

Run: `pytest tests/test_cli.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'ccr'`

- [ ] **Step 3: 写最小实现，先把包、路径和 CLI 立起来**

```python
# pyproject.toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "ccr"
version = "0.1.0"
description = "Claude Code terminal history browser"
requires-python = ">=3.11"
dependencies = []

[project.scripts]
ccr = "ccr.cli:entrypoint"

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]

# src/ccr/__init__.py
__all__ = ["__version__"]
__version__ = "0.1.0"

# src/ccr/config.py
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    source_root: Path
    cache_dir: Path
    index_db: Path
    temp_db: Path
    lock_file: Path
    meta_file: Path

    @classmethod
    def from_home(cls, home: Path | None = None) -> "Paths":
        home = home or Path.home()
        cache_dir = home / ".cache" / "ccr"
        return cls(
            source_root=home / ".claude" / "projects",
            cache_dir=cache_dir,
            index_db=cache_dir / "index.db",
            temp_db=cache_dir / "index.db.tmp",
            lock_file=cache_dir / "index.lock",
            meta_file=cache_dir / "index.meta.json",
        )

# src/ccr/cli.py
import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ccr")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("doctor")
    index_parser = subparsers.add_parser("index")
    index_parser.add_argument("--rebuild", action="store_true")
    search_parser = subparsers.add_parser("search")
    search_parser.add_argument("query", nargs="?")
    open_parser = subparsers.add_parser("open")
    open_parser.add_argument("session_id")
    preview_parser = subparsers.add_parser("_preview")
    preview_parser.add_argument("session_id")
    preview_parser.add_argument("--raw", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    return 0


def entrypoint() -> None:
    raise SystemExit(main())

# tests/helpers.py
import json
from pathlib import Path

from ccr.config import Paths


def write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n"
    path.write_text(payload, encoding="utf-8")
    return path


def make_paths(tmp_path: Path) -> Paths:
    home = tmp_path / "home"
    home.mkdir()
    return Paths.from_home(home)
```

- [ ] **Step 4: 运行测试，确认脚手架通过**

Run: `pytest tests/test_cli.py -q`
Expected: PASS with `2 passed`

- [ ] **Step 5: 提交脚手架**

```bash
git add pyproject.toml src/ccr/__init__.py src/ccr/config.py src/ccr/cli.py tests/helpers.py tests/test_cli.py
git commit -m "chore: bootstrap ccr cli"
```

### Task 2: 解析真实 transcript，建立共享类型

**Files:**
- Create: `src/ccr/models.py`
- Create: `src/ccr/adapter.py`
- Create: `tests/test_adapter.py`

- [ ] **Step 1: 写失败测试，锁真实 schema、可见文本提取、incompatible 行为**

```python
# tests/test_adapter.py
from ccr.adapter import parse_transcript
from tests.helpers import write_jsonl


def test_parse_transcript_extracts_visible_messages(tmp_path) -> None:
    source = write_jsonl(
        tmp_path / "session.jsonl",
        [
            {"type": "last-prompt", "sessionId": "sess-1"},
            {
                "type": "user",
                "sessionId": "sess-1",
                "cwd": "/tmp/cc-sessions",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "想找 redis timeout 那次"},
            },
            {
                "type": "assistant",
                "sessionId": "sess-1",
                "cwd": "/tmp/cc-sessions",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:00:02Z",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "thinking", "thinking": "hidden"},
                        {"type": "text", "text": "先全量建索引，再走 FTS5。"},
                    ],
                },
            },
        ],
    )

    parsed = parse_transcript(source)

    assert parsed.session_id == "sess-1"
    assert parsed.project_slug == "cc-sessions"
    assert parsed.first_user_prompt == "想找 redis timeout 那次"
    assert [message.content for message in parsed.messages] == [
        "想找 redis timeout 那次",
        "先全量建索引，再走 FTS5。",
    ]


def test_parse_transcript_marks_missing_session_id_incompatible(tmp_path) -> None:
    source = write_jsonl(
        tmp_path / "broken.jsonl",
        [{"type": "user", "message": {"role": "user", "content": "hello"}}],
    )

    parsed = parse_transcript(source)

    assert parsed.is_incompatible is True
    assert parsed.incompatible_reason == "missing sessionId"
```

- [ ] **Step 2: 运行测试，确认 adapter 还不存在**

Run: `pytest tests/test_adapter.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'ccr.adapter'`

- [ ] **Step 3: 写最小实现，把真实 JSONL 变成统一会话模型**

```python
# src/ccr/models.py
from dataclasses import dataclass, field


@dataclass(frozen=True)
class VisibleMessage:
    role: str
    content: str
    timestamp: str
    ordinal: int


@dataclass(frozen=True)
class ParsedSession:
    session_id: str | None
    cwd: str | None
    git_branch: str | None
    project_slug: str
    source_file: str
    started_at: str | None
    last_active_at: str | None
    title: str
    summary: str
    first_user_prompt: str
    messages: list[VisibleMessage]
    warnings: list[str] = field(default_factory=list)
    incompatible_reason: str | None = None

    @property
    def is_incompatible(self) -> bool:
        return self.incompatible_reason is not None


@dataclass(frozen=True)
class BuildReport:
    indexed_sessions: int
    indexed_messages: int
    warning_count: int
    incompatible_files: list[str]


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


@dataclass(frozen=True)
class HealthReport:
    status: str
    issues: list[str]
    warnings: list[str]
    dependencies: dict[str, bool]
    meta: dict[str, str]

# src/ccr/adapter.py
import json
from pathlib import Path

from ccr.models import ParsedSession, VisibleMessage


def _extract_visible_text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = str(block.get("text", "")).strip()
                if text:
                    parts.append(text)
        return "\n".join(parts).strip()
    return ""


def _is_noise(record_type: str, text: str) -> bool:
    if record_type not in {"user", "assistant"}:
        return True
    if not text:
        return True
    if text in {"<bash-stdout>", "<bash-stderr>"}:
        return True
    return False


def parse_transcript(source_file: Path) -> ParsedSession:
    session_id: str | None = None
    cwd: str | None = None
    git_branch: str | None = None
    messages: list[VisibleMessage] = []
    warnings: list[str] = []

    for ordinal, raw_line in enumerate(source_file.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            record = json.loads(raw_line)
        except json.JSONDecodeError:
            warnings.append(f"bad json line {ordinal}")
            continue

        session_id = session_id or record.get("sessionId")
        cwd = cwd or record.get("cwd")
        git_branch = git_branch or record.get("gitBranch")
        record_type = str(record.get("type", ""))
        message = record.get("message", {})
        text = _extract_visible_text(message.get("content") if isinstance(message, dict) else "")
        if _is_noise(record_type, text):
            continue
        messages.append(
            VisibleMessage(
                role=record_type,
                content=text,
                timestamp=str(record.get("timestamp", "")),
                ordinal=len(messages) + 1,
            )
        )

    project_slug = Path(cwd).name if cwd else source_file.parent.name
    user_messages = [message.content for message in messages if message.role == "user"]
    assistant_messages = [message.content for message in messages if message.role == "assistant"]
    first_user_prompt = user_messages[0] if user_messages else ""
    summary_parts = user_messages[:3] + assistant_messages[:2]
    summary = " | ".join(summary_parts)[:200]
    incompatible_reason = None if session_id else "missing sessionId"

    return ParsedSession(
        session_id=session_id,
        cwd=cwd,
        git_branch=git_branch,
        project_slug=project_slug,
        source_file=str(source_file),
        started_at=messages[0].timestamp if messages else None,
        last_active_at=messages[-1].timestamp if messages else None,
        title=first_user_prompt,
        summary=summary,
        first_user_prompt=first_user_prompt,
        messages=messages,
        warnings=warnings,
        incompatible_reason=incompatible_reason,
    )
```

- [ ] **Step 4: 运行测试，确认 adapter 合约通过**

Run: `pytest tests/test_adapter.py -q`
Expected: PASS with `2 passed`

- [ ] **Step 5: 提交 adapter 和共享类型**

```bash
git add src/ccr/models.py src/ccr/adapter.py tests/test_adapter.py
git commit -m "feat: add transcript adapter"
```

### Task 3: 建 SQLite FTS5 索引，保证原子换库

**Files:**
- Create: `src/ccr/indexer.py`
- Create: `tests/test_indexer.py`
- Modify: `src/ccr/cli.py`

- [ ] **Step 1: 写失败测试，锁 schema、meta、atomic swap**

```python
# tests/test_indexer.py
import json
import sqlite3

from ccr.indexer import build_index
from tests.helpers import make_paths, write_jsonl


def test_build_index_creates_db_and_meta(tmp_path) -> None:
    paths = make_paths(tmp_path)
    write_jsonl(
        paths.source_root / "demo" / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-1",
                "cwd": "/tmp/demo",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "redis timeout"},
            }
        ],
    )

    report = build_index(paths)

    assert report.indexed_sessions == 1
    assert paths.index_db.exists()
    assert json.loads(paths.meta_file.read_text())["schema_version"] == 1
    with sqlite3.connect(paths.index_db) as conn:
        count = conn.execute("select count(*) from sessions").fetchone()[0]
    assert count == 1


def test_build_index_keeps_old_snapshot_on_failure(tmp_path, monkeypatch) -> None:
    paths = make_paths(tmp_path)
    write_jsonl(
        paths.source_root / "demo" / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-1",
                "cwd": "/tmp/demo",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "hello"},
            }
        ],
    )
    build_index(paths)
    before = paths.index_db.read_bytes()

    monkeypatch.setattr("ccr.indexer.parse_transcript", lambda *_: (_ for _ in ()).throw(RuntimeError("boom")))

    try:
        build_index(paths)
    except RuntimeError:
        pass

    assert paths.index_db.read_bytes() == before
```

- [ ] **Step 2: 运行测试，确认 indexer 尚不存在**

Run: `pytest tests/test_indexer.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'ccr.indexer'`

- [ ] **Step 3: 写最小实现，先保证 ready index 永远比 building index 更可信**

```python
# src/ccr/indexer.py
import json
import os
import sqlite3
from datetime import datetime, UTC

from ccr.adapter import parse_transcript
from ccr.config import Paths
from ccr.models import BuildReport, ParsedSession

SCHEMA_VERSION = 1
SCHEMA_SQL = """
create table sessions (
    session_id text primary key,
    project_slug text not null,
    cwd text,
    git_branch text,
    started_at text,
    last_active_at text,
    title text,
    summary text,
    first_user_prompt text,
    message_count integer not null,
    source_file text not null,
    file_mtime integer not null
);
create table messages (
    id integer primary key autoincrement,
    session_id text not null,
    ts text,
    role text not null,
    content text not null,
    ordinal integer not null
);
create virtual table fts_messages using fts5(session_id, content);
"""


def _write_lock(paths: Paths) -> None:
    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    payload = {"pid": os.getpid(), "started_at": datetime.now(UTC).isoformat()}
    paths.lock_file.write_text(json.dumps(payload), encoding="utf-8")


def _remove_lock(paths: Paths) -> None:
    if paths.lock_file.exists():
        paths.lock_file.unlink()


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)


def _insert_session(conn: sqlite3.Connection, parsed: ParsedSession, file_mtime: int) -> None:
    conn.execute(
        """
        insert into sessions (
            session_id, project_slug, cwd, git_branch, started_at, last_active_at,
            title, summary, first_user_prompt, message_count, source_file, file_mtime
        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            parsed.session_id,
            parsed.project_slug,
            parsed.cwd,
            parsed.git_branch,
            parsed.started_at,
            parsed.last_active_at,
            parsed.title,
            parsed.summary,
            parsed.first_user_prompt,
            len(parsed.messages),
            parsed.source_file,
            file_mtime,
        ),
    )
    for message in parsed.messages:
        conn.execute(
            "insert into messages (session_id, ts, role, content, ordinal) values (?, ?, ?, ?, ?)",
            (parsed.session_id, message.timestamp, message.role, message.content, message.ordinal),
        )
        conn.execute(
            "insert into fts_messages (session_id, content) values (?, ?)",
            (parsed.session_id, message.content),
        )


def build_index(paths: Paths) -> BuildReport:
    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    _write_lock(paths)
    indexed_sessions = 0
    indexed_messages = 0
    warning_count = 0
    incompatible_files: list[str] = []
    try:
        if paths.temp_db.exists():
            paths.temp_db.unlink()
        with sqlite3.connect(paths.temp_db) as conn:
            _create_schema(conn)
            for source_file in sorted(paths.source_root.rglob("*.jsonl")):
                parsed = parse_transcript(source_file)
                warning_count += len(parsed.warnings)
                if parsed.is_incompatible:
                    incompatible_files.append(str(source_file))
                    continue
                _insert_session(conn, parsed, int(source_file.stat().st_mtime))
                indexed_sessions += 1
                indexed_messages += len(parsed.messages)
            conn.commit()
        meta = {
            "schema_version": SCHEMA_VERSION,
            "built_at": datetime.now(UTC).isoformat(),
            "source_root": str(paths.source_root),
            "warning_count": warning_count,
            "incompatible_files": incompatible_files,
        }
        paths.temp_db.replace(paths.index_db)
        paths.meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return BuildReport(indexed_sessions, indexed_messages, warning_count, incompatible_files)
    finally:
        if paths.temp_db.exists() and not paths.index_db.exists():
            paths.temp_db.unlink()
        _remove_lock(paths)

# src/ccr/cli.py
from ccr.config import Paths
from ccr.indexer import build_index


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    paths = Paths.from_home()
    if args.command == "index":
        report = build_index(paths)
        print(f"indexed {report.indexed_sessions} sessions / {report.indexed_messages} messages")
        return 0
    return 0
```

- [ ] **Step 4: 运行测试，确认索引生命周期通过**

Run: `pytest tests/test_indexer.py -q`
Expected: PASS with `2 passed`

- [ ] **Step 5: 提交索引器**

```bash
git add src/ccr/indexer.py src/ccr/cli.py tests/test_indexer.py
git commit -m "feat: build sqlite indexer"
```

### Task 4: 增加 doctor，暴露状态模型和依赖诊断

**Files:**
- Create: `src/ccr/doctor.py`
- Create: `tests/test_doctor.py`
- Modify: `src/ccr/cli.py`

- [ ] **Step 1: 写失败测试，锁 `missing`、`ready`、依赖缺失三类状态**

```python
# tests/test_doctor.py
import json

from ccr.doctor import inspect_index
from ccr.indexer import build_index
from tests.helpers import make_paths, write_jsonl


def test_doctor_reports_missing_when_index_absent(tmp_path) -> None:
    paths = make_paths(tmp_path)
    report = inspect_index(paths)
    assert report.status == "missing"
    assert "run ccr index first" in report.issues


def test_doctor_reports_ready_after_successful_build(tmp_path) -> None:
    paths = make_paths(tmp_path)
    write_jsonl(
        paths.source_root / "demo" / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-1",
                "cwd": "/tmp/demo",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "hello"},
            }
        ],
    )
    build_index(paths)

    report = inspect_index(paths)

    assert report.status == "ready"
    assert report.meta["schema_version"] == "1"


def test_doctor_reports_missing_dependencies(tmp_path, monkeypatch) -> None:
    paths = make_paths(tmp_path)
    monkeypatch.setattr("shutil.which", lambda name: None if name == "fzf" else "/usr/bin/true")
    report = inspect_index(paths)
    assert report.dependencies["fzf"] is False
```

- [ ] **Step 2: 运行测试，确认 doctor 还不存在**

Run: `pytest tests/test_doctor.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'ccr.doctor'`

- [ ] **Step 3: 写最小实现，让状态和下一步都可解释**

```python
# src/ccr/doctor.py
import json
import shutil
import sqlite3

from ccr.config import Paths
from ccr.models import HealthReport


def inspect_index(paths: Paths) -> HealthReport:
    dependencies = {
        "fzf": shutil.which("fzf") is not None,
        "claude": shutil.which("claude") is not None,
        "open": shutil.which("open") is not None,
        "pbcopy": shutil.which("pbcopy") is not None,
    }
    if not paths.index_db.exists():
        return HealthReport(
            status="missing",
            issues=["run ccr index first"],
            warnings=[],
            dependencies=dependencies,
            meta={},
        )
    try:
        with sqlite3.connect(paths.index_db) as conn:
            conn.execute("pragma integrity_check").fetchone()
    except sqlite3.DatabaseError:
        return HealthReport(
            status="corrupt",
            issues=["delete cache and rebuild index"],
            warnings=[],
            dependencies=dependencies,
            meta={},
        )
    meta = json.loads(paths.meta_file.read_text(encoding="utf-8")) if paths.meta_file.exists() else {}
    warnings: list[str] = []
    if paths.lock_file.exists():
        warnings.append("index build lock exists")
    if meta.get("warning_count", 0):
        warnings.append(f"warning_count={meta['warning_count']}")
    if meta.get("incompatible_files"):
        warnings.append(f"incompatible_files={len(meta['incompatible_files'])}")
    return HealthReport(
        status="ready",
        issues=[],
        warnings=warnings,
        dependencies=dependencies,
        meta={key: str(value) for key, value in meta.items() if key != "incompatible_files"},
    )

# src/ccr/cli.py
from ccr.doctor import inspect_index


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    paths = Paths.from_home()
    if args.command == "doctor":
        report = inspect_index(paths)
        print(report.status)
        for issue in report.issues:
            print(f"issue: {issue}")
        for warning in report.warnings:
            print(f"warning: {warning}")
        return 0
    if args.command == "index":
        report = build_index(paths)
        print(f"indexed {report.indexed_sessions} sessions / {report.indexed_messages} messages")
        return 0
    return 0
```

- [ ] **Step 4: 运行测试，确认 doctor 可用**

Run: `pytest tests/test_doctor.py -q`
Expected: PASS with `3 passed`

- [ ] **Step 5: 提交 doctor**

```bash
git add src/ccr/doctor.py src/ccr/cli.py tests/test_doctor.py
git commit -m "feat: add doctor health checks"
```

### Task 5: 做搜索、过滤、排序和 preview payload

**Files:**
- Create: `src/ccr/search.py`
- Create: `tests/test_search.py`
- Modify: `src/ccr/cli.py`

- [ ] **Step 1: 写失败测试，锁 query escaping、过滤、preview 顺序**

```python
# tests/test_search.py
from ccr.indexer import build_index
from ccr.search import build_preview_text, search_sessions
from tests.helpers import make_paths, write_jsonl


def test_search_sessions_returns_ranked_hits(tmp_path) -> None:
    paths = make_paths(tmp_path)
    write_jsonl(
        paths.source_root / "demo" / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-1",
                "cwd": "/tmp/demo",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "redis timeout in prod"},
            },
            {
                "type": "assistant",
                "sessionId": "sess-1",
                "cwd": "/tmp/demo",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:00:03Z",
                "message": {"role": "assistant", "content": [{"type": "text", "text": "check retry path"}]},
            },
        ],
    )
    build_index(paths)

    hits = search_sessions(paths, "redis timeout", project_slug="demo")

    assert len(hits) == 1
    assert hits[0].session_id == "sess-1"
    assert "redis" in hits[0].snippet.lower()


def test_build_preview_text_orders_why_first() -> None:
    preview = build_preview_text(
        why_matched="matched content contains redis timeout",
        first_user_prompt="想找 redis timeout 那次",
        snippet="...redis timeout in prod...",
        source_file="/tmp/session.jsonl",
        session_id="sess-1",
        raw=False,
    )

    lines = preview.splitlines()
    assert lines[0] == "Why matched"
    assert lines[2] == "First user prompt"
```

- [ ] **Step 2: 运行测试，确认 search 还不存在**

Run: `pytest tests/test_search.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'ccr.search'`

- [ ] **Step 3: 写最小实现，让结果先可检索，再可判别**

```python
# src/ccr/search.py
import re
import sqlite3

from ccr.config import Paths
from ccr.models import SearchHit


def _quote_fts_query(query: str) -> str:
    terms = [term for term in re.split(r"\s+", query.strip()) if term]
    return " ".join(f'"{term.replace("\"", "\"\"")}"' for term in terms)


def search_sessions(paths: Paths, query: str | None, project_slug: str | None = None, git_branch: str | None = None) -> list[SearchHit]:
    sql = """
    select
        s.session_id,
        s.title,
        s.project_slug,
        s.git_branch,
        s.last_active_at,
        'matched content contains ' || ? as why_matched,
        snippet(fts_messages, 1, '[', ']', '…', 16) as snippet,
        s.source_file
    from fts_messages
    join sessions s on s.session_id = fts_messages.session_id
    where (? = '' or fts_messages match ?)
      and (? is null or s.project_slug = ?)
      and (? is null or s.git_branch = ?)
    group by s.session_id
    order by s.last_active_at desc
    limit 50
    """
    fts_query = _quote_fts_query(query or "")
    with sqlite3.connect(paths.index_db) as conn:
        rows = conn.execute(
            sql,
            (query or "recent", fts_query, fts_query, project_slug, project_slug, git_branch, git_branch),
        ).fetchall()
    return [
        SearchHit(
            session_id=row[0],
            title=row[1] or "(untitled)",
            project_slug=row[2],
            git_branch=row[3],
            last_active_at=row[4],
            why_matched=row[5],
            snippet=row[6] or "",
            source_file=row[7],
        )
        for row in rows
    ]


def get_hit_by_session_id(paths: Paths, session_id: str) -> SearchHit:
    with sqlite3.connect(paths.index_db) as conn:
        row = conn.execute(
            """
            select
                s.session_id,
                s.title,
                s.project_slug,
                s.git_branch,
                s.last_active_at,
                'selected session ' || s.session_id,
                substr(group_concat(m.content, ' '), 1, 160),
                s.source_file
            from sessions s
            left join messages m on m.session_id = s.session_id
            where s.session_id = ?
            group by s.session_id
            """,
            (session_id,),
        ).fetchone()
    if row is None:
        raise LookupError(f"unknown session id: {session_id}")
    return SearchHit(
        session_id=row[0],
        title=row[1] or "(untitled)",
        project_slug=row[2],
        git_branch=row[3],
        last_active_at=row[4],
        why_matched=row[5],
        snippet=row[6],
        source_file=row[7],
    )


def build_preview_text(*, why_matched: str, first_user_prompt: str, snippet: str, source_file: str, session_id: str, raw: bool) -> str:
    sections = [
        "Why matched",
        why_matched,
        "First user prompt",
        first_user_prompt,
        "Snippet",
        snippet,
        "Source",
        source_file,
        "Session",
        session_id,
    ]
    if raw:
        sections.extend(["Raw mode", "enabled"])
    return "\n".join(sections)

# src/ccr/cli.py
from ccr.search import build_preview_text, get_hit_by_session_id, search_sessions


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    paths = Paths.from_home()
    if args.command == "search":
        for hit in search_sessions(paths, args.query):
            print(f"{hit.last_active_at}\t{hit.project_slug}\t{hit.title}\t{hit.session_id}")
        return 0
    if args.command == "_preview":
        hit = get_hit_by_session_id(paths, args.session_id)
        print(
            build_preview_text(
                why_matched=hit.why_matched or f"selected session {hit.session_id}",
                first_user_prompt=hit.title,
                snippet=hit.snippet,
                source_file=hit.source_file,
                session_id=hit.session_id,
                raw=args.raw,
            )
        )
        return 0
    if args.command == "doctor":
        report = inspect_index(paths)
        print(report.status)
        for issue in report.issues:
            print(f"issue: {issue}")
        for warning in report.warnings:
            print(f"warning: {warning}")
        return 0
    if args.command == "index":
        report = build_index(paths)
        print(f"indexed {report.indexed_sessions} sessions / {report.indexed_messages} messages")
        return 0
    return 0
```

- [ ] **Step 4: 运行测试，确认搜索和 preview 可用**

Run: `pytest tests/test_search.py -q`
Expected: PASS with `2 passed`

- [ ] **Step 5: 提交 search / preview**

```bash
git add src/ccr/search.py src/ccr/cli.py tests/test_search.py
git commit -m "feat: add search and preview pipeline"
```

### Task 6: 接动作和 `fzf`，最后跑真实数据验收

**Files:**
- Create: `src/ccr/actions.py`
- Create: `src/ccr/ui.py`
- Create: `tests/test_actions_ui.py`
- Create: `tests/test_real_data_smoke.py`
- Modify: `src/ccr/cli.py`

- [ ] **Step 1: 写失败测试，锁 argv 调用、安全边界、`fzf` 命令拼装**

```python
# tests/test_actions_ui.py
from pathlib import Path

from ccr.actions import copy_session_id, open_source_file, resume_session
from ccr.ui import build_fzf_command


def test_resume_session_uses_argv(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr("subprocess.run", lambda argv, **kwargs: calls.append(argv))
    resume_session("7fc111bc-3f09-47f5-800c-92a0f4f458fa")
    assert calls == [["claude", "-r", "7fc111bc-3f09-47f5-800c-92a0f4f458fa"]]


def test_copy_session_id_uses_pbcopy(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr("subprocess.run", lambda argv, **kwargs: calls.append((argv, kwargs.get("input"))))
    copy_session_id("7fc111bc-3f09-47f5-800c-92a0f4f458fa")
    assert calls == [(["pbcopy"], "7fc111bc-3f09-47f5-800c-92a0f4f458fa")]


def test_open_source_file_rejects_escape(tmp_path) -> None:
    source_root = tmp_path / "projects"
    source_root.mkdir()
    try:
        open_source_file(Path("/tmp/outside.jsonl"), source_root=source_root)
    except ValueError as exc:
        assert "outside source root" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_build_fzf_command_contains_preview_binding() -> None:
    command = build_fzf_command("redis timeout")
    assert command[0] == "fzf"
    assert any("_preview" in arg for arg in command)
    assert any("ctrl-t" in arg for arg in command)
    assert any("--expect=enter,ctrl-y,ctrl-o" in arg for arg in command)

# tests/test_real_data_smoke.py
import os

import pytest

from ccr.config import Paths
from ccr.doctor import inspect_index
from ccr.search import search_sessions


@pytest.mark.skipif(os.getenv("CCR_REAL_DATA") != "1", reason="set CCR_REAL_DATA=1 to run")
def test_real_data_smoke() -> None:
    paths = Paths.from_home()
    report = inspect_index(paths)
    assert report.status in {"ready", "missing"}
    if report.status == "ready":
        search_sessions(paths, "session")
```

- [ ] **Step 2: 运行测试，确认动作和 UI 还不存在**

Run: `pytest tests/test_actions_ui.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'ccr.actions'`

- [ ] **Step 3: 写最小实现，把结果接到真实动作和 `fzf`**

```python
# src/ccr/actions.py
import re
import subprocess
from pathlib import Path

SESSION_ID_RE = re.compile(r"^[0-9a-f-]+$")


def _validate_session_id(session_id: str) -> None:
    if not SESSION_ID_RE.fullmatch(session_id):
        raise ValueError("invalid session id")


def resume_session(session_id: str) -> None:
    _validate_session_id(session_id)
    subprocess.run(["claude", "-r", session_id], check=True)


def open_source_file(source_file: Path, *, source_root: Path) -> None:
    resolved = source_file.resolve()
    root = source_root.resolve()
    if root not in resolved.parents:
        raise ValueError("outside source root")
    subprocess.run(["open", str(resolved)], check=True)


def copy_session_id(session_id: str) -> None:
    _validate_session_id(session_id)
    subprocess.run(["pbcopy"], input=session_id, text=True, check=True)

# src/ccr/ui.py
from ccr.models import SearchHit


def format_candidates(hits: list[SearchHit]) -> str:
    return "\n".join(
        f"{hit.last_active_at}\t{hit.project_slug}\t{hit.git_branch or '-'}\t{hit.title}\t{hit.session_id}"
        for hit in hits
    )


def build_fzf_command(query: str | None) -> list[str]:
    base = [
        "fzf",
        "--ansi",
        "--delimiter=\t",
        "--with-nth=1,2,3,4",
        "--preview=python -m ccr.cli _preview {5}",
        "--expect=enter,ctrl-y,ctrl-o",
        "--bind=ctrl-t:change-preview(python -m ccr.cli _preview {5} --raw)+refresh-preview",
        "--bind=ctrl-r:refresh-preview",
    ]
    if query:
        base.append(f"--query={query}")
    return base

# src/ccr/cli.py
from pathlib import Path
import subprocess

from ccr.actions import copy_session_id, open_source_file, resume_session
from ccr.search import build_preview_text, get_hit_by_session_id, search_sessions
from ccr.ui import build_fzf_command, format_candidates


def _selected_session_id(selection: str) -> str:
    return selection.split("\t")[-1]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    paths = Paths.from_home()
    if args.command == "open":
        hit = get_hit_by_session_id(paths, args.session_id)
        open_source_file(Path(hit.source_file), source_root=paths.source_root)
        return 0
    if args.command == "search":
        hits = search_sessions(paths, args.query)
        if not hits:
            print("No matches")
            return 0
        payload = format_candidates(hits)
        result = subprocess.run(
            build_fzf_command(args.query),
            input=payload,
            text=True,
            check=True,
            capture_output=True,
        )
        lines = [line for line in result.stdout.splitlines() if line]
        if not lines:
            return 0
        key = lines[0]
        selection = lines[1] if len(lines) > 1 else ""
        if not selection:
            return 0
        session_id = _selected_session_id(selection)
        hit = get_hit_by_session_id(paths, session_id)
        if key == "ctrl-y":
            copy_session_id(session_id)
        elif key == "ctrl-o":
            open_source_file(Path(hit.source_file), source_root=paths.source_root)
        else:
            resume_session(session_id)
        return 0
    if args.command == "_preview":
        hit = get_hit_by_session_id(paths, args.session_id)
        print(
            build_preview_text(
                why_matched=hit.why_matched or f"selected session {hit.session_id}",
                first_user_prompt=hit.title,
                snippet=hit.snippet,
                source_file=hit.source_file,
                session_id=hit.session_id,
                raw=args.raw,
            )
        )
        return 0
    if args.command == "doctor":
        report = inspect_index(paths)
        print(report.status)
        for issue in report.issues:
            print(f"issue: {issue}")
        for warning in report.warnings:
            print(f"warning: {warning}")
        return 0
    if args.command == "index":
        report = build_index(paths)
        print(f"indexed {report.indexed_sessions} sessions / {report.indexed_messages} messages")
        return 0
    return 0
```

- [ ] **Step 4: 跑单测、真实数据 smoke、性能和 recognition eval**

Run: `pytest tests/test_actions_ui.py tests/test_real_data_smoke.py -q`
Expected: PASS with `3 passed, 1 skipped`

Run: `CCR_REAL_DATA=1 pytest tests/test_real_data_smoke.py -q`
Expected: PASS with `1 passed` on a machine with real Claude transcript data

Run: `time python -m ccr.cli index`
Expected: Exit 0, wall clock close to V1 target (`< 5s` on the documented dataset)

Run: `python -m ccr.cli doctor`
Expected: `ready` plus any explicit warnings, never silent failure

Run: `python -m ccr.cli search "redis timeout"`
Expected: `fzf` opens with preview, and the first preview block is `Why matched`

Manual recognition eval checklist:
- 选 20 个真实历史任务，只给模糊线索，不给 `session_id`
- 记录是否在 1-2 次移动内认出目标 session
- 记录误认率、放弃率、raw preview 使用率
- 若识别率不达标，先回改 `title` / `summary` / `snippet`，不扩 scope

- [ ] **Step 5: 提交动作层和真实验收**

```bash
git add src/ccr/actions.py src/ccr/ui.py src/ccr/cli.py tests/test_actions_ui.py tests/test_real_data_smoke.py
git commit -m "feat: wire fzf actions for session recall"
```

## 自查

### Spec coverage
- 本地读取 `~/.claude/projects/**/*.jsonl`：Task 2、Task 3
- SQLite FTS5 + 原子换库：Task 3
- `ccr doctor/index/search/open`：Task 1、Task 4、Task 5、Task 6
- `why matched` / 首问 / snippet / raw fallback：Task 5、Task 6
- argv-only 动作和路径约束：Task 6
- 真实数据 benchmark / recognition eval：Task 6

### Placeholder scan
- 未使用 `TODO`、`TBD`、`implement later`、`fill in details`
- 每个任务都给了准确文件路径、代码块、命令和预期结果

### Type consistency
- transcript 解析统一产出 `ParsedSession`
- 索引阶段统一消费 `ParsedSession`
- 搜索统一产出 `SearchHit`
- 诊断统一产出 `HealthReport`
- 动作层统一以 `session_id` 和 `source_file` 为输入，不引入第二套命名
