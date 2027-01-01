"""judge/search.py: the re-search loop, with Agent 3's retrieval stubbed.

Agent 3's own search is not under test here -- it has its own suite, and it needs numpy, faiss and an embedding
call. What is under test is everything around it: when the loop runs at all, what it refuses, what it records, and
the one thing it may never do, which is change a verdict or a severity.

The model calls still go through the real openai client over an httpx MockTransport, because the query call has a
strict schema and a reply check of its own.
"""

import pytest

from judge import agent, gate, search
from judge import wording as w
from judge_helpers import (OfflineJudge, REPOS, load_state, matches_for, offline, points_of,  # noqa: F401
                           query_reply, reply, slug)

BROKEN, CLEAN, FLASK = "broken_shop", "clean_shop", "flask_o_shop"
BUCKET = "S3_BUCKET=broken-shop-signups at .env.example:6"
CHECKOUT = "POST /create-checkout-session at app/__init__.py:190"

HASH = "a5efd9ef1699092e94277d5b76247c05ebfe905f52c17891545a1bb0b1f0c14b"   # the fixtures' index

# One paragraph, in the shape entry_for returns and legal_matches uses.
FOUND = {"id": "m-found-law-19", "finding_ref": "", "rank": 1,
         "citation": {"doc": "LAW", "article": 19, "paragraph": None},
         "display": "PDPL Law, Article 19", "title": "Security of Personal Data",
         "text": "The Controller shall take the necessary organisational, administrative and technical measures.",
         "lead_in": "", "relevance_score": 0.031, "found_by": ["a query"], "related": []}


@pytest.fixture
def searching(monkeypatch, offline):
    """searching(repo, found=..., **script) runs Agent 4 with the loop on and Agent 3's retrieval stubbed.

    ``found`` is what one search returns, or a list of lists for one per attempt. The gate is scripted so that every
    article Agent 3 already delivered is dropped, which is what makes a point no_articles and sets the loop going.
    """
    calls: list[dict] = []

    def run(name: str, found=None, gate_keeps=True, index_hash: str = HASH, **script):
        results = found if isinstance(found, list) and found and isinstance(found[0], list) else [found or []]

        def stub(point, state, query):
            calls.append({"finding_ref": point["finding_ref"], "query": query})
            entries = results[min(len(calls), len(results)) - 1]
            return ([dict(entry, finding_ref=point["finding_ref"]) for entry in entries],
                    ["authority", "application", "cross_border"])

        monkeypatch.setattr(search, "_retrieve", stub)
        monkeypatch.setattr(search, "_index_record", lambda state: {"index_chunks_hash": index_hash})

        def script_for(payload: dict) -> dict:
            if "finding" in payload:                       # the query call
                return query_reply()
            fresh = {article["id"] for article in payload["articles"]} - _delivered(name)
            return reply([{"id": article["id"], "display": ""} for article in payload["articles"]],
                         applies={article for article in fresh} if gate_keeps else False)

        fake = offline(default=script_for, **script)
        return agent.run_judge(load_state(name)), fake, calls
    return run


def _delivered(name: str) -> set:
    return {match["id"] for match in load_state(name)["legal_matches"]}


def by_ref(state: dict) -> dict:
    return {finding["finding_ref"]: finding for finding in state["findings"]}


# ---------------------------------------------------------------------------
# When the loop runs at all
# ---------------------------------------------------------------------------

def test_only_a_point_the_gate_emptied_is_searched_again(searching):
    after, _, calls = searching(BROKEN, found=[FOUND])

    searched = {call["finding_ref"] for call in calls}
    emptied = {finding["finding_ref"] for finding in after["findings"]
               if finding["searched_again"] and finding["basis"] != "rule"}
    assert searched == emptied
    assert searched                                        # and it did run on something


def test_a_point_with_an_article_that_applies_is_left_alone(searching):
    """The loop is for a point that has nothing, not for one whose articles could be better."""
    after, _, calls = searching(BROKEN, found=[FOUND], gate_keeps=True)

    kept = [f for f in after["findings"] if f["articles"] and not f["searched_again"]]
    assert kept
    assert not any(call["finding_ref"] == f["finding_ref"] for f in kept for call in calls)


