import os
import subprocess
import sys
from pathlib import Path

from ccr.cli import build_parser, main


def test_build_parser_has_expected_commands() -> None:
    parser = build_parser()
    expected = {"doctor", "index", "search", "open", "_preview"}
    # Commands that require a positional argument get a placeholder value.
    cmd_args: dict[str, list[str]] = {
        "open": ["open", "dummy-id"],
        "_preview": ["_preview", "dummy-id"],
    }
    for cmd in expected:
        args = cmd_args.get(cmd, [cmd])
        ns = parser.parse_args(args)
        assert ns.command == cmd


def test_main_without_args_returns_zero_and_prints_help(capsys) -> None:
    assert main([]) == 0
    assert "usage: ccr" in capsys.readouterr().out


def test_python_m_ccr_cli_runs_entrypoint() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    extra_paths = [str(repo_root / "src"), str(repo_root)]
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = os.pathsep.join(extra_paths + ([existing] if existing else []))

    result = subprocess.run(
        [sys.executable, "-m", "ccr.cli"],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )

    assert result.returncode == 0
    assert "usage: ccr" in result.stdout


# ---------------------------------------------------------------------------
# Task 27: search sub-command new filter flags
# ---------------------------------------------------------------------------


def test_search_parser_accepts_project_flag() -> None:
    parser = build_parser()
    ns = parser.parse_args(["search", "--project", "my-proj"])
    assert ns.project == "my-proj"
    assert ns.query is None


def test_search_parser_accepts_branch_flag() -> None:
    parser = build_parser()
    ns = parser.parse_args(["search", "--branch", "feat/foo"])
    assert ns.branch == "feat/foo"


def test_search_parser_accepts_cwd_flag() -> None:
    parser = build_parser()
    ns = parser.parse_args(["search", "--cwd", "/home/user/project"])
    assert ns.cwd == "/home/user/project"


def test_search_parser_accepts_since_flag() -> None:
    parser = build_parser()
    ns = parser.parse_args(["search", "--since", "2026-01-01T00:00:00Z"])
    assert ns.since == "2026-01-01T00:00:00Z"


def test_search_parser_accepts_until_flag() -> None:
    parser = build_parser()
    ns = parser.parse_args(["search", "--until", "2026-12-31T23:59:59Z"])
    assert ns.until == "2026-12-31T23:59:59Z"


def test_search_parser_all_flags_combined_with_query() -> None:
    parser = build_parser()
    ns = parser.parse_args([
        "search", "redis timeout",
        "--project", "demo",
        "--branch", "master",
        "--cwd", "/tmp/demo",
        "--since", "2026-05-01T00:00:00Z",
        "--until", "2026-05-31T23:59:59Z",
    ])
    assert ns.query == "redis timeout"
    assert ns.project == "demo"
    assert ns.branch == "master"
    assert ns.cwd == "/tmp/demo"
    assert ns.since == "2026-05-01T00:00:00Z"
    assert ns.until == "2026-05-31T23:59:59Z"


def test_search_parser_flags_default_to_none() -> None:
    parser = build_parser()
    ns = parser.parse_args(["search"])
    assert ns.project is None
    assert ns.branch is None
    assert ns.cwd is None
    assert ns.since is None
    assert ns.until is None

