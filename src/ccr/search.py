import re
import sqlite3

from ccr.config import Paths
from ccr.models import SearchHit

_TERM_RE = re.compile(r'"([^"]+)"|(\S+)')


class MissingIndexError(Exception):
    """Raised when index.db does not exist; caller should prompt 'run ccr index'."""


def _require_index(paths: Paths) -> None:
    """Raise MissingIndexError if index.db is absent (never touch the filesystem)."""
    if not paths.index_db.exists():
        raise MissingIndexError(
            f"Index not found at {paths.index_db}. Run 'ccr index' first."
        )


def _quote_fts_query(query: str) -> str:
    terms: list[str] = []
    for quoted, bare in _TERM_RE.findall(query.strip()):
        term = (quoted or bare).strip()
        if term:
            terms.append(f'"{term.replace("\"", "\"\"")}"')
    return " ".join(terms)


def _build_why_matched(
    *,
    query: str | None = None,
    project_slug: str | None = None,
    git_branch: str | None = None,
    cwd: str | None = None,
    since: str | None = None,
    until: str | None = None,
    session_id: str | None = None,
) -> str:
    if session_id is not None:
        return f"selected session_id={session_id}"

    parts: list[str] = []
    if query and query.strip():
        parts.append(f'matched query "{query.strip()}"')
    else:
        parts.append("recent session")
    if project_slug:
        parts.append(f"project_slug={project_slug}")
    if git_branch:
        parts.append(f"git_branch={git_branch}")
    if cwd:
        parts.append(f"cwd={cwd}")
    if since:
        parts.append(f"since={since}")
    if until:
        parts.append(f"until={until}")
    return "; ".join(parts)


def _clean_snippet(text: str | None) -> str:
    if not text:
        return ""
    collapsed = " ".join(text.split())
    if len(collapsed) <= 200:
        return collapsed
    return collapsed[:199].rstrip() + "…"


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


