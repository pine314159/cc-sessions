from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    source_root: Path
    cache_dir: Path
    index_db: Path
    temp_db: Path
    lock_file: Path
    meta_file: Path

    @classmethod
    def from_home(cls, home: Path | None = None) -> "Paths":
        home = home or Path.home()
        cache_dir = home / ".cache" / "ccr"
        return cls(
            source_root=home / ".claude" / "projects",
            cache_dir=cache_dir,
            index_db=cache_dir / "index.db",
            temp_db=cache_dir / "index.db.tmp",
            lock_file=cache_dir / "index.lock",
            meta_file=cache_dir / "index.meta.json",
        )