def test_at_most_two_attempts_a_point(searching):
    after, _, calls = searching(BROKEN, found=[[], []])

    for ref in {call["finding_ref"] for call in calls}:
        assert len([call for call in calls if call["finding_ref"] == ref]) <= search.MAX_SEARCHES
    assert max(f["searched_again"] for f in after["findings"]) == search.MAX_SEARCHES


def test_it_stops_as_soon_as_something_applies(searching):
    after, _, calls = searching(BROKEN, found=[FOUND])

    for ref in {call["finding_ref"] for call in calls}:
        assert len([call for call in calls if call["finding_ref"] == ref]) == 1
    assert by_ref(after)[BUCKET]["searched_again"] == 1


def test_the_loop_can_be_switched_off_so_a_run_is_scored_both_ways(offline, monkeypatch):
    monkeypatch.setattr(search, "_retrieve", lambda *a: pytest.fail("the search ran with the loop off"))
    offline(default=lambda payload: reply([{"id": a["id"], "display": ""} for a in payload["articles"]],
                                          applies=False))

    after = agent.run_judge(load_state(BROKEN), searching_off=True)

    assert after["judge_searches"] == []
    assert all(finding["searched_again"] == 0 for finding in after["findings"])


# ---------------------------------------------------------------------------
# What it refuses
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("query", [
    "duties under Article 19 to secure personal data",
    "the Transfer Regulation's conditions for sending data abroad",
    "what LAW 13 requires at collection",
    "see Art. 5 on consent",
    "paragraph 3 of the security duty",
])
def test_a_query_that_names_a_document_or_an_article_is_refused(query):
    """The scopes would block an excluded article anyway. Steering by citation is how a search stops measuring
    relevance at all, so the query is thrown away rather than run."""
    assert search.names_an_article(query)


@pytest.mark.parametrize("query", [
    "controller duties to keep personal data secure and limit what it collects",
    "conditions for sending personal data outside the Kingdom and the safeguards required",
])
def test_a_query_that_describes_the_duty_is_allowed(query):
    assert search.names_an_article(query) == ""


def test_a_refused_query_is_recorded_and_ends_the_attempt(monkeypatch, caplog):
    """Called directly, because what is under test is one attempt and what it leaves behind."""
    monkeypatch.setattr(search, "_index_record", lambda state: {"index_chunks_hash": HASH})
    state = load_state(BROKEN)
    naming = OfflineJudge(lambda payload: query_reply(query="the duty in Article 19 to secure personal data"))

    with caplog.at_level("ERROR"):
        records, kept = search.research(
            {"finding_ref": BUCKET, "articles_dropped": [{"match_id": "x", "display": "d", "why": "wrong"}]},
            points_of(state)[BUCKET], state, naming.client())

    assert kept == []
    assert len(records) == 1 and records[0]["refused"] == search.REFUSED_NAMES_AN_ARTICLE
    assert records[0]["query"] == ""                       # the query that named one is not kept
    assert "named a document or an article" in caplog.text


def test_a_different_index_refuses_the_whole_loop(searching, caplog):
    """A retry against a different corpus would put two corpora in one state."""
    with caplog.at_level("ERROR"):
        after, _, calls = searching(BROKEN, found=[FOUND], index_hash="0000000000000000")

    assert calls == []
    assert {record["refused"] for record in after["judge_searches"]} == {search.REFUSED_WRONG_INDEX}
    assert "would put two corpora in one state" in caplog.text
    assert by_ref(after)[BUCKET]["verdict"] == w.UNCLEAR


def test_a_paragraph_already_judged_for_this_point_is_not_judged_again(searching):
    """A retry can return a chunk the first search already delivered: the ids are the same by construction."""
    already = matches_for(load_state(BROKEN), BUCKET)[0]

    after, _, _ = searching(BROKEN, found=[dict(already)])

    record = next(r for r in after["judge_searches"] if r["finding_ref"] == BUCKET)
    assert record["repeated"] == [already["id"]]
    assert record["matches"] == []
    assert by_ref(after)[BUCKET]["articles"] == []


# ---------------------------------------------------------------------------
# What a rescue may and may not change
# ---------------------------------------------------------------------------