def search_sessions(
    paths: Paths,
    query: str | None,
    project_slug: str | None = None,
    git_branch: str | None = None,
    cwd: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[SearchHit]:
    _require_index(paths)
    query_text = (query or "").strip()

    with sqlite3.connect(paths.index_db) as conn:
        if query_text:
            rows = conn.execute(
                """
                WITH matched AS (
                    SELECT
                        fts_messages.rowid AS message_rowid,
                        fts_messages.session_id AS session_id,
                        snippet(fts_messages, 1, '[', ']', '…', 16) AS snippet,
                        bm25(fts_messages) AS score
                    FROM fts_messages
                    WHERE fts_messages MATCH ?
                ),
                ranked AS (
                    SELECT
                        session_id,
                        snippet,
                        score,
                        COUNT(*) OVER (PARTITION BY session_id) AS hit_count,
                        ROW_NUMBER() OVER (
                            PARTITION BY session_id
                            ORDER BY score ASC, message_rowid ASC
                        ) AS rank
                    FROM matched
                )
                SELECT
                    s.session_id,
                    s.title,
                    s.project_slug,
                    s.git_branch,
                    s.last_active_at,
                    COALESCE(ranked.snippet, s.summary, s.first_user_prompt, ''),
                    s.source_file,
                    s.first_user_prompt
                FROM ranked
                JOIN sessions s ON s.session_id = ranked.session_id
                WHERE ranked.rank = 1
                  AND (? IS NULL OR s.project_slug = ?)
                  AND (? IS NULL OR s.git_branch = ?)
                  AND (? IS NULL OR s.cwd = ?)
                  AND (? IS NULL OR s.last_active_at >= ?)
                  AND (? IS NULL OR s.last_active_at <= ?)
                ORDER BY ranked.score ASC, s.last_active_at DESC, ranked.hit_count DESC, s.session_id ASC
                LIMIT 50
                """,
                (
                    _quote_fts_query(query_text),
                    project_slug, project_slug,
                    git_branch, git_branch,
                    cwd, cwd,
                    since, since,
                    until, until,
                ),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT
                    s.session_id,
                    s.title,
                    s.project_slug,
                    s.git_branch,
                    s.last_active_at,
                    COALESCE(s.summary, s.first_user_prompt, ''),
                    s.source_file,
                    s.first_user_prompt
                FROM sessions s
                WHERE (? IS NULL OR s.project_slug = ?)
                  AND (? IS NULL OR s.git_branch = ?)
                  AND (? IS NULL OR s.cwd = ?)
                  AND (? IS NULL OR s.last_active_at >= ?)
                  AND (? IS NULL OR s.last_active_at <= ?)
                ORDER BY s.last_active_at DESC, s.session_id ASC
                LIMIT 50
                """,
                (
                    project_slug, project_slug,
                    git_branch, git_branch,
                    cwd, cwd,
                    since, since,
                    until, until,
                ),
            ).fetchall()

    why_matched = _build_why_matched(
        query=query_text,
        project_slug=project_slug,
        git_branch=git_branch,
        cwd=cwd,
        since=since,
        until=until,
    )
    return [_row_to_hit(row, why_matched=why_matched) for row in rows]


def get_hit_by_session_id(paths: Paths, session_id: str) -> SearchHit:
    _require_index(paths)
    with sqlite3.connect(paths.index_db) as conn:
        row = conn.execute(
            """
            SELECT
                s.session_id,
                s.title,
                s.project_slug,
                s.git_branch,
                s.last_active_at,
                COALESCE(s.summary, s.first_user_prompt, ''),
                s.source_file,
                s.first_user_prompt
            FROM sessions s
            WHERE s.session_id = ?
            """,
            (session_id,),
        ).fetchone()

    if row is None:
        raise LookupError(f"unknown session id: {session_id}")

    return _row_to_hit(row, why_matched=_build_why_matched(session_id=session_id))


def _preview_value(value: str | None) -> str:
    return value if value else "-"


def build_preview_text(
    *,
    title: str | None = None,
    why_matched: str,
    first_user_prompt: str | None = None,
    snippet: str | None = None,
    project_slug: str | None = None,
    git_branch: str | None = None,
    last_active_at: str | None = None,
    source_file: str,
    session_id: str,
    source_root: "str | Path",
    raw: bool,
) -> str:
    from pathlib import Path

    lines: list[str] = []

    # 1. Title
    lines.append("Title")
    lines.append(_preview_value(title))
    lines.append("")

    # 2. Why matched
    lines.append("Why matched")
    lines.append(_preview_value(why_matched))
    lines.append("")

    # 3. First user prompt
    lines.append("First user prompt")
    lines.append(_preview_value(first_user_prompt))
    lines.append("")

    # 4. Snippet
    lines.append("Snippet")
    lines.append(_preview_value(snippet))
    lines.append("")

    # 5. Meta (project / branch / last_active_at)
    lines.append("Meta")
    lines.append(f"project: {_preview_value(project_slug)}")
    lines.append(f"branch: {_preview_value(git_branch)}")
    lines.append(f"last_active_at: {_preview_value(last_active_at)}")
    lines.append("")

    # 6. Source
    lines.append("Source")
    lines.append(_preview_value(source_file))
    lines.append("")

    # 7. Session
    lines.append("Session")
    lines.append(_preview_value(session_id))

    if raw:
        lines.append("")
        lines.append("Raw transcript")
        raw_content = _read_raw_transcript(source_file, source_root=source_root)
        lines.append(raw_content)

    return "\n".join(lines)


def _read_raw_transcript(source_file: str, *, source_root: "str | Path") -> str:
    from pathlib import Path

    resolved = Path(source_file).resolve()
    root = Path(source_root).resolve()

    # Enforce source-root boundary — default-deny, always required
    try:
        resolved.relative_to(root)
    except ValueError:
        return "outside source root"

    if not resolved.exists():
        return "Source file missing"

    try:
        return resolved.read_text(encoding="utf-8")
    except OSError as exc:
        return f"Source file missing: {exc}"
