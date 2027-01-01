"""Tests never call a model unless asked to.

Nine tests in test_agent3.py run the real pipeline: OpenAI's embeddings, and in one case the model that writes the
queries. They carry the `live` marker and run only with --live, so a normal run never calls the API, even on a machine
where OPENAI_API_KEY is set: the guarantee preflight/tests/conftest.py gives the preflight suite. With --live and no
key, they skip.

Every other test runs with each key Agent 3 reads removed and agent3/.env left unread, so a stray read fails here
rather than quietly calling out. OPENAI_API_KEY is the embeddings' and the query builder's, ISAACUS_API_KEY the
reranker's (off: AGENT3_RERANKER is None), and SDA_OPENROUTER_T goes too, as in the preflight suite.

Run the live tests by hand, from agent3/ with OPENAI_API_KEY set: `pytest tests --live`, or `pytest tests --live -m
live` for only those nine. They send the fixtures' queries to OpenAI, which costs a little.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag import embeddings  # noqa: E402

API_KEYS = ("OPENAI_API_KEY", "ISAACUS_API_KEY", "SDA_OPENROUTER_T")
LIVE = "live"


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", default=False,
                     help="also run the tests marked live, which call OpenAI with OPENAI_API_KEY")


def pytest_configure(config):
    config.addinivalue_line("markers", f"{LIVE}: calls OpenAI; runs only with --live")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--live"):
        return
    opt_in = pytest.mark.skip(reason="calls OpenAI; runs only with --live")
    for item in items:
        if item.get_closest_marker(LIVE):
            item.add_marker(opt_in)


@pytest.fixture(scope="session")
def no_env_file(tmp_path_factory) -> Path:
    """A .env path that doesn't exist, so load_env() without a path reads nothing."""
    return tmp_path_factory.mktemp("no_env") / "missing.env"


@pytest.fixture(autouse=True)
def no_api_keys(request, monkeypatch, no_env_file):
    if request.node.get_closest_marker(LIVE):
        return  # only reached with --live, and it needs the key
    for name in API_KEYS:
        monkeypatch.delenv(name, raising=False)
    # load_env() fills os.environ from agent3/.env; its default path goes nowhere, as test_embeddings.py does it.
    monkeypatch.setattr(embeddings.load_env, "__defaults__", (no_env_file,))
