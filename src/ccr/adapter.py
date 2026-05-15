import json
from pathlib import Path

from ccr.models import ParsedSession, VisibleMessage

# Record types that carry no visible user-facing text
_NOISE_TYPES = frozenset({
    "last-prompt",
    "permission-mode",
    "attachment",
    "file-history-snapshot",
    "queue-operation",
    "system",
})


def _extract_visible_text(content: object) -> str:
    """Return visible text from a message content field.

    - str content: return stripped text directly.
    - list content: join only blocks with type="text", skipping thinking/tool_use/etc.
    """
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


def _is_noise_text(text: str) -> bool:
    """Return True if the extracted text is tool noise rather than real conversation."""
    if not text:
        return True
    # bash I/O injected as user message
    if text.startswith("<bash-") or text.startswith("<local-command") or text.startswith("<command-message"):
        return True
    return False


def parse_transcript(source_file: Path) -> ParsedSession:
    """Parse a Claude Code JSONL transcript into a normalised ParsedSession.

    - Skips bad JSON lines but records a warning for each.
    - Skips noise record types (last-prompt, permission-mode, attachment, …).
    - For assistant records, only text blocks become visible text.
    - Marks sessions with missing sessionId as incompatible.
    - Derives project_slug from cwd basename when available, else from
      source_file parent directory name.
    - summary = first 3 user messages + first 2 assistant messages, joined
      and truncated to 200 chars.
    """
    session_id: str | None = None
    cwd: str | None = None
    git_branch: str | None = None
    messages: list[VisibleMessage] = []
    warnings: list[str] = []

    raw_text = source_file.read_text(encoding="utf-8")
    for lineno, raw_line in enumerate(raw_text.splitlines(), start=1):
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            record = json.loads(raw_line)
        except json.JSONDecodeError:
            warnings.append(f"bad json at line {lineno}")
            continue

        # Harvest metadata from every record (use first non-None value)
        if session_id is None:
            session_id = record.get("sessionId") or None
        if cwd is None:
            cwd = record.get("cwd") or None
        if git_branch is None:
            git_branch = record.get("gitBranch") or None

        record_type = str(record.get("type", ""))

        # Skip noise record types entirely
        if record_type in _NOISE_TYPES:
            continue

        # Only user / assistant records can produce visible messages
        if record_type not in {"user", "assistant"}:
            continue

        message = record.get("message")
        if not isinstance(message, dict):
            continue

        content = message.get("content")
        text = _extract_visible_text(content)

        if _is_noise_text(text):
            continue

        messages.append(
            VisibleMessage(
                role=record_type,
                content=text,
                timestamp=str(record.get("timestamp", "")),
                ordinal=len(messages) + 1,
            )
        )

    # Derive project_slug
    project_slug: str
    if cwd:
        project_slug = Path(cwd).name
    else:
        project_slug = source_file.parent.name

    # summary: first 3 user + first 2 assistant messages, truncated to 200 chars
    user_messages = [m.content for m in messages if m.role == "user"]
    assistant_messages = [m.content for m in messages if m.role == "assistant"]
    first_user_prompt = user_messages[0] if user_messages else ""
    summary_parts = user_messages[:3] + assistant_messages[:2]
    summary = " | ".join(summary_parts)[:200]

    incompatible_reason: str | None = None if session_id else "missing sessionId"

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
