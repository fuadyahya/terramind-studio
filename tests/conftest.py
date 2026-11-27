"""Pytest isolation guard ensuring live operational SQLite DB is never mutated by tests."""
from __future__ import annotations

import os
from pathlib import Path
import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolate_asset_intelligence_db(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Route default AssetIntelligenceLibrary SQLite access to an isolated temp file during tests."""
    tmp_dir: Path = tmp_path_factory.mktemp("terramind_test_asset_db")
    os.environ["TERRAMIND_ASSET_DB_PATH"] = str(tmp_dir / "asset_intelligence_test.db")
