"""Tests never call a model.

Every key that could reach one is removed for every test, so no test can spend the user's credit by accident on a
machine that has a key, and a scan's labelling fails the way it would on a machine without one. OPENAI_API_KEY is the
key interpret.py uses; SDA_OPENROUTER_T goes too, because OpenRouter is the fallback route (evaluation/openrouter_evaluation.md),
so a stray read of either must fail here rather than quietly work.
A test that needs labels gives interpret.py an offline client instead (test_interpret.py).
"""

import pytest

API_KEYS = ("OPENAI_API_KEY", "SDA_OPENROUTER_T")


@pytest.fixture(autouse=True)
def no_api_keys(monkeypatch):
    for name in API_KEYS:
        monkeypatch.delenv(name, raising=False)
