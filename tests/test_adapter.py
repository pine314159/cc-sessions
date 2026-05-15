from pathlib import Path

import pytest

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


def test_parse_transcript_skips_bad_json_lines(tmp_path) -> None:
    path = tmp_path / "bad.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '{"type": "user", "sessionId": "sess-2", "cwd": "/tmp/myproj", "gitBranch": "main", "timestamp": "2026-05-10T10:00:00Z", "message": {"role": "user", "content": "good line"}}\n'
        "NOT VALID JSON\n"
        '{"type": "assistant", "sessionId": "sess-2", "cwd": "/tmp/myproj", "gitBranch": "main", "timestamp": "2026-05-10T10:00:01Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "reply"}]}}\n',
        encoding="utf-8",
    )

    parsed = parse_transcript(path)

    assert len(parsed.warnings) == 1
    assert "bad json" in parsed.warnings[0]
    assert len(parsed.messages) == 2


def test_parse_transcript_project_slug_from_cwd(tmp_path) -> None:
    source = write_jsonl(
        tmp_path / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-3",
                "cwd": "/home/user/my-project",
                "gitBranch": "dev",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "hello"},
            }
        ],
    )

    parsed = parse_transcript(source)

    assert parsed.project_slug == "my-project"
    assert parsed.cwd == "/home/user/my-project"
    assert parsed.git_branch == "dev"


def test_parse_transcript_project_slug_fallback_to_source_parent(tmp_path) -> None:
    # No cwd in any record; slug should come from source_file parent directory name
    proj_dir = tmp_path / "fallback-project"
    proj_dir.mkdir()
    source = write_jsonl(
        proj_dir / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-4",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "hello"},
            }
        ],
    )

    parsed = parse_transcript(source)

    assert parsed.project_slug == "fallback-project"


def test_parse_transcript_summary_is_truncated_to_200(tmp_path) -> None:
    source = write_jsonl(
        tmp_path / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-5",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "A" * 100},
            },
            {
                "type": "user",
                "sessionId": "sess-5",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:01Z",
                "message": {"role": "user", "content": "B" * 100},
            },
            {
                "type": "user",
                "sessionId": "sess-5",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:02Z",
                "message": {"role": "user", "content": "C" * 100},
            },
            {
                "type": "assistant",
                "sessionId": "sess-5",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:03Z",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "D" * 100}],
                },
            },
            {
                "type": "assistant",
                "sessionId": "sess-5",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:04Z",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "E" * 100}],
                },
            },
        ],
    )

    parsed = parse_transcript(source)

    assert len(parsed.summary) <= 200


def test_parse_transcript_skips_noise_record_types(tmp_path) -> None:
    # attachment, permission-mode, last-prompt should not produce visible messages
    source = write_jsonl(
        tmp_path / "session.jsonl",
        [
            {"type": "last-prompt", "sessionId": "sess-6"},
            {"type": "permission-mode", "permissionMode": "auto", "sessionId": "sess-6"},
            {"type": "attachment", "attachment": {"type": "hook_success"}, "sessionId": "sess-6"},
            {
                "type": "user",
                "sessionId": "sess-6",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "real message"},
            },
        ],
    )

    parsed = parse_transcript(source)

    assert len(parsed.messages) == 1
    assert parsed.messages[0].content == "real message"


def test_parse_transcript_started_at_and_last_active_at(tmp_path) -> None:
    source = write_jsonl(
        tmp_path / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-7",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "first"},
            },
            {
                "type": "assistant",
                "sessionId": "sess-7",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:01:00Z",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "last"}],
                },
            },
        ],
    )

    parsed = parse_transcript(source)

    assert parsed.started_at == "2026-05-10T10:00:00Z"
    assert parsed.last_active_at == "2026-05-10T10:01:00Z"


def test_parse_transcript_assistant_skips_non_text_blocks(tmp_path) -> None:
    # tool_use blocks should not appear in visible messages
    source = write_jsonl(
        tmp_path / "session.jsonl",
        [
            {
                "type": "assistant",
                "sessionId": "sess-8",
                "cwd": "/tmp/proj",
                "gitBranch": "main",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}},
                        {"type": "text", "text": "running ls"},
                    ],
                },
            }
        ],
    )

    parsed = parse_transcript(source)

    # No sessionId => incompatible, but messages still extracted
    assert len(parsed.messages) == 1
    assert parsed.messages[0].content == "running ls"


def test_parsed_session_exposes_all_required_fields(tmp_path) -> None:
    source = write_jsonl(
        tmp_path / "session.jsonl",
        [
            {
                "type": "user",
                "sessionId": "sess-9",
                "cwd": "/tmp/proj",
                "gitBranch": "feat",
                "timestamp": "2026-05-10T10:00:00Z",
                "message": {"role": "user", "content": "first message"},
            }
        ],
    )

    parsed = parse_transcript(source)

    # Check all required fields are accessible
    assert parsed.session_id == "sess-9"
    assert parsed.cwd == "/tmp/proj"
    assert parsed.git_branch == "feat"
    assert parsed.project_slug == "proj"
    assert parsed.source_file == str(source)
    assert parsed.started_at == "2026-05-10T10:00:00Z"
    assert parsed.last_active_at == "2026-05-10T10:00:00Z"
    assert parsed.title == "first message"
    assert parsed.first_user_prompt == "first message"
    assert isinstance(parsed.messages, list)
    assert isinstance(parsed.warnings, list)
    assert parsed.incompatible_reason is None
    assert parsed.is_incompatible is False
