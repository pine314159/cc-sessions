from pathlib import Path
from types import SimpleNamespace

from ccr.cli import main
from ccr.models import SearchHit
from ccr.ui import build_fzf_command, format_candidates
from tests.helpers import make_paths

SESSION_ID = "7fc111bc-3f09-47f5-800c-92a0f4f458fa"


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


def test_resume_session_uses_claude_resume_argv(monkeypatch) -> None:
    from ccr.actions import resume_session

    calls = []

    monkeypatch.setattr("subprocess.run", lambda argv, **kwargs: calls.append((argv, kwargs)))

    resume_session(SESSION_ID)

    assert calls == [(["claude", "-r", SESSION_ID], {"check": True})]


def test_resume_session_rejects_non_uuid_like_id() -> None:
    from ccr.actions import resume_session

    try:
        resume_session("not-a-session-id")
    except ValueError as exc:
        assert "invalid session id" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_copy_session_id_uses_pbcopy_with_input(monkeypatch) -> None:
    from ccr.actions import copy_session_id

    calls = []

    monkeypatch.setattr("subprocess.run", lambda argv, **kwargs: calls.append((argv, kwargs)))

    copy_session_id(SESSION_ID)

    assert calls == [(["pbcopy"], {"input": SESSION_ID, "text": True, "check": True})]


def test_open_source_file_opens_resolved_path_inside_root(tmp_path, monkeypatch) -> None:
    from ccr.actions import open_source_file

    source_root = tmp_path / "projects"
    target = source_root / "demo" / "session.jsonl"
    target.parent.mkdir(parents=True)
    target.write_text("{}\n", encoding="utf-8")

    calls = []
    monkeypatch.setattr("subprocess.run", lambda argv, **kwargs: calls.append((argv, kwargs)))

    open_source_file(target.parent / ".." / "demo" / "session.jsonl", source_root=source_root)

    assert calls == [(["open", str(target.resolve())], {"check": True})]


def test_open_source_file_rejects_escape(tmp_path) -> None:
    from ccr.actions import open_source_file

    source_root = tmp_path / "projects"
    source_root.mkdir()

    try:
        open_source_file(Path("/tmp/outside.jsonl"), source_root=source_root)
    except ValueError as exc:
        assert "outside source root" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_format_candidates_renders_tsv_rows_in_expected_order() -> None:
    hit = _make_hit()

    assert format_candidates([hit]) == (
        "2026-05-10T10:10:05Z\tdemo\tmaster\tredis timeout in prod\t7fc111bc-3f09-47f5-800c-92a0f4f458fa"
    )


def test_build_fzf_command_contains_preview_bindings_and_query() -> None:
    command = build_fzf_command("redis timeout")

    assert command[0] == "fzf"
    assert any("_preview {5}" in arg for arg in command)
    assert "--expect=enter,ctrl-y,ctrl-o" in command
    assert any("ctrl-t" in arg and "--raw" in arg for arg in command)
    assert any("ctrl-r:refresh-preview" in arg for arg in command)
    assert "--query=redis timeout" in command
    assert "--preview-window=right:50%:wrap" in command


def test_cli_open_uses_session_lookup_and_open_source_file(tmp_path, monkeypatch) -> None:
    from ccr import cli

    paths = make_paths(tmp_path)
    hit = _make_hit(source_file=str(paths.source_root / "demo" / "session.jsonl"))
    calls = []

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))
    monkeypatch.setattr(cli, "get_hit_by_session_id", lambda paths_arg, session_id: hit)
    monkeypatch.setattr(
        cli,
        "open_source_file",
        lambda source_file, *, source_root: calls.append((source_file, source_root)),
    )

    assert main(["open", hit.session_id]) == 0
    assert calls == [(Path(hit.source_file), paths.source_root)]


def test_cli_search_prints_no_matches_when_empty(tmp_path, monkeypatch, capsys) -> None:
    from ccr import cli

    paths = make_paths(tmp_path)

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))
    monkeypatch.setattr(cli, "search_sessions", lambda paths_arg, query, **kw: [])
    monkeypatch.setattr(cli.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("fzf should not run")))

    assert main(["search", "redis timeout"]) == 0
    assert capsys.readouterr().out.strip() == "No matches"


