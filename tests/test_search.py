import pytest

from ccr.cli import main
from ccr.indexer import build_index
from ccr.search import (
    MissingIndexError,
    _quote_fts_query,
    build_preview_text,
    get_hit_by_session_id,
    search_sessions,
)
from tests.helpers import make_paths, write_jsonl


def _seed_search_index(paths) -> None:
    write_jsonl(
        paths.source_root / "demo" / "session-1.jsonl",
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
    write_jsonl(
        paths.source_root / "demo" / "session-2.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-2",
                "cwd": "/tmp/demo",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:10:00Z",
                "message": {"role": "user", "content": "redis timeout in prod"},
            },
            {
                "type": "assistant",
                "sessionId": "sess-2",
                "cwd": "/tmp/demo",
                "gitBranch": "master",
                "timestamp": "2026-05-10T10:10:05Z",
                "message": {"role": "assistant", "content": [{"type": "text", "text": "roll back the deploy"}]},
            },
        ],
    )
    write_jsonl(
        paths.source_root / "other" / "session-3.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-3",
                "cwd": "/tmp/other",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:20:00Z",
                "message": {"role": "user", "content": "redis timeout in prod"},
            },
            {
                "type": "assistant",
                "sessionId": "sess-3",
                "cwd": "/tmp/other",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:20:03Z",
                "message": {"role": "assistant", "content": [{"type": "text", "text": "different project"}]},
            },
        ],
    )
    build_index(paths)


# ---------------------------------------------------------------------------
# 1. query escaping keeps multi-term searches safe
# ---------------------------------------------------------------------------


def test_quote_fts_query_wraps_each_term_safely() -> None:
    assert _quote_fts_query('redis timeout [prod] "quoted phrase" path/to/file.ts foo-bar') == (
        '"redis" "timeout" "[prod]" "quoted phrase" "path/to/file.ts" "foo-bar"'
    )


# ---------------------------------------------------------------------------
# 2. search returns filtered, ranked hits from the SQLite index
# ---------------------------------------------------------------------------


def test_search_sessions_returns_ranked_hits_and_filters(tmp_path) -> None:
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    hits = search_sessions(paths, "redis timeout", project_slug="demo", git_branch="master")

    assert [hit.session_id for hit in hits] == ["sess-2", "sess-1"]
    assert hits[0].title == "redis timeout in prod"
    assert hits[0].project_slug == "demo"
    assert hits[0].git_branch == "master"
    assert hits[0].last_active_at == "2026-05-10T10:10:05Z"
    assert 'redis timeout' in hits[0].why_matched
    assert 'project_slug=demo' in hits[0].why_matched
    assert 'git_branch=master' in hits[0].why_matched
    assert 'redis' in hits[0].snippet.lower()
    assert hits[0].source_file.endswith("session-2.jsonl")


# ---------------------------------------------------------------------------
# 3. preview lookup uses session_id directly and returns useful preview data
# ---------------------------------------------------------------------------


def test_get_hit_by_session_id_returns_preview_friendly_hit(tmp_path) -> None:
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    hit = get_hit_by_session_id(paths, "sess-1")

    assert hit.session_id == "sess-1"
    assert hit.title == "redis timeout in prod"
    assert hit.why_matched == "selected session_id=sess-1"
    assert "redis timeout in prod" in hit.snippet
    assert hit.source_file.endswith("session-1.jsonl")
    assert hit.first_user_prompt == "redis timeout in prod"


# ---------------------------------------------------------------------------
# 4. preview text keeps Why matched first and raw=False shows no Raw section
# ---------------------------------------------------------------------------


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

    lines = preview.splitlines()
    # Sections in order: Title, Why matched, First user prompt, Snippet, Meta, Source, Session
    assert "Title" in preview
    assert "redis timeout in prod" in preview
    assert "Why matched" in preview
    assert 'matched query "redis timeout"' in preview
    assert "First user prompt" in preview
    assert "想找 redis timeout 那次" in preview
    assert "Snippet" in preview
    assert "Meta" in preview
    assert "demo" in preview
    assert "master" in preview
    assert "2026-05-10T10:10:05Z" in preview
    assert "Source" in preview
    assert "Session" in preview
    assert "sess-1" in preview
    # Sections appear in the correct order
    title_pos = preview.index("Title")
    why_pos = preview.index("Why matched")
    prompt_pos = preview.index("First user prompt")
    snippet_pos = preview.index("Snippet")
    meta_pos = preview.index("Meta")
    source_pos = preview.index("Source")
    session_pos = preview.index("Session")
    assert title_pos < why_pos < prompt_pos < snippet_pos < meta_pos < source_pos < session_pos
    assert "Raw transcript" not in preview
    assert "Source file missing" not in preview