def test_a_rescue_gives_the_point_its_articles_and_recomputes_the_fact(searching):
    """The articles move, and resolve_by is worked out again from them.

    **Open, for the user:** EXPECTED_VERDICTS.md's note on broken_shop point 10 predicts that a rescue moves its
    resolve_by to ``security_controls``. It does not, and the reason is a rule the same key approves: for a storage
    hint whose line names no region, ``storage_location`` is chosen *before* the articles are read, because where
    the bucket is decides whether there is a transfer at all. The key's own table for that point says
    ``storage_location``; only its prose note about the rescue says otherwise. The key is not changed here.
    """
    after, _, _ = searching(BROKEN, found=[FOUND])

    rescued = by_ref(after)[BUCKET]
    assert [article["display"] for article in rescued["articles"]] == ["PDPL Law, Article 19"]
    assert rescued["status"] == agent.JUDGED
    assert rescued["resolve_by"]["kind"] == w.STORAGE_LOCATION


def test_a_rescue_never_changes_the_verdict_or_the_severity(searching):
    """The key's rule. The point was unclear because nothing applied, and it stays unclear: what changed is that it
    now has something to cite."""
    before, _, _ = searching(BROKEN, found=[], gate_keeps=False)
    after, _, _ = searching(BROKEN, found=[FOUND])

    for ref, was in by_ref(before).items():
        now = by_ref(after)[ref]
        assert (now["verdict"], now["severity"]) == (was["verdict"], was["severity"]), ref


RECORDS = dict(FOUND, id="m-found-law-31", citation={"doc": "LAW", "article": 31, "paragraph": None},
               display="PDPL Law, Article 31", title="Records of Processing",
               text="The Controller shall keep a record of the processing of Personal Data.")


def test_a_rescue_onto_the_records_duty_leaves_a_medium_point_medium(searching):
    """The case the test above never reached: its rescue lands on LAW 19, for points that are high anyway. A rescue
    that finds IR 33 must not lower a medium point to low: a rescue rates nothing."""
    before, _, _ = searching(CLEAN, found=[], gate_keeps=False)
    after, _, _ = searching(CLEAN, found=[RECORDS])

    rescued = [f for f in after["findings"] if f["searched_again"] and f["articles"] and f["basis"] != "rule"]
    assert any(f["resolve_by"]["kind"] == w.RECORD_OF_PROCESSING and f["severity"] == w.MEDIUM for f in rescued)
    for finding in rescued:
        was = by_ref(before)[finding["finding_ref"]]
        assert (finding["verdict"], finding["severity"]) == (was["verdict"], was["severity"]), finding["finding_ref"]


def test_a_verdict_the_re_search_offers_is_recorded_and_not_applied(searching, caplog):
    def script(payload):
        if "finding" in payload:
            return query_reply()
        fresh = [a for a in payload["articles"] if a["id"] == FOUND["id"]]
        if fresh:
            return {"articles": [{"id": a["id"], "applies": True, "why": "It binds."} for a in payload["articles"]],
                    "verdict": "violated", "summary": "It is broken.", "unclear_because": []}
        return reply([{"id": a["id"], "display": ""} for a in payload["articles"]], applies=False)

    with caplog.at_level("WARNING"):
        after, _, _ = searching(BROKEN, found=[FOUND], **{slug(BUCKET): script})

    rescued = by_ref(after)[BUCKET]
    assert rescued["verdict"] == w.UNCLEAR
    record = next(r for r in after["judge_searches"] if r["finding_ref"] == BUCKET and r["kept"])
    assert record["verdict_offered"] == w.VIOLATED
    assert "which a re-search may not apply" in caplog.text


def test_a_rescued_article_reaches_agent_5s_plan(searching):
    from advise import agent as advisor
    after, _, _ = searching(BROKEN, found=[FOUND])

    plan = advisor.run_advisor(after)["action_plan"]
    action = next(a for a in plan if BUCKET in a["finding_refs"])
    assert "PDPL Law, Article 19" in action["articles"]


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------

def test_every_attempt_records_its_query_what_came_back_and_what_was_kept(searching):
    after, _, _ = searching(BROKEN, found=[FOUND])

    record = next(r for r in after["judge_searches"] if r["finding_ref"] == BUCKET)
    assert record["attempt"] == 1
    assert record["query"] and search.names_an_article(record["query"]) == ""
    assert record["needs"]
    assert record["because"]                                # the gate's own drop reasons
    assert record["query_model"] == "gpt-5.6-luna"
    assert [match["id"] for match in record["matches"]] == [FOUND["id"]]
    assert record["kept"] == [FOUND["id"]]
    assert record["index_chunks_hash"] == HASH