def test_cli_search_passes_all_filters_to_search_sessions(tmp_path, monkeypatch, capsys) -> None:
    from ccr import cli

    paths = make_paths(tmp_path)
    captured = {}

    def fake_search_sessions(paths_arg, query, **kw):
        captured["paths"] = paths_arg
        captured["query"] = query
        captured["filters"] = kw
        return []

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))
    monkeypatch.setattr(cli, "search_sessions", fake_search_sessions)
    monkeypatch.setattr(cli.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("fzf should not run")))

    assert main([
        "search",
        "redis timeout",
        "--project",
        "demo",
        "--branch",
        "master",
        "--cwd",
        "/tmp/demo",
        "--since",
        "2026-05-10T10:05:00Z",
        "--until",
        "2026-05-10T10:15:00Z",
    ]) == 0
    assert capsys.readouterr().out.strip() == "No matches"
    assert captured == {
        "paths": paths,
        "query": "redis timeout",
        "filters": {
            "project_slug": "demo",
            "git_branch": "master",
            "cwd": "/tmp/demo",
            "since": "2026-05-10T10:05:00Z",
            "until": "2026-05-10T10:15:00Z",
        },
    }


def test_cli_search_enter_resumes_selected_session(tmp_path, monkeypatch) -> None:
    from ccr import cli

    paths = make_paths(tmp_path)
    hit = _make_hit(source_file=str(paths.source_root / "demo" / "session.jsonl"))
    resumed = []

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))
    monkeypatch.setattr(cli, "search_sessions", lambda paths_arg, query, **kw: [hit])
    monkeypatch.setattr(cli, "resume_session", lambda session_id: resumed.append(session_id))
    monkeypatch.setattr(cli, "copy_session_id", lambda session_id: (_ for _ in ()).throw(AssertionError("copy should not run")))
    monkeypatch.setattr(
        cli,
        "open_source_file",
        lambda source_file, *, source_root: (_ for _ in ()).throw(AssertionError("open should not run")),
    )
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda argv, **kwargs: SimpleNamespace(
            stdout=f"enter\n{format_candidates([hit])}\n",
            returncode=0,
        ),
    )

    assert main(["search", "redis timeout"]) == 0
    assert resumed == [hit.session_id]


def test_cli_search_ctrl_y_copies_selected_session_id(tmp_path, monkeypatch) -> None:
    from ccr import cli

    paths = make_paths(tmp_path)
    hit = _make_hit(source_file=str(paths.source_root / "demo" / "session.jsonl"))
    copied = []

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))
    monkeypatch.setattr(cli, "search_sessions", lambda paths_arg, query, **kw: [hit])
    monkeypatch.setattr(cli, "copy_session_id", lambda session_id: copied.append(session_id))
    monkeypatch.setattr(cli, "resume_session", lambda session_id: (_ for _ in ()).throw(AssertionError("resume should not run")))
    monkeypatch.setattr(
        cli,
        "open_source_file",
        lambda source_file, *, source_root: (_ for _ in ()).throw(AssertionError("open should not run")),
    )
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda argv, **kwargs: SimpleNamespace(
            stdout=f"ctrl-y\n{format_candidates([hit])}\n",
            returncode=0,
        ),
    )

    assert main(["search", "redis timeout"]) == 0
    assert copied == [hit.session_id]


def test_cli_search_ctrl_o_opens_selected_source_file(tmp_path, monkeypatch) -> None:
    from ccr import cli

    paths = make_paths(tmp_path)
    hit = _make_hit(source_file=str(paths.source_root / "demo" / "session.jsonl"))
    opened = []

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))
    monkeypatch.setattr(cli, "search_sessions", lambda paths_arg, query, **kw: [hit])
    monkeypatch.setattr(cli, "get_hit_by_session_id", lambda paths_arg, session_id: hit)
    monkeypatch.setattr(
        cli,
        "open_source_file",
        lambda source_file, *, source_root: opened.append((source_file, source_root)),
    )
    monkeypatch.setattr(cli, "resume_session", lambda session_id: (_ for _ in ()).throw(AssertionError("resume should not run")))
    monkeypatch.setattr(cli, "copy_session_id", lambda session_id: (_ for _ in ()).throw(AssertionError("copy should not run")))
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda argv, **kwargs: SimpleNamespace(
            stdout=f"ctrl-o\n{format_candidates([hit])}\n",
            returncode=0,
        ),
    )

    assert main(["search", "redis timeout"]) == 0
    assert opened == [(Path(hit.source_file), paths.source_root)]


def test_cli_preview_uses_session_lookup_and_build_preview_text(tmp_path, monkeypatch, capsys) -> None:
    from ccr import cli

    paths = make_paths(tmp_path)
    hit = _make_hit(source_file=str(paths.source_root / "demo" / "session.jsonl"))
    calls = []

    monkeypatch.setattr(cli.Paths, "from_home", classmethod(lambda cls, home=None: paths))
    monkeypatch.setattr(cli, "get_hit_by_session_id", lambda paths_arg, session_id: hit)
    monkeypatch.setattr(
        cli,
        "build_preview_text",
        lambda **kwargs: calls.append(kwargs) or "preview payload",
    )

    assert main(["_preview", hit.session_id, "--raw"]) == 0
    assert capsys.readouterr().out.strip() == "preview payload"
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
