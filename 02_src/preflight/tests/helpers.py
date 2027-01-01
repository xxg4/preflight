"""Paths and helpers shared by the test files. Expected values stay in each test file, copied from EXPECTED.md."""

from pathlib import Path

import pytest

TEST_REPOS = Path(__file__).resolve().parent.parent / "test_repos"
BROKEN_SHOP = TEST_REPOS / "broken_shop"
CLEAN_SHOP = TEST_REPOS / "clean_shop"
CLEAN_SHOP_JS = TEST_REPOS / "clean_shop_js"


def write_bytes(root: Path, rel: str, data: bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def logged_paths(caplog: pytest.LogCaptureFixture, level: int) -> set[str]:
    return {r.path for r in caplog.records if r.levelno >= level and hasattr(r, "path")}