# ---------------------------------------------------------------------------
# 4b. raw=True reads real file content when source file exists
# ---------------------------------------------------------------------------


def test_build_preview_text_raw_shows_real_file_content(tmp_path) -> None:
    source_root = tmp_path / "projects"
    source_root.mkdir()
    source_file = source_root / "demo" / "session.jsonl"
    source_file.parent.mkdir(parents=True)
    source_file.write_text('{"line": 1}\n{"line": 2}\n', encoding="utf-8")

    preview = build_preview_text(
        title="hello",
        why_matched="selected session_id=sess-1",
        first_user_prompt="hello",
        snippet="hello",
        project_slug=None,
        git_branch=None,
        last_active_at=None,
        source_file=str(source_file),
        session_id="sess-1",
        source_root=source_root,
        raw=True,
    )

    lines = preview.splitlines()
    assert lines[0] == "Title"
    assert "Raw transcript" in preview
    assert '{"line": 1}' in preview
    assert '{"line": 2}' in preview


# ---------------------------------------------------------------------------
# 4c. raw=True shows fallback when source file is missing (no crash)
# ---------------------------------------------------------------------------


def test_build_preview_text_raw_shows_fallback_when_source_missing(tmp_path) -> None:
    source_root = tmp_path / "projects"
    source_root.mkdir()

    preview = build_preview_text(
        title="hello",
        why_matched="selected session_id=sess-1",
        first_user_prompt="hello",
        snippet="hello",
        project_slug=None,
        git_branch=None,
        last_active_at=None,
        source_file=str(source_root / "nonexistent.jsonl"),
        session_id="sess-1",
        source_root=source_root,
        raw=True,
    )

    lines = preview.splitlines()
    assert lines[0] == "Title"
    assert "Source file missing" in preview


# ---------------------------------------------------------------------------
# 4d. raw=True rejects escape path (outside source_root) — fail closed
# ---------------------------------------------------------------------------


def test_build_preview_text_raw_rejects_escape_path(tmp_path) -> None:
    source_root = tmp_path / "projects"
    source_root.mkdir()

    preview = build_preview_text(
        title="hello",
        why_matched="selected session_id=sess-1",
        first_user_prompt="hello",
        snippet="hello",
        project_slug=None,
        git_branch=None,
        last_active_at=None,
        source_file="/etc/passwd",
        session_id="sess-1",
        source_root=source_root,
        raw=True,
    )

    # Must not crash, must not expose /etc/passwd content
    assert "Title" in preview
    assert "outside source root" in preview


# ---------------------------------------------------------------------------
# 5. CLI preview uses the lookup helper
# ---------------------------------------------------------------------------


def test_cli_preview_uses_session_lookup(tmp_path, monkeypatch, capsys) -> None:
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    from ccr import cli

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))

    assert main(["_preview", "sess-1", "--raw"]) == 0

    output = capsys.readouterr().out
    assert output.splitlines()[0] == "Title"
    assert "selected session_id=sess-1" in output
    assert "Raw transcript" in output
    # The source file exists and was indexed; its content should appear
    assert "redis timeout in prod" in output


# ---------------------------------------------------------------------------
# 6. Missing index — fail-closed: no empty DB created, clear guidance raised
# ---------------------------------------------------------------------------


def test_search_sessions_raises_missing_index_error_when_index_db_absent(tmp_path) -> None:
    """search_sessions() must raise MissingIndexError (not create an empty DB)
    when cache_dir exists but index.db does not."""
    paths = make_paths(tmp_path)
    # Create cache_dir but NOT index.db — simulates post-`ccr index` hasn't been run yet.
    paths.cache_dir.mkdir(parents=True, exist_ok=True)

    with pytest.raises(MissingIndexError):
        search_sessions(paths, "foo")

    # The index DB must NOT have been silently created.
    assert not paths.index_db.exists()


