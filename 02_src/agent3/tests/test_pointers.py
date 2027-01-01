"""Tests for rag/pointers.py: the references Agent 3 writes instead of copying evidence.

Agent 4 imports this module rather than writing its own resolver, so the shape and the failure
are pinned here. No API key and no network.
Run: pytest tests/test_pointers.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag import pointers  # noqa: E402
from rag.pointers import DanglingPointer, resolve, unresolved  # noqa: E402

STATE = {
    "personal_data_fields": [
        {"field": "email", "source": "models/user.py", "line": 10, "category": "identifier"},
        {"field": "national_id", "source": "models/user.py", "line": 12,
         "category": "sensitive_identifier"},
    ],
    "third_party_sdks": [{"package": "mixpanel", "source": "requirements.txt", "line": 4}],
    "consent_signals": {"found": True, "searched_for": ["consent"],
                        "evidence": [{"signal": "consent", "source": "app/signup.html", "line": 7,
                                      "kind": "ui_prompt"}]},
    "answers": [
        {"question_id": "processing_basics",
         "parts": [{"part_id": "legal_basis", "status": "answered", "choice": "contract_or_law",
                    "text": ""},
                   {"part_id": "retention_period", "status": "unanswered", "choice": "", "text": ""}]},
    ],
}


def test_a_pointer_at_a_list_item_resolves_to_that_item():
    assert resolve(STATE, {"key": "personal_data_fields", "index": 1,
                           "source": "models/user.py", "line": 12})["field"] == "national_id"


def test_a_pointer_at_a_consent_line_resolves_through_the_dotted_key():
    found = resolve(STATE, {"key": "consent_signals.evidence", "index": 0,
                            "source": "app/signup.html", "line": 7})

    assert found["kind"] == "ui_prompt"


def test_a_pointer_at_an_answer_resolves_to_the_part():
    part = resolve(STATE, {"key": "answers", "index": 0, "part_id": "legal_basis"})

    assert part["choice"] == "contract_or_law"


def test_a_pointer_at_a_whole_key_resolves_to_it():
    """"no consent mechanism found" rests on consent_signals itself, not on one line of it."""
    assert resolve(STATE, {"key": "consent_signals"})["found"] is True


@pytest.mark.parametrize("pointer, why", [
    ({"key": "personal_data_fields", "index": 9}, "index past the end"),
    ({"key": "personal_data_fields", "index": 0, "source": "models/account.py", "line": 10},
     "source moved"),
    ({"key": "personal_data_fields", "index": 0, "source": "models/user.py", "line": 99},
     "line moved"),
    ({"key": "answers", "index": 0, "part_id": "purpose_of_processing"}, "no such part"),
    ({"key": "storage_hints", "index": 0}, "the key is not in this state"),
    ({"key": "consent_signals.evidence", "index": 3}, "index past the end of a dotted key"),
])
def test_a_pointer_that_does_not_resolve_raises_rather_than_returning_nothing(pointer, why):
    with pytest.raises(DanglingPointer):
        resolve(STATE, pointer)


def test_unresolved_names_every_pointer_that_does_not_land():
    good = {"key": "personal_data_fields", "index": 0, "source": "models/user.py", "line": 10}
    bad = {"key": "personal_data_fields", "index": 9}

    names = unresolved(STATE, [good, bad, {"key": "answers", "index": 4, "part_id": "x"}])

    assert len(names) == 2 and all(isinstance(name, str) for name in names)
    assert "personal_data_fields" in names[0]


def test_a_pointer_is_built_from_the_item_it_names():
    pointer = pointers.to_item("personal_data_fields", 1, STATE["personal_data_fields"][1])

    assert pointer == {"key": "personal_data_fields", "index": 1,
                       "source": "models/user.py", "line": 12}
    assert resolve(STATE, pointer)["field"] == "national_id"


def test_an_answer_pointer_is_built_from_its_place_in_answers():
    pointer = pointers.to_answer(0, "legal_basis")

    assert pointer == {"key": "answers", "index": 0, "part_id": "legal_basis"}
    assert resolve(STATE, pointer)["choice"] == "contract_or_law"
