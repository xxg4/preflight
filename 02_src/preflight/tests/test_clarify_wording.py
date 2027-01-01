"""Tests for clarify/wording.py: what the rest of Agent 2 relies on its words and lists to be.

The texts themselves are pinned where they're rendered, in test_clarify_triggers.py and test_clarify_agent.py, against
EXPECTED_QUESTIONS.md.
"""

from scanner import fields, keywords, redact

from clarify import wording


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from _strings(item)


def test_agent_2_s_own_words_never_trip_its_redaction_check():
    """generate_questions fails any question whose text redact() would still change, so a word of ours that redact()
    mistook for a secret would fail every question built from it."""
    words = [text for name, value in vars(wording).items() if not name.startswith("_") for text in _strings(value)]

    assert len(words) > 50  # the module holds the wording, so this test reads something
    assert [text for text in words if redact.redact(text) != text] == []


def test_every_national_id_and_iqama_name_is_one_fields_py_reports_at_high_confidence():
    """A name fields.py doesn't report can never reach the question through a column."""
    names = wording.NATIONAL_ID_TERMS + wording.IQAMA_TERMS
    assert names
    model = "from app import db\n\n\nclass Person(db.Model):\n" + "".join(
        f"    {name} = db.Column(db.String(10))\n" for name in names)

    found = fields.find_personal_data_fields({"models/person.py": model})

    assert [(item["field"], item["confidence"]) for item in found] == [(name, "high") for name in names]


def test_every_package_given_a_provider_is_a_cloud_storage_sdk_agent_1_reports():
    """A misspelt package never matches the SDK Agent 1 reports, and a misspelt provider never matches the one
    storage.region_facts resolves, so either would leave a vendor unanchored for ever."""
    region_providers = {*keywords.LIVE_SAUDI_REGIONS, *keywords.ANNOUNCED_SAUDI_REGIONS}

    assert wording.PACKAGE_PROVIDERS
    for package, provider in wording.PACKAGE_PROVIDERS.items():
        assert keywords.PACKAGE_PURPOSES[package] == "cloud_storage", package
        assert provider in region_providers, provider


def test_no_option_set_offers_the_same_value_twice():
    """process_answers records a choice by its value, so two options with one value couldn't be told apart."""
    assert wording.OPTIONS
    for name, options in wording.OPTIONS.items():
        values = [value for value, _, _ in options]
        assert len(values) == len(set(values)), name
