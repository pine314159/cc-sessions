import json
import os
import sqlite3
from datetime import UTC, datetime

from ccr.adapter import parse_transcript
from ccr.config import Paths
from ccr.models import BuildReport, ParsedSession

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY,
    project_slug TEXT NOT NULL,
    cwd TEXT,
    git_branch TEXT,
    started_at TEXT,
    last_active_at TEXT,
    title TEXT,
    summary TEXT,
    first_user_prompt TEXT,
    message_count INTEGER NOT NULL,
    source_file TEXT NOT NULL,
    file_mtime INTEGER NOT NULL
);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    ts TEXT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    ordinal INTEGER NOT NULL
);
CREATE INDEX messages_session_id ON messages(session_id);
CREATE VIRTUAL TABLE fts_messages USING fts5(session_id, content);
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
        INSERT INTO sessions (
            session_id, project_slug, cwd, git_branch, started_at, last_active_at,
            title, summary, first_user_prompt, message_count, source_file, file_mtime
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            "INSERT INTO messages (session_id, ts, role, content, ordinal) VALUES (?, ?, ?, ?, ?)",
            (parsed.session_id, message.timestamp, message.role, message.content, message.ordinal),
        )
        conn.execute(
            "INSERT INTO fts_messages (session_id, content) VALUES (?, ?)",
            (parsed.session_id, message.content),
        )


def build_index(paths: Paths, *, rebuild: bool = False) -> BuildReport:
    """Build an FTS5 SQLite index from all *.jsonl transcripts under paths.source_root.

    Atomicity contract:
    - Writes schema to paths.temp_db.
    - On success, atomically replaces paths.index_db via os.replace (paths.temp_db.replace).
    - On any exception, the old paths.index_db is never touched.
    - Lock file is always cleaned up in finally.

    rebuild is kept for CLI compatibility. Builds are always full rebuilds; the flag does
    not bypass atomic replacement or delete the last good snapshot up front.
    """
    paths.cache_dir.mkdir(parents=True, exist_ok=True)

    _ = rebuild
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
                if "subagents" in source_file.parts:
                    continue
                parsed = parse_transcript(source_file)
                warning_count += len(parsed.warnings)
                if parsed.is_incompatible:
                    incompatible_files.append(str(source_file))
                    continue
                _insert_session(conn, parsed, int(source_file.stat().st_mtime))
                indexed_sessions += 1
                indexed_messages += len(parsed.messages)
            conn.commit()

        # Atomic replacement: temp_db -> index_db
        paths.temp_db.replace(paths.index_db)

        meta = {
            "schema_version": SCHEMA_VERSION,
            "built_at": datetime.now(UTC).isoformat(),
            "source_root": str(paths.source_root),
            "warning_count": warning_count,
            "incompatible_files": incompatible_files,
        }
        paths.meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

        return BuildReport(
            indexed_sessions=indexed_sessions,
            indexed_messages=indexed_messages,
            warning_count=warning_count,
            incompatible_files=incompatible_files,
        )
    finally:
        # Clean up temp_db only if the atomic swap never completed (i.e. the build
        # failed before paths.temp_db.replace(paths.index_db) was called).  After a
        # successful swap temp_db no longer exists, so this branch is a no-op then.
        if paths.temp_db.exists():
            paths.temp_db.unlink()
        _remove_lock(paths)