def test_the_query_is_written_from_the_gates_own_drop_reasons(searching):
    after, fake, _ = searching(BROKEN, found=[FOUND])

    asked = next(payload for payload in fake.payloads
                 if (payload.get("finding") or {}).get("finding_ref") == BUCKET)
    rejected = asked["articles_that_did_not_apply"]
    assert rejected and all(article["why_it_was_rejected"] for article in rejected)
    assert {article["citation"] for article in rejected} == \
        {match["display"] for match in matches_for(load_state(BROKEN), BUCKET)}


def test_the_scopes_that_applied_are_recorded(searching):
    after, _, _ = searching(BROKEN, found=[FOUND])

    record = next(r for r in after["judge_searches"] if r["finding_ref"] == BUCKET)
    assert "authority" in record["scopes_applied"]
    assert "application" in record["scopes_applied"]     # LAW 2, the Law's scope, excluded at the source


def test_judge_status_counts_the_loop(searching):
    after, _, _ = searching(BROKEN, found=[FOUND])

    counted = after["judge_status"]["searches"]
    retried = {r["finding_ref"] for r in after["judge_searches"]}
    assert counted["points_retried"] == len(retried)
    assert counted["attempts"] == len(after["judge_searches"])
    assert counted["points_rescued"] == len([f for f in after["findings"]
                                             if f["searched_again"] and f["articles"]])


def test_a_point_that_finds_nothing_after_two_attempts_stays_as_it_was(searching):
    after, _, _ = searching(BROKEN, found=[[], []])

    finding = by_ref(after)[BUCKET]
    assert finding["status"] == agent.NO_ARTICLES
    assert finding["verdict"] == w.UNCLEAR and finding["severity"] == w.MEDIUM
    assert finding["articles"] == []
    assert len([r for r in after["judge_searches"] if r["finding_ref"] == BUCKET]) == 2


@pytest.mark.parametrize("name", REPOS)
def test_the_state_stays_append_only_with_the_loop_on(searching, name):
    before = load_state(name)

    after, _, _ = searching(name, found=[FOUND])

    assert set(after) - set(before) == set(agent.JUDGE_KEYS)
    assert {key: after[key] for key in before} == before


def test_nothing_the_loop_wrote_holds_a_secret(searching):
    from scanner import redact
    after, _, _ = searching(BROKEN, found=[FOUND])

    assert redact.unredacted(after["judge_searches"]) == []


# ---------------------------------------------------------------------------
# A re-search on a line that names no region does not open the Transfer Regulation
# ---------------------------------------------------------------------------

GCS_BUCKET = "GCS_BUCKET=clean-shop-consent-receipts at .env.example:8"
AWS_REGION = "AWS_REGION=eu-west-1 at .env.example:5"


def test_a_storage_line_naming_no_region_with_nothing_placing_it_outside_is_the_case():
    broken, clean = load_state(BROKEN), load_state(CLEAN)

    assert search.names_no_region(points_of(broken)[BUCKET], broken) is True
    assert search.names_no_region(points_of(clean)[GCS_BUCKET], clean) is True


def test_a_line_that_names_a_region_is_not_the_case():
    broken = load_state(BROKEN)

    assert search.names_no_region(points_of(broken)[AWS_REGION], broken) is False


def test_a_point_with_no_storage_line_is_not_the_case():
    """mixpanel rests on a package and an answer, not on a line of configuration."""
    broken = load_state(BROKEN)

    assert search.names_no_region(points_of(broken)["mixpanel at requirements.txt:4"], broken) is False


def test_the_cross_border_chunks_are_every_paragraph_of_the_transfer_instruments():
    chunks = search.cross_border_chunks()

    assert chunks and all(doc == "TRANSFER" or (doc, article) == ("LAW", 29) for doc, article, _ in chunks)
    assert ("LAW", 29, 1) in chunks and any(doc == "TRANSFER" for doc, _, _ in chunks)
    assert ("LAW", 19, None) not in chunks


