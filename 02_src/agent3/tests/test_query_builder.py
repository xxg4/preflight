"""Tests for rag/query_builder.py: the rule-based builder, the LLM builder and the toggle.

The LLM builder is tested against a fake chat reply, so no API key is needed and nothing is
called. Run: pytest tests/test_query_builder.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag import embeddings, query_builder  # noqa: E402
from rag.findings import Finding, findings_from_files  # noqa: E402
from rag.config import QUERY_BUILDER_PROVIDER  # noqa: E402
from rag.query_builder import (  # noqa: E402
    DEFAULT_QUERY,
    TEMPLATES,
    endpoint,
    MAX_QUERIES_PER_FINDING,
    OpenAIQueryBuilder,
    RuleBasedQueryBuilder,
    build_queries,
    get_builder,
    order_topics,
    parse_queries,
)

KEY_ENV = endpoint(QUERY_BUILDER_PROVIDER)[1]      # the key the configured provider needs

FIXTURES = ROOT / "tests" / "fixtures"
APPROVED = FIXTURES / "preflight_clean_repo.json"
AGENT1, AGENT2 = FIXTURES / "agent1_example.json", FIXTURES / "agent2_example.json"

ALL_FINDINGS = findings_from_files(APPROVED) + findings_from_files(AGENT1, AGENT2)


@pytest.fixture(autouse=True)
def no_env(monkeypatch, tmp_path):
    """No .env, no stray environment, no builder kept from another test."""
    monkeypatch.setattr(query_builder.os, "environ", {})
    monkeypatch.setattr(embeddings.load_env, "__defaults__", (tmp_path / "missing.env",))
    monkeypatch.setattr(query_builder, "_BUILDERS", {})


def fake_chat(monkeypatch, reply: str, usage: dict | None = None) -> list[dict]:
    """Answer every chat call with reply; returns the list of request bodies that were sent."""
    sent = []

    def post(url, body, key):
        sent.append(body)
        return {"choices": [{"message": {"content": reply}}], "usage": usage or {}}

    monkeypatch.setattr(query_builder, "post_json", post)
    return sent


# --------------------------------------------------------------------------
# The rule-based builder
# --------------------------------------------------------------------------

@pytest.mark.parametrize("finding", ALL_FINDINGS, ids=lambda f: f.finding_ref)
def test_every_finding_gets_one_to_three_queries(finding):
    queries = build_queries(finding, RuleBasedQueryBuilder())
    assert 1 <= len(queries) <= MAX_QUERIES_PER_FINDING
    assert all(isinstance(q, str) and q.strip() for q in queries)
    assert len(set(queries)) == len(queries)


@pytest.mark.parametrize("finding", ALL_FINDINGS, ids=lambda f: f.finding_ref)
def test_no_query_ever_names_an_article(finding):
    for query in build_queries(finding, RuleBasedQueryBuilder()):
        assert not query_builder.ARTICLE.search(query), query


def test_the_templates_match_the_topics():
    queries = {f.finding_ref: build_queries(f, RuleBasedQueryBuilder())
               for f in findings_from_files(AGENT1, AGENT2)}
    assert queries["national_id at models/user.py:14"][0] == \
        TEMPLATES["sensitive_identifier"]
    assert queries["AWS_REGION=eu-west-1 at .env.example:3"] == \
        ["transfer of personal data outside the Kingdom risk assessment"]
    assert queries["founder answer q2 (retention_period)"] == \
        ["retention period and destruction of personal data no longer necessary"]


def test_a_settled_transfer_question_drops_the_transfer_query():
    vendor = next(f for f in findings_from_files(APPROVED) if f.kind == "third_party_sdk")
    assert not any("outside the Kingdom" in q for q in build_queries(vendor, RuleBasedQueryBuilder()))


def test_the_most_specific_topic_comes_first():
    assert order_topics(["identifier", "cross_border", "consent"]) == \
        ["cross_border", "consent", "identifier"]
    assert order_topics(["made_up", "consent"]) == ["consent", "made_up"]


def test_an_unknown_topic_still_searches_for_something():
    finding = Finding("x at a.py:1", "personal_data_field", "brand_new_category")
    assert build_queries(finding, RuleBasedQueryBuilder()) == [DEFAULT_QUERY]


def test_the_rules_need_no_key_and_give_the_same_answer_twice():
    finding = ALL_FINDINGS[0]
    builder = RuleBasedQueryBuilder()
    assert builder.build(finding) == builder.build(finding.as_dict())


# --------------------------------------------------------------------------
# The LLM builder
# --------------------------------------------------------------------------

def test_the_llm_builder_sends_the_evidence_and_keeps_the_queries(monkeypatch, tmp_path):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    sent = fake_chat(monkeypatch, json.dumps({"queries": [
        "processing of a national identity number without the consent of the data subject",
        "transfer of personal data to a processor outside the Kingdom"]}))
    finding = next(f for f in findings_from_files(AGENT1, AGENT2) if f.kind == "personal_data_field")
    queries = OpenAIQueryBuilder(cache_path=tmp_path / "cache.json").build(finding)
    assert queries == ["processing of a national identity number without the consent of the data subject",
                       "transfer of personal data to a processor outside the Kingdom"]
    prompt = sent[0]["messages"][1]["content"]
    assert "national_id at models/user.py:14" in prompt and "db.Column" in prompt
    assert "We don't ask for consent" in prompt            # the founder's answer is in the prompt
    assert "article" in sent[0]["messages"][0]["content"].lower()   # the system prompt forbids them


def test_the_llm_answer_is_cached_and_reused(monkeypatch, tmp_path):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    sent = fake_chat(monkeypatch, json.dumps({"queries": ["one query"]}), {"prompt_tokens": 400,
                                                                          "completion_tokens": 20})
    finding, cache = ALL_FINDINGS[0], tmp_path / "cache.json"
    assert OpenAIQueryBuilder(cache_path=cache).build(finding) == ["one query"]
    assert OpenAIQueryBuilder(cache_path=cache).build(finding) == ["one query"]
    assert len(sent) == 1                                   # the second call came from the cache
    entry = next(iter(json.loads(cache.read_text(encoding="utf-8")).values()))
    assert entry["finding_ref"] == finding.finding_ref and entry["cost_usd"] > 0


def test_a_changed_finding_is_not_served_from_the_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    sent = fake_chat(monkeypatch, json.dumps({"queries": ["one query"]}))
    builder = OpenAIQueryBuilder(cache_path=tmp_path / "cache.json")
    finding = Finding("x at a.py:1", "personal_data_field", "identifier")
    builder.build(finding)
    finding.answers.append({"id": "q9", "question": "how long?", "answer": "forever", "topic": "retention_period"})
    builder.build(finding)
    assert len(sent) == 2


@pytest.mark.parametrize("reply, expected", [
    ('{"queries": ["a", "b"]}', ["a", "b"]),
    ('```json\n{"queries": ["a"]}\n```', ["a"]),
    ('Here you go:\n{"queries": ["a"]}\nhope that helps', ["a"]),
    ('{"queries": "just one"}', ["just one"]),
    ('{"queries": ["a", "a", " a ", "b", "c", "d"]}', ["a", "b", "c"]),
])
def test_the_reply_is_read_in_the_shapes_a_model_writes(reply, expected):
    assert parse_queries(reply) == expected


def test_queries_that_name_an_article_are_dropped():
    with pytest.warns(UserWarning, match="named an article"):
        kept = parse_queries('{"queries": ["Article 5 consent", "processing without consent", '
                             '"see articles (29) and (30)"]}')
    assert kept == ["processing without consent"]


def test_the_rules_take_over_when_every_query_named_an_article(monkeypatch, tmp_path):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    fake_chat(monkeypatch, json.dumps({"queries": ["Article 5 of the Law"]}))
    finding = next(f for f in ALL_FINDINGS if f.topic == "cross_border")
    with pytest.warns(UserWarning):
        queries = OpenAIQueryBuilder(cache_path=tmp_path / "cache.json").build(finding)
    assert queries == RuleBasedQueryBuilder().build(finding)


@pytest.mark.parametrize("broken", ['not json at all', '{"queries": }', '{"other": ["a"]}', ''])
def test_a_malformed_reply_falls_back_to_the_rules(monkeypatch, tmp_path, broken):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    fake_chat(monkeypatch, broken)
    finding = ALL_FINDINGS[0]
    with pytest.warns(UserWarning, match="using the rules instead"):
        assert OpenAIQueryBuilder(cache_path=tmp_path / "cache.json").build(finding) == \
            RuleBasedQueryBuilder().build(finding)


def test_an_api_error_falls_back_to_the_rules(monkeypatch, tmp_path):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})

    def fail(url, body, key):
        raise embeddings.EmbeddingError("HTTP 429: project_spend_limit_exceeded")

    monkeypatch.setattr(query_builder, "post_json", fail)
    finding = ALL_FINDINGS[0]
    with pytest.warns(UserWarning, match="spend_limit|using the rules"):
        assert OpenAIQueryBuilder(cache_path=tmp_path / "cache.json").build(finding) == \
            RuleBasedQueryBuilder().build(finding)


def test_a_missing_key_falls_back_to_the_rules(monkeypatch, tmp_path):
    finding = ALL_FINDINGS[0]
    with pytest.warns(UserWarning, match=KEY_ENV):
        assert OpenAIQueryBuilder(cache_path=tmp_path / "cache.json").build(finding) == \
            RuleBasedQueryBuilder().build(finding)


# --------------------------------------------------------------------------
# The toggle, and what retrieval is allowed to import
# --------------------------------------------------------------------------

def test_endpoint_knows_each_provider():
    assert query_builder.endpoint("openai") == ("https://api.openai.com/v1/chat/completions",
                                                "OPENAI_API_KEY")
    with pytest.raises(ValueError, match="unknown chat provider"):
        query_builder.endpoint("somewhere-else")


@pytest.mark.parametrize("provider, key_env, model, field", [
    ("openai", "OPENAI_API_KEY", "gpt-5.4-mini", "max_completion_tokens"),  # OpenAI refuses max_tokens
])
def test_the_reply_is_capped_with_the_field_that_provider_accepts(monkeypatch, tmp_path, provider,
                                                                  key_env, model, field):
    monkeypatch.setattr(query_builder.os, "environ", {key_env: "k"})
    sent = fake_chat(monkeypatch, json.dumps({"queries": ["a query"]}))
    OpenAIQueryBuilder(model, tmp_path / "c.json", provider=provider,
                       max_tokens=1234).build(ALL_FINDINGS[0])
    assert sent[0][field] == 1234 and "messages" in sent[0]


@pytest.mark.parametrize("model, provider, message", [
    ("openai/gpt-5.4-mini", "openai", "is an OpenRouter id"),
    ("gpt-5.4-mini", "openrouter", "no vendor prefix"),
])
def test_a_model_id_from_the_wrong_provider_is_refused(model, provider, message):
    # Posting one provider's id to the other returns HTTP 400, which the fallback would hide.
    with pytest.raises(ValueError, match=message):
        OpenAIQueryBuilder(model, provider=provider)


def test_a_reply_that_is_all_reasoning_and_no_text_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})

    def post(url, body, key):
        return {"choices": [{"message": {"content": ""}, "finish_reason": "length"}], "usage": {}}

    monkeypatch.setattr(query_builder, "post_json", post)
    with pytest.warns(UserWarning, match="reasoning|using the rules"):
        assert OpenAIQueryBuilder(cache_path=tmp_path / "c.json").build(ALL_FINDINGS[0]) == \
            RuleBasedQueryBuilder().build(ALL_FINDINGS[0])


def test_the_cost_the_provider_reports_is_the_one_recorded(monkeypatch, tmp_path):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    fake_chat(monkeypatch, json.dumps({"queries": ["a query"]}),
              {"prompt_tokens": 300, "completion_tokens": 50, "cost": 0.000925})
    cache = tmp_path / "c.json"
    OpenAIQueryBuilder(cache_path=cache).build(ALL_FINDINGS[0])
    entry = next(iter(json.loads(cache.read_text(encoding="utf-8")).values()))
    assert entry["cost_usd"] == 0.000925 and entry["provider"] == QUERY_BUILDER_PROVIDER


def test_the_default_builder_is_the_rule_based_one(monkeypatch):
    monkeypatch.setattr(query_builder, "USE_LLM_QUERY_REWRITE", False)
    assert isinstance(get_builder(), RuleBasedQueryBuilder)


def test_the_config_setting_turns_the_llm_builder_on(monkeypatch):
    monkeypatch.setattr(query_builder, "USE_LLM_QUERY_REWRITE", True)
    assert isinstance(get_builder(), OpenAIQueryBuilder)


@pytest.mark.parametrize("value, llm", [("1", True), ("true", True), ("ON", True),
                                        ("0", False), ("no", False), ("", False)])
def test_the_environment_variable_wins_over_the_config(monkeypatch, value, llm):
    monkeypatch.setattr(query_builder, "USE_LLM_QUERY_REWRITE", False)
    monkeypatch.setattr(query_builder.os, "environ", {"USE_LLM_QUERY_REWRITE": value})
    # An empty value is no answer, so the setting in config.py stands.
    assert isinstance(get_builder(), OpenAIQueryBuilder if llm else RuleBasedQueryBuilder)


def test_no_module_of_the_pipeline_imports_an_api_client():
    for path in sorted((ROOT / "rag").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        assert "import openai" not in source and "from openai" not in source, path.name
# --------------------------------------------------------------------------
# The fixtures, printed in both modes (what the step asks to see)
# --------------------------------------------------------------------------

@pytest.mark.parametrize("fixtures", [(APPROVED, None), (AGENT1, AGENT2)])
def test_running_the_fixtures_prints_each_ref_with_its_queries(monkeypatch, tmp_path, capsys, fixtures):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    fake_chat(monkeypatch, json.dumps({"queries": ["a legal description of the practice"]}))
    monkeypatch.setattr(query_builder, "CACHE_PATH", tmp_path / "cache.json")
    argv = [str(fixtures[0])] + ([str(fixtures[1])] if fixtures[1] else []) + ["--mode", "both"]
    assert query_builder.main(argv) == 0
    printed = capsys.readouterr().out
    print(printed)
    for finding in findings_from_files(*fixtures):
        assert finding.finding_ref in printed
        assert f"[rules] 1. {build_queries(finding, RuleBasedQueryBuilder())[0]}" in printed
    assert "[llm] 1. a legal description of the practice" in printed


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))


def test_the_prompt_forbids_naming_a_transfer_the_finding_does_not_state(tmp_path):
    """The second guard only. The first is rag/retrieve.searchable_docs, which the model cannot reach.

    Asked for clean_shop's Dammam region, the model wrote "... in Dammam, including the requirements
    concerning Transfer outside the Kingdom", so the vocabulary list alone invites the instrument in.
    """
    prompt = OpenAIQueryBuilder(cache_path=tmp_path / "cache.json").system_prompt()

    assert "unless the finding says the data leaves" in prompt


# --------------------------------------------------------------------------
# The query writer is never shown a guess this finding's own facts have overruled
# --------------------------------------------------------------------------

def vendor(settled: list[str]) -> Finding:
    return Finding("google-cloud-storage at requirements.txt:5", "third_party_sdk", "cloud_storage",
                   [{"package": "google-cloud-storage", "source": "requirements.txt", "line": 5,
                     "purpose_guess": "cloud_storage", "data_leaves_country": "likely"}],
                   [], list(settled))


def test_an_overruled_vendor_guess_is_not_shown_to_the_query_writer(tmp_path):
    """It wrote "Cloud storage where data is likely transferred outside the Kingdom" for Dammam.

    A storage hint placed the provider inside the Kingdom, so the guess is overruled. Telling the
    model to ignore a value is the kind of instruction it does not reliably follow; not showing it
    the value is not an instruction at all.
    """
    prompt = OpenAIQueryBuilder(cache_path=tmp_path / "c.json").user_prompt(vendor(["cross_border"]))

    assert "data_leaves_country" not in prompt and "likely" not in prompt
    assert "google-cloud-storage" in prompt, "the rest of the evidence is untouched"


def test_a_vendor_guess_nothing_overrules_is_still_shown(tmp_path):
    prompt = OpenAIQueryBuilder(cache_path=tmp_path / "c.json").user_prompt(vendor([]))

    assert '"data_leaves_country": "likely"' in prompt


def test_the_cache_key_follows_what_the_prompt_actually_says(tmp_path):
    """Two findings alike but for the settlement must not share a cached query."""
    builder = OpenAIQueryBuilder(cache_path=tmp_path / "c.json")

    assert builder.key(vendor(["cross_border"])) != builder.key(vendor([]))


# --------------------------------------------------------------------------
# A government ID number is not the Law's Sensitive Data
# --------------------------------------------------------------------------

def test_the_government_id_template_does_not_ask_about_the_laws_sensitive_data():
    """Agent 1's sensitive_identifier means a national ID or Iqama number. The Law's Sensitive Data
    is a different list, which has never contained identifiers, before or after Royal Decree M/148,
    so asking the search for "sensitive personal data" reached LAW 26 -- marketing, which merely
    excepts Sensitive Data -- and
    IR 26, health. Neither binds an identity number.
    """
    template = TEMPLATES["sensitive_identifier"]

    assert "sensitive" not in template.lower()
    assert "identity" in template.lower()


def test_a_government_id_finding_asks_about_identity_documents_first():
    finding = Finding("national_id at models/user.py:12", "personal_data_field", "sensitive_identifier",
                      [{"field": "national_id", "source": "models/user.py", "line": 12,
                        "snippet": "national_id = db.Column(db.String(10))",
                        "category": "sensitive_identifier", "confidence": "high"}])

    assert build_queries(finding, RuleBasedQueryBuilder())[0] == TEMPLATES["sensitive_identifier"]


def test_the_queries_are_asked_for_deterministically(monkeypatch, tmp_path):
    """C1's reason for temperature 0 applies to the queries as much as to the labels: a report whose
    evidence changes between runs is not defensible, and national_id moved off IR 31 between two
    runs of the same scan because the model wrote a different query the second time.

    It reduces the variation without removing it. Measured over broken_shop's twelve
    findings with the query cache cleared between runs: 5 of 12 queries were identical before these
    settings, 7 of 12 with them and a seed. OpenAI's seed is best-effort. What does make a rerun
    reproducible is the cache, which is keyed by the prompts and the finding: with it kept, three
    runs returned the same 28 entries exactly.
    """
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    sent = fake_chat(monkeypatch, json.dumps({"queries": ["a query"]}))

    OpenAIQueryBuilder(cache_path=tmp_path / "c.json").build(
        Finding("x at a.py:1", "personal_data_field", "identifier"))

    assert sent[0]["temperature"] == 0
    assert sent[0]["reasoning_effort"] == "none"
    assert sent[0]["seed"] == 0


# --------------------------------------------------------------------------
# Which builder actually wrote a point's queries, point by point
# --------------------------------------------------------------------------

def test_the_rule_builder_reports_itself():
    queries, source = RuleBasedQueryBuilder().build_reporting(
        Finding("x at a.py:1", "personal_data_field", "identifier"))

    assert source == "rules" and queries


def test_the_llm_builder_reports_itself_when_it_answers(monkeypatch, tmp_path):
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    fake_chat(monkeypatch, json.dumps({"queries": ["a written query"]}))

    queries, source = OpenAIQueryBuilder(cache_path=tmp_path / "c.json").build_reporting(
        Finding("x at a.py:1", "personal_data_field", "identifier"))

    assert (queries, source) == (["a written query"], "openai")


def test_the_llm_builder_reports_the_rules_when_it_falls_back(monkeypatch, tmp_path):
    """A run-wide "openai" is a lie the moment one point falls back, and a rules query reaches
    different articles from a written one."""
    monkeypatch.setattr(query_builder.os, "environ", {KEY_ENV: "k"})
    fake_chat(monkeypatch, "not json at all")
    finding = Finding("x at a.py:1", "personal_data_field", "identifier")

    with pytest.warns(UserWarning):
        queries, source = OpenAIQueryBuilder(cache_path=tmp_path / "c.json").build_reporting(finding)

    assert source == "rules"
    assert queries == RuleBasedQueryBuilder().build(finding)
