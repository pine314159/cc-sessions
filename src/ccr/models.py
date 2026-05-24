from dataclasses import dataclass, field


@dataclass(frozen=True)
class VisibleMessage:
    role: str
    content: str
    timestamp: str
    ordinal: int


@dataclass(frozen=True)
class ParsedSession:
    session_id: str | None
    cwd: str | None
    git_branch: str | None
    project_slug: str
    source_file: str
    started_at: str | None
    last_active_at: str | None
    title: str
    summary: str
    first_user_prompt: str
    messages: list[VisibleMessage]
    warnings: list[str] = field(default_factory=list)
    incompatible_reason: str | None = None

    @property
    def is_incompatible(self) -> bool:
        return self.incompatible_reason is not None


@dataclass(frozen=True)
class BuildReport:
    indexed_sessions: int
    indexed_messages: int
    warning_count: int
    incompatible_files: list[str]


@dataclass(frozen=True)
class SearchHit:
    session_id: str
    title: str
    project_slug: str
    git_branch: str | None
    last_active_at: str
    why_matched: str
    snippet: str
    source_file: str
    first_user_prompt: str | None = None


@dataclass(frozen=True)
class HealthReport:
    status: str
    issues: list[str]
    warnings: list[str]
    dependencies: dict[str, bool]
    meta: dict[str, str]