def fake_search_capturing(captured: dict):
    def fake(finding, queries, **kwargs):
        captured["excluded"] = kwargs["excluded"]
        return []
    return fake


def test_a_re_search_on_such_a_line_excludes_the_transfer_instruments_and_says_so(monkeypatch):
    """Agent 3's original search stays as designed; only the re-search is narrowed, and per point."""
    import rag.retrieve as retrieve
    captured: dict = {}
    monkeypatch.setattr(retrieve, "paragraphs_for", fake_search_capturing(captured))
    broken = load_state(BROKEN)

    found, scopes = search._retrieve(points_of(broken)[BUCKET], broken, "a query about security")

    assert found == []
    assert "no_region_cross_border" in scopes
    assert search.cross_border_chunks() <= captured["excluded"]
    assert set(retrieve.out_of_scope("contract_or_law")) <= captured["excluded"]   # the other scopes still apply


def test_a_re_search_on_a_line_naming_a_region_abroad_leaves_the_instruments_searchable(monkeypatch):
    import rag.retrieve as retrieve
    captured: dict = {}
    monkeypatch.setattr(retrieve, "paragraphs_for", fake_search_capturing(captured))
    broken = load_state(BROKEN)

    _, scopes = search._retrieve(points_of(broken)[AWS_REGION], broken, "a query")

    assert "no_region_cross_border" not in scopes
    assert not (search.cross_border_chunks() <= captured["excluded"])


# ---------------------------------------------------------------------------
# The query call's retries are logged, and a spent quota is named
# ---------------------------------------------------------------------------

RATE_LIMITED = (429, {"error": {"message": "Rate limit reached for requests", "type": "requests", "param": None,
                                "code": "rate_limit_exceeded"}})
SPENT = (429, {"error": {"message": "You exceeded your current quota, please check your plan and billing details.",
                         "type": "insufficient_quota", "param": None, "code": "insufficient_quota"}})
SPEND_LIMITED = (429, {"error": {"message": "Your project has reached its configured enforced spend limit.",
                                 "type": "insufficient_quota", "param": None, "code": "project_spend_limit_exceeded"}})


def test_the_query_calls_retries_are_logged_as_the_gates_are(monkeypatch, caplog):
    """The re-search's query call logs each retry, as the gate's call does."""
    from tenacity import wait_none
    monkeypatch.setattr(search, "RETRY_WAIT", wait_none())
    state = load_state(BROKEN)
    asked = []

    def limited_once(payload):
        asked.append(payload)
        return RATE_LIMITED if len(asked) == 1 else query_reply()

    with caplog.at_level("WARNING"):
        written = search._write_query(points_of(state)[BUCKET], state, [], OfflineJudge(limited_once).client())

    assert written["query"] and len(asked) == 2
    assert "the OpenAI request failed (RateLimitError" in caplog.text and "retrying: attempt 2 of 3" in caplog.text


@pytest.mark.parametrize("refusal, raised, sentence", [
    ("spent", "NoCredit", "NO_CREDIT"),
    ("spend limit", "SpendLimitReached", "SPEND_LIMIT"),
])
def test_an_account_that_cant_pay_ends_the_attempt_in_plain_words_after_the_usual_retries(monkeypatch, caplog,
                                                                                         refusal, raised, sentence):
    from tenacity import wait_none

    from scanner import interpret
    from scanner.interpret import MAX_ATTEMPTS
    NO_CREDIT = getattr(interpret, sentence)
    monkeypatch.setattr(search, "RETRY_WAIT", wait_none())
    monkeypatch.setattr(search, "_index_record", lambda state: {"index_chunks_hash": HASH})
    state = load_state(BROKEN)
    spent = OfflineJudge(lambda payload: SPENT if refusal == "spent" else SPEND_LIMITED)

    with caplog.at_level("ERROR"):
        records, kept = search.research({"finding_ref": BUCKET, "articles_dropped": []}, points_of(state)[BUCKET],
                                        state, spent.client())

    assert kept == [] and [record["refused"] for record in records] == [f"failed: {raised}"]
    assert len(spent.requests) == MAX_ATTEMPTS                     # retried as any rate limit is
    assert NO_CREDIT in caplog.text
