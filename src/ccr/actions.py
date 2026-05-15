import re
import subprocess
from pathlib import Path

_SESSION_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def validate_session_id(session_id: str) -> str:
    if not _SESSION_ID_RE.fullmatch(session_id):
        raise ValueError("invalid session id")
    return session_id


def resume_session(session_id: str) -> None:
    subprocess.run(["claude", "-r", validate_session_id(session_id)], check=True)


def open_source_file(source_file: str | Path, *, source_root: str | Path) -> None:
    resolved = Path(source_file).resolve()
    root = Path(source_root).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("outside source root") from exc
    subprocess.run(["open", str(resolved)], check=True)


def copy_session_id(session_id: str) -> None:
    subprocess.run(["pbcopy"], input=validate_session_id(session_id), text=True, check=True)
