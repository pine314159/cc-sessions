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

    def _always_raise(_path):
        raise RuntimeError("boom")

    monkeypatch.setattr("ccr.indexer.parse_transcript", _always_raise)

    try:
        build_index(paths)
    except RuntimeError:
        pass

    assert paths.index_db.read_bytes() == before



def test_build_index_rebuild_keeps_old_snapshot_on_failure(tmp_path, monkeypatch) -> None:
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
    before_db = paths.index_db.read_bytes()
    before_meta = paths.meta_file.read_text(encoding="utf-8")

    def _always_raise(_path):
        raise RuntimeError("boom")

    monkeypatch.setattr("ccr.indexer.parse_transcript", _always_raise)

    try:
        build_index(paths, rebuild=True)
    except RuntimeError:
        pass

    assert paths.index_db.read_bytes() == before_db
    assert paths.meta_file.read_text(encoding="utf-8") == before_meta



def test_build_index_skips_subagent_transcripts_with_duplicate_session_ids(tmp_path) -> None:
    paths = make_paths(tmp_path)
    write_jsonl(
        paths.source_root / "demo" / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-1",
                "cwd": "/tmp/demo",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "top level"},
            }
        ],
    )
    write_jsonl(
        paths.source_root / "demo" / "session" / "subagents" / "agent-1.jsonl",
        [
            {
                "type": "assistant",
                "sessionId": "sess-1",
                "cwd": "/tmp/demo",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:01Z",
                "message": {"role": "assistant", "content": [{"type": "text", "text": "subagent"}]},
            }
        ],
    )

    report = build_index(paths)

    assert report.indexed_sessions == 1
    with sqlite3.connect(paths.index_db) as conn:
        rows = conn.execute("select session_id, source_file from sessions").fetchall()
    assert rows == [("sess-1", str(paths.source_root / "demo" / "session.jsonl"))]
