"""Pytest isolation guard ensuring live operational SQLite DB is never mutated by tests."""
from __future__ import annotations

import os
from pathlib import Path
import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolate_operational_databases(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Route default operational & asset SQLite access to isolated temp files during tests."""
    tmp_dir: Path = tmp_path_factory.mktemp("terramind_test_dbs")
    os.environ["TERRAMIND_DB_PATH"] = str(tmp_dir / "terramind_test.db")
    os.environ["TERRAMIND_ASSET_DB_PATH"] = str(tmp_dir / "asset_intelligence_test.db")
