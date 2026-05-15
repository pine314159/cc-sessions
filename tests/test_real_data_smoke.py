import os

import pytest

from ccr.config import Paths
from ccr.doctor import inspect_index
from ccr.search import search_sessions


@pytest.mark.skipif(os.getenv("CCR_REAL_DATA") != "1", reason="set CCR_REAL_DATA=1 to run")
def test_real_data_smoke() -> None:
    paths = Paths.from_home()
    report = inspect_index(paths)
    if report.status != "ready":
        pytest.skip(f"index not ready: {report.status}")

    hits = search_sessions(paths, "session")

    assert isinstance(hits, list)
