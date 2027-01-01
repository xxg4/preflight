"""conftest.py's guarantee: a test that isn't marked live holds no key and reads no .env, so it can't call a model."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag import embeddings  # noqa: E402

KEYS = ("OPENAI_API_KEY", "ISAACUS_API_KEY", "SDA_OPENROUTER_T")


def test_a_test_that_is_not_live_holds_no_key():
    embeddings.load_env()  # agent3/.env, where a key could otherwise come from
    assert [name for name in KEYS if os.environ.get(name)] == []
