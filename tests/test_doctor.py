"""Tests for ccr.doctor.inspect_index – written before implementation (TDD)."""

import json
import sqlite3

import pytest

from ccr.doctor import inspect_index
from ccr.models import HealthReport
from tests.helpers import make_paths, write_jsonl


# ---------------------------------------------------------------------------
# helper
# ---------------------------------------------------------------------------


def _build_real_index(paths):
    """Build a minimal but real index so doctor can inspect it."""
    from ccr.indexer import build_index

    write_jsonl(
        paths.source_root / "demo" / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-1",
                "cwd": "/tmp/demo",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "hello"},
            }
        ],
    )
    build_index(paths)


# ---------------------------------------------------------------------------
# 1. missing index → status "missing"
# ---------------------------------------------------------------------------


def test_missing_index_returns_missing_status(tmp_path):
    paths = make_paths(tmp_path)
    # Do NOT build any index – cache_dir doesn't even exist yet
    report = inspect_index(paths)

    assert isinstance(report, HealthReport)
    assert report.status == "missing"
    assert any("ccr index" in issue for issue in report.issues)


# ---------------------------------------------------------------------------
# 2. ready index → status "ready" + schema_version in meta
# ---------------------------------------------------------------------------


def test_ready_index_returns_ready_status(tmp_path):
    paths = make_paths(tmp_path)
    _build_real_index(paths)

    report = inspect_index(paths)

    assert report.status == "ready"
    assert "schema_version" in report.meta
    assert report.meta["schema_version"] == "1"
    assert report.issues == []


# ---------------------------------------------------------------------------
# 3. dependencies map present (fzf / claude / open / pbcopy)
# ---------------------------------------------------------------------------


def test_dependencies_map_has_required_keys(tmp_path):
    paths = make_paths(tmp_path)
    _build_real_index(paths)

    report = inspect_index(paths)

    for dep in ("fzf", "claude", "open", "pbcopy"):
        assert dep in report.dependencies, f"missing dep: {dep}"
    # values must be booleans
    for dep, present in report.dependencies.items():
        assert isinstance(present, bool), f"dep {dep!r} value is not bool"


# ---------------------------------------------------------------------------
# 4. corrupt SQLite → status "corrupt"
# ---------------------------------------------------------------------------


def test_corrupt_sqlite_returns_corrupt_status(tmp_path):
    paths = make_paths(tmp_path)
    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    # Write garbage bytes as the DB file
    paths.index_db.write_bytes(b"not a sqlite database at all")
    # Write a valid meta file so the doctor doesn't stop at "missing"
    meta = {"schema_version": 1, "built_at": "2026-05-10T00:00:00Z",
            "source_root": "/tmp", "warning_count": 0, "incompatible_files": []}
    paths.meta_file.write_text(json.dumps(meta), encoding="utf-8")

    report = inspect_index(paths)

    assert report.status == "corrupt"
    assert any("delete cache" in issue or "rebuild" in issue for issue in report.issues)


# ---------------------------------------------------------------------------
# 5. lock file present → explicit warning
# ---------------------------------------------------------------------------


def test_lock_file_produces_warning(tmp_path):
    paths = make_paths(tmp_path)
    _build_real_index(paths)
    # Plant a stale lock file after the build
    paths.lock_file.write_text(json.dumps({"pid": 99999, "started_at": "x"}), encoding="utf-8")

    report = inspect_index(paths)

    assert any("lock" in w.lower() for w in report.warnings), (
        f"expected lock warning, got warnings={report.warnings}"
    )


# ---------------------------------------------------------------------------
# 6. meta warning_count > 0 → explicit warning
# ---------------------------------------------------------------------------


def test_meta_warning_count_produces_warning(tmp_path):
    paths = make_paths(tmp_path)
    _build_real_index(paths)
    # Patch the meta to inject a non-zero warning_count
    meta = json.loads(paths.meta_file.read_text())
    meta["warning_count"] = 3
    paths.meta_file.write_text(json.dumps(meta), encoding="utf-8")

    report = inspect_index(paths)

    assert any("warning" in w.lower() for w in report.warnings), (
        f"expected warning_count warning, got warnings={report.warnings}"
    )


# ---------------------------------------------------------------------------
# 7. meta incompatible_files non-empty → explicit warning
# ---------------------------------------------------------------------------


def test_meta_incompatible_files_produces_warning(tmp_path):
    paths = make_paths(tmp_path)
    _build_real_index(paths)
    meta = json.loads(paths.meta_file.read_text())
    meta["incompatible_files"] = ["/some/bad/session.jsonl"]
    paths.meta_file.write_text(json.dumps(meta), encoding="utf-8")

    report = inspect_index(paths)

    assert any("incompatible" in w.lower() for w in report.warnings), (
        f"expected incompatible warning, got warnings={report.warnings}"
    )


# ---------------------------------------------------------------------------
# 8. CLI `ccr doctor` prints status line + issues + warnings
# ---------------------------------------------------------------------------


def test_cli_doctor_prints_status(tmp_path, monkeypatch, capsys):
    from ccr.cli import main

    paths = make_paths(tmp_path)
    _build_real_index(paths)

    # Monkeypatch Paths.from_home so CLI uses our tmp paths
    monkeypatch.setattr("ccr.cli.Paths", type("FakePaths", (), {"from_home": staticmethod(lambda: paths)}))

    rc = main(["doctor"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "status: ready" in out.lower()


def test_cli_doctor_missing_prints_issue(tmp_path, monkeypatch, capsys):
    from ccr.cli import main

    paths = make_paths(tmp_path)
    monkeypatch.setattr("ccr.cli.Paths", type("FakePaths", (), {"from_home": staticmethod(lambda: paths)}))

    rc = main(["doctor"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "status: missing" in out.lower()
    assert "issue:" in out.lower()


def test_cli_doctor_with_warnings_and_issues(tmp_path, monkeypatch, capsys):
    from ccr.cli import main

    paths = make_paths(tmp_path)
    _build_real_index(paths)
    # Inject warning_count and lock file
    meta = json.loads(paths.meta_file.read_text())
    meta["warning_count"] = 2
    paths.meta_file.write_text(json.dumps(meta), encoding="utf-8")
    paths.lock_file.write_text("{}", encoding="utf-8")

    monkeypatch.setattr("ccr.cli.Paths", type("FakePaths", (), {"from_home": staticmethod(lambda: paths)}))

    rc = main(["doctor"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "warning:" in out.lower()
