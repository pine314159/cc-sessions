"""Health-check logic for `ccr doctor`.

`inspect_index(paths)` is the single public entry point.  It returns a
HealthReport covering:

  - missing index  → status "missing"
  - corrupt SQLite → status "corrupt"
  - ready index    → status "ready"
  - lock-file, warning_count, incompatible_files → entries in warnings list
  - external tool availability (fzf, claude, open, pbcopy) → dependencies map
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from typing import TYPE_CHECKING

from ccr.models import HealthReport

if TYPE_CHECKING:
    from ccr.config import Paths

# External CLI tools whose availability is reported in the dependencies map.
_DEPS = ("fzf", "claude", "open", "pbcopy")


def _check_dependencies() -> dict[str, bool]:
    return {dep: shutil.which(dep) is not None for dep in _DEPS}


def _sqlite_readable(db_path) -> bool:
    """Return True iff the file is a valid, readable SQLite database.

    Uses ``SELECT * FROM sqlite_master`` rather than ``SELECT 1`` because
    ``SELECT 1`` is a constant expression that some SQLite versions evaluate
    without touching the database file header, causing corrupt databases to
    appear readable.  Querying ``sqlite_master`` always reads the root page
    and reliably triggers the "file is not a database" error.
    """
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
            conn.execute("SELECT * FROM sqlite_master").fetchall()
        return True
    except (sqlite3.DatabaseError, sqlite3.OperationalError):
        return False


def inspect_index(paths: "Paths") -> HealthReport:
    """Inspect the CCR cache and return a HealthReport.

    Status values
    -------------
    "missing"  – index_db or meta_file does not exist (user must run ``ccr index``)
    "corrupt"  – index_db exists but is not a valid SQLite database
    "ready"    – index_db exists and is readable

    Side-effect free: read-only, no writes.
    """
    issues: list[str] = []
    warnings: list[str] = []
    meta_out: dict[str, str] = {}
    dependencies = _check_dependencies()

    # ------------------------------------------------------------------ #
    # 1. Missing index                                                     #
    # ------------------------------------------------------------------ #
    if not paths.index_db.exists() or not paths.meta_file.exists():
        issues.append("run ccr index first")
        return HealthReport(
            status="missing",
            issues=issues,
            warnings=warnings,
            dependencies=dependencies,
            meta=meta_out,
        )

    # ------------------------------------------------------------------ #
    # 2. Corrupt SQLite                                                    #
    # ------------------------------------------------------------------ #
    if not _sqlite_readable(paths.index_db):
        issues.append("delete cache and rebuild index")
        return HealthReport(
            status="corrupt",
            issues=issues,
            warnings=warnings,
            dependencies=dependencies,
            meta=meta_out,
        )

    # ------------------------------------------------------------------ #
    # 3. Read meta                                                         #
    # ------------------------------------------------------------------ #
    try:
        meta = json.loads(paths.meta_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        issues.append("meta file unreadable – delete cache and rebuild index")
        return HealthReport(
            status="corrupt",
            issues=issues,
            warnings=warnings,
            dependencies=dependencies,
            meta=meta_out,
        )

    # Expose schema_version as a string so callers can treat meta as Dict[str, str].
    meta_out["schema_version"] = str(meta.get("schema_version", ""))

    # ------------------------------------------------------------------ #
    # 4. Optional warnings                                                 #
    # ------------------------------------------------------------------ #
    if paths.lock_file.exists():
        warnings.append("lock file present – another indexer may be running")

    warning_count = meta.get("warning_count", 0)
    if isinstance(warning_count, int) and warning_count > 0:
        warnings.append(f"{warning_count} warning(s) recorded during last index build")

    incompatible_files = meta.get("incompatible_files", [])
    if isinstance(incompatible_files, list) and incompatible_files:
        warnings.append(
            f"{len(incompatible_files)} incompatible file(s) skipped during last index build"
        )

    return HealthReport(
        status="ready",
        issues=issues,
        warnings=warnings,
        dependencies=dependencies,
        meta=meta_out,
    )