def test_get_hit_by_session_id_raises_missing_index_error_when_index_db_absent(tmp_path) -> None:
    """get_hit_by_session_id() must raise MissingIndexError when index.db is absent."""
    paths = make_paths(tmp_path)
    paths.cache_dir.mkdir(parents=True, exist_ok=True)

    with pytest.raises(MissingIndexError):
        get_hit_by_session_id(paths, "sess-1")

    assert not paths.index_db.exists()


def test_cli_search_missing_index_exits_cleanly_with_guidance(
    tmp_path, monkeypatch, capsys
) -> None:
    """CLI `search` must exit 0 (not stack-trace) and print run-ccr-index guidance."""
    paths = make_paths(tmp_path)
    paths.cache_dir.mkdir(parents=True, exist_ok=True)

    from ccr import cli

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))

    rc = main(["search", "foo"])

    assert rc == 0
    output = capsys.readouterr().out
    assert "ccr index" in output


def test_cli_open_missing_index_exits_cleanly_with_guidance(
    tmp_path, monkeypatch, capsys
) -> None:
    """CLI `open` must exit 0 (not stack-trace) and print run-ccr-index guidance."""
    paths = make_paths(tmp_path)
    paths.cache_dir.mkdir(parents=True, exist_ok=True)

    from ccr import cli

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))

    rc = main(["open", "sess-1"])

    assert rc == 0
    output = capsys.readouterr().out
    assert "ccr index" in output


def test_cli_preview_missing_index_exits_cleanly_with_guidance(
    tmp_path, monkeypatch, capsys
) -> None:
    """CLI `_preview` must exit 0 (not stack-trace) and print run-ccr-index guidance."""
    paths = make_paths(tmp_path)
    paths.cache_dir.mkdir(parents=True, exist_ok=True)

    from ccr import cli

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))

    rc = main(["_preview", "sess-1"])

    assert rc == 0
    output = capsys.readouterr().out
    assert "ccr index" in output


# ---------------------------------------------------------------------------
# 7. search_sessions: cwd filter restricts results
# ---------------------------------------------------------------------------


def test_search_sessions_filters_by_cwd(tmp_path) -> None:
    """Passing cwd= should exclude sessions whose cwd doesn't match."""
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    hits = search_sessions(paths, None, cwd="/tmp/demo")

    session_ids = [h.session_id for h in hits]
    assert "sess-1" in session_ids
    assert "sess-2" in session_ids
    # sess-3 has cwd=/tmp/other — must be excluded
    assert "sess-3" not in session_ids


def test_search_sessions_cwd_in_why_matched(tmp_path) -> None:
    """why_matched should mention cwd when cwd filter is active."""
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    hits = search_sessions(paths, None, cwd="/tmp/demo")

    assert hits
    assert "cwd=/tmp/demo" in hits[0].why_matched


# ---------------------------------------------------------------------------
# 8. search_sessions: since/until filter by last_active_at
# ---------------------------------------------------------------------------


def test_search_sessions_filters_by_since(tmp_path) -> None:
    """since= should exclude sessions with last_active_at before the cutoff."""
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    # sess-1 last_active_at=2026-05-10T10:00:03Z, sess-2=10:10:05Z, sess-3=10:20:03Z
    hits = search_sessions(paths, None, since="2026-05-10T10:05:00Z")

    session_ids = [h.session_id for h in hits]
    assert "sess-1" not in session_ids  # before cutoff
    assert "sess-2" in session_ids
    assert "sess-3" in session_ids


def test_search_sessions_filters_by_until(tmp_path) -> None:
    """until= should exclude sessions with last_active_at after the cutoff."""
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    hits = search_sessions(paths, None, until="2026-05-10T10:15:00Z")

    session_ids = [h.session_id for h in hits]
    assert "sess-1" in session_ids
    assert "sess-2" in session_ids
    assert "sess-3" not in session_ids  # after cutoff


def test_search_sessions_since_in_why_matched(tmp_path) -> None:
    """why_matched should mention since= when since filter is active."""
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    hits = search_sessions(paths, None, since="2026-05-10T10:05:00Z")

    assert hits
    assert "since=2026-05-10T10:05:00Z" in hits[0].why_matched


def test_search_sessions_until_in_why_matched(tmp_path) -> None:
    """why_matched should mention until= when until filter is active."""
    paths = make_paths(tmp_path)
    _seed_search_index(paths)

    hits = search_sessions(paths, None, until="2026-05-10T10:15:00Z")

    assert hits
    assert "until=2026-05-10T10:15:00Z" in hits[0].why_matched
