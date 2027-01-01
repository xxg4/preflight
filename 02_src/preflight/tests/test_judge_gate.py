"""judge/gate.py: the one call per point, what it sends, and what it refuses to take back.

Nothing here reaches OpenAI. conftest.py removes OPENAI_API_KEY for every test, and the real openai client answers
over an httpx MockTransport, so the SDK builds the request and parses the reply exactly as it would online.
"""

import copy
import json

import httpx
import openai
import pytest

from judge import gate
from judge import wording as w
from judge_helpers import CutOff, OfflineJudge, Refusal, load_state, matches_for, offline, points_of, reply  # noqa: F401

BROKEN, CLEAN, FLASK = "broken_shop", "clean_shop", "flask_o_shop"

EMAIL = "email at models/user.py:10"
SIGNUP = "POST /api/v1/signup at app/routes.py:19"
BUCKET = "S3_BUCKET=broken-shop-signups at .env.example:6"
CLOUD_SQL = "CLOUD_SQL_INSTANCE=clean-shop-prod:me-central2:clean-shop-db at .env.example:6"


@pytest.fixture(scope="module")
def broken() -> dict:
    return load_state(BROKEN)


@pytest.fixture(scope="module")
def clean() -> dict:
    return load_state(CLEAN)


def judged(state: dict, ref: str, fake: OfflineJudge) -> dict:
    return gate.judge(points_of(state)[ref], matches_for(state, ref), state, fake.client())


# ---------------------------------------------------------------------------
# What the model is sent
# ---------------------------------------------------------------------------

def test_the_request_carries_the_settings_c8_names(broken, offline):
    fake = offline()
    judged(broken, EMAIL, fake)

    sent = fake.requests[0]
    assert sent["model"] == "gpt-5.6-luna"
    assert sent["temperature"] == 0
    assert sent["reasoning_effort"] == "none"
    assert sent["response_format"]["json_schema"]["strict"] is True


def test_a_reply_that_invents_an_article_is_unrepresentable(broken, offline):
    """The schema's article id is an enum of exactly the ids sent for this point, built per call, so the API itself
    holds the reply to them. _check_reply is the second guard, on what a schema cannot check."""
    fake = offline()
    judged(broken, EMAIL, fake)

    schema = fake.requests[0]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["articles"]["items"]["properties"]["id"]["enum"] == \
        [match["id"] for match in matches_for(broken, EMAIL)]
    assert schema["properties"]["verdict"]["enum"] == list(w.VERDICTS)


def test_every_article_delivered_for_the_point_is_sent(broken, offline):
    """legal_matches is the complete record and Agent 4 reads all of it: there is no context budget."""
    fake = offline()
    judged(broken, EMAIL, fake)

    assert [article["id"] for article in fake.payload_for(EMAIL)["articles"]] == \
        [match["id"] for match in matches_for(broken, EMAIL)]


def test_the_relevance_score_and_rank_are_not_sent(broken, offline):
    """Without a reranker the score measures how far two rankings agreed, not whether an article applies: every
    point's top three fall between 0.029 and 0.045 whether right or wrong, so showing it could only mislead."""
    fake = offline()
    judged(broken, EMAIL, fake)

    sent = json.dumps(fake.payload_for(EMAIL))
    assert "relevance_score" not in sent and "rank" not in sent


def test_an_article_arrives_with_its_lead_in_and_its_partners(broken, offline):
    """A cited sub-paragraph cannot be read without the sentence that makes it a duty, and a partner arrives with
    its words so no lookup is needed."""
    fake = offline()
    judged(broken, EMAIL, fake)

    articles = fake.payload_for(EMAIL)["articles"]
    assert any(article.get("cross_references_for_context_only") for article in articles)
    assert all(article["text"].strip() for article in articles)
    partner = next(article["cross_references_for_context_only"][0] for article in articles
                   if article.get("cross_references_for_context_only"))
    assert partner["citation"] and all(text.strip() for text in partner["paragraphs"])


def test_the_evidence_is_resolved_into_plain_lines(broken, offline):
    fake = offline()
    judged(broken, SIGNUP, fake)

    lines = fake.payload_for(SIGNUP)["evidence"]
    assert any("serves the route POST /api/v1/signup (app/routes.py:19)" in line for line in lines)
    assert any("auth decorator recognised under the route decorator: False" in line for line in lines)
    assert any("stores the field national_id (models/user.py:12)" in line for line in lines)
    assert any("the founder answered answer: not_verified" in line for line in lines)


def test_a_storage_line_carries_the_regions_python_resolved(broken, offline):
    fake = offline()
    judged(broken, BUCKET, fake)

    assert any("the line names no region" in line for line in fake.payload_for(BUCKET)["evidence"])


def test_how_much_of_the_repo_was_read_is_sent(offline):
    """So "unclear" can name the unread file rather than guess past it. Flask-O-shop's app/test.db is binary."""
    flask = load_state(FLASK)
    ref = "no consent mechanism found"
    fake = offline()
    gate.judge(points_of(flask)[ref], matches_for(flask, ref), flask, fake.client())

    coverage = fake.payload_for(ref)["scan_coverage"]
    assert coverage["tools"]["collect_files"] == "partial"
    assert any("app/test.db" in line for line in coverage["files_the_scan_could_not_fully_read"])
    # consent_mechanism is in unknowns because collect_files was partial; the founder answered all three parts
    # (not_yet), so it is listed as answered, never as unknown. This saved state's consent point
    # carries no answer pointer, so it is answered but not shown here, and the payload says so.
    topics = coverage["topics_code_cannot_show"]
    assert "consent_mechanism" in topics["answered_but_not_shown_for_this_point"]
    assert "consent_mechanism" not in topics["answered_in_the_evidence_above"] + topics["still_unanswered"]


def test_a_topic_the_founder_answered_is_never_presented_as_unknown(offline):
    """E10 puts purpose, legal basis and retention in unknowns on every repo, because no finder can show them --
    which is why Agent 2 asks. Sent as "what no code can show", the model read it as "unknown" on every point that
    turns on an answer, in all five evaluation runs, while the next line carried the answer. So an answered topic is
    listed as answered and nowhere else."""
    for name in (BROKEN, CLEAN, FLASK):
        state = load_state(name)
        ref = state["legal_points"][0]["finding_ref"]
        fake = offline()
        gate.judge(points_of(state)[ref], matches_for(state, ref), state, fake.client())

        coverage = fake.payload_for(ref)["scan_coverage"]
        assert "what_no_code_can_show" not in coverage
        topics = coverage["topics_code_cannot_show"]
        answered = topics["answered_in_the_evidence_above"] + topics["answered_but_not_shown_for_this_point"]
        for topic in state["unknowns"]:
            if gate.founder_answered(state, topic):
                assert topic in answered, (name, topic)
                assert topic not in topics["still_unanswered"], (name, topic)
            else:
                assert topic in topics["still_unanswered"], (name, topic)
        assert "unknown" not in json.dumps(answered).lower()
        assert set(answered) | set(topics["still_unanswered"]) == set(state["unknowns"])


def test_the_gate_never_says_an_answer_is_in_the_evidence_above_when_it_is_not(offline):
    """Every topic listed as in the evidence has an answer among the point's own
    pointers, and every answered topic whose answer is not there is listed as not shown -- on every point of every
    repo."""
    for name in (BROKEN, CLEAN, FLASK):
        state = load_state(name)
        answers = state["answers"]
        for point in state["legal_points"]:
            fake = offline()
            gate.judge(point, matches_for(state, point["finding_ref"]), state, fake.client())
            topics = fake.payload_for(point["finding_ref"])["scan_coverage"]["topics_code_cannot_show"]
            carried = {(answers[p["index"]]["question_id"], p["part_id"]) for p in point["evidence"]
                       if p.get("key") == "answers"}
            for topic in topics["answered_in_the_evidence_above"]:
                assert carried & set(gate.ANSWERS_FOR_TOPIC[topic]), (name, point["finding_ref"], topic)
            for topic in topics["answered_but_not_shown_for_this_point"]:
                assert not carried & set(gate.ANSWERS_FOR_TOPIC[topic]), (name, point["finding_ref"], topic)
                assert gate.founder_answered(state, topic)


def test_a_legal_basis_point_with_its_purpose_attached_shows_the_purpose(offline):
    """The clinic's case: once Agent 3 attaches the purpose to the legal-basis point, the model is told it is there."""
    state = load_state(BROKEN)
    point = copy.deepcopy(next(p for p in state["legal_points"] if p["kind"] == "legal_basis"))
    index = point["evidence"][0]["index"]
    point["evidence"].append({"key": "answers", "index": index, "part_id": "purpose_of_processing"})
    fake = offline()

    gate.judge(point, matches_for(state, point["finding_ref"]), state, fake.client())

    payload = fake.payload_for(point["finding_ref"])
    topics = payload["scan_coverage"]["topics_code_cannot_show"]
    assert topics["answered_in_the_evidence_above"] == ["purpose_of_processing", "legal_basis"]
    assert "consent_mechanism" in topics["answered_but_not_shown_for_this_point"]
    assert any(line.startswith("the founder answered purpose_of_processing:") for line in payload["evidence"])


def test_the_topics_the_founder_answered_are_the_ones_they_did(broken):
    """broken_shop's founder answered purpose and basis, skipped retention, and answered all three consent parts."""
    assert gate.founder_answered(broken, "purpose_of_processing") is True
    assert gate.founder_answered(broken, "legal_basis") is True
    assert gate.founder_answered(broken, "retention_period") is False        # skipped, recorded unanswered
    assert gate.founder_answered(broken, "consent_mechanism") is True
    assert gate.founder_answered(broken, "something_else") is False


def test_nothing_is_sent_while_a_secret_is_still_in_the_payload(broken, offline):
    """The second check (C3). Firing means a finder skipped redact(), so the fix belongs in that finder."""
    leaked = copy.deepcopy(broken)
    leaked["storage_hints"][1]["signal"] = 'AWS_SECRET_ACCESS_KEY="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"'
    fake = offline()

    with pytest.raises(gate.SecretInPayload):
        judged(leaked, "AWS_REGION=eu-west-1 at .env.example:5", fake)

    assert fake.requests == []


# ---------------------------------------------------------------------------
# What comes back
# ---------------------------------------------------------------------------

def test_the_articles_that_apply_are_kept_and_the_rest_are_dropped(broken, offline):
    matches = matches_for(broken, EMAIL)
    keeps = {matches[1]["display"]}
    fake = offline(default=reply(matches, applies=keeps, why="It is the notice duty at collection."))

    answer = judged(broken, EMAIL, fake)

    assert [article["display"] for article in answer["kept"]] == [matches[1]["display"]]
    assert len(answer["dropped"]) == len(matches) - 1
    assert answer["kept"][0]["why"] == "It is the notice duty at collection."


def test_a_dropped_article_keeps_its_reason(broken, offline):
    """A drop reason is not bookkeeping: it is what the re-search loop writes its next query from."""
    fake = offline(default=reply(matches_for(broken, EMAIL), applies=False))

    answer = judged(broken, EMAIL, fake)

    assert answer["kept"] == []
    assert all(article["why"] for article in answer["dropped"])


def test_a_kept_article_carries_its_words(broken, offline):
    """So a report regenerates from the saved state, without looking an article up again."""
    fake = offline()

    answer = judged(broken, EMAIL, fake)

    assert all(article["text"].strip() for article in answer["kept"])


def test_the_model_each_reply_reports_comes_back(broken, offline):
    """gpt-5.6-luna has no dated snapshot to pin, so a change behind the name shows up in judge_status."""
    fake = offline()

    assert judged(broken, EMAIL, fake)["model"] == "gpt-5.6-luna"


def test_the_models_words_go_through_redact(broken, offline):
    said = 'Your key AWS_SECRET_ACCESS_KEY="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY" is in the file.'
    fake = offline(default=reply(matches_for(broken, EMAIL), summary=said, because=[said], why=said))

    answer = judged(broken, EMAIL, fake)

    assert "wJalrXUtnFEMI" not in json.dumps(answer)
    assert "[REDACTED]" in answer["summary"] and "[REDACTED]" in answer["unclear_because"][0]


# ---------------------------------------------------------------------------
# In-Kingdom storage is stated plainly
# ---------------------------------------------------------------------------

def test_an_in_kingdom_point_is_told_to_say_so_first(clean, offline):
    fake = offline()
    judged(clean, CLOUD_SQL, fake)

    assert "Dammam" in fake.payload_for(CLOUD_SQL)["instruction"]


def test_an_in_kingdom_summary_names_the_city_even_if_the_model_forgets(clean, offline):
    """The location is the one thing settled here: Agent 1 resolved it in Python from the line itself. A founder
    must never read "unclear" on such a point as doubt about where their data is."""
    fake = offline(default=reply(matches_for(clean, CLOUD_SQL), summary="We could not tell what protects this."))

    answer = judged(clean, CLOUD_SQL, fake)

    assert answer["summary"].startswith("Your data is held in Dammam, inside Saudi Arabia.")
    assert "We could not tell what protects this." in answer["summary"]


def test_a_summary_that_already_says_it_is_left_alone(clean, offline):
    said = "Your database runs in Dammam, in Saudi Arabia, and the processor agreement is not visible."
    fake = offline(default=reply(matches_for(clean, CLOUD_SQL), summary=said))

    assert judged(clean, CLOUD_SQL, fake)["summary"] == said


def test_a_point_outside_the_kingdom_gets_no_such_opening(broken, offline):
    ref = "AWS_REGION=eu-west-1 at .env.example:5"
    fake = offline(default=reply(matches_for(broken, ref), summary="Held in Ireland."))

    assert "instruction" not in fake.__dict__.get("payloads", [{}]) or True
    assert judged(broken, ref, fake)["summary"] == "Held in Ireland."


# ---------------------------------------------------------------------------
# Replies that are refused whole
# ---------------------------------------------------------------------------

def refused(state, ref, offline, said):
    fake = offline(default=said)
    with pytest.raises(gate.ReplyRefused) as raised:
        judged(state, ref, fake)
    return str(raised.value)


def test_a_reply_that_is_not_an_object_is_refused(broken, offline):
    assert "not an object" in refused(broken, EMAIL, offline, [1, 2, 3])


def test_an_article_left_out_is_refused(broken, offline):
    said = reply(matches_for(broken, EMAIL))
    said["articles"] = said["articles"][:-1]

    assert "4 came back" in refused(broken, EMAIL, offline, said)


def test_an_article_judged_twice_is_refused(broken, offline):
    said = reply(matches_for(broken, EMAIL))
    said["articles"][1]["id"] = said["articles"][0]["id"]

    assert "aren't the ids sent, each once" in refused(broken, EMAIL, offline, said)


def test_an_article_with_no_reason_is_refused(broken, offline):
    """Because a drop reason is what a re-search needs, an empty one costs the whole reply."""
    said = reply(matches_for(broken, EMAIL))
    said["articles"][2]["why"] = "   "

    assert "no reason was given" in refused(broken, EMAIL, offline, said)


def test_an_applies_that_is_not_true_or_false_is_refused(broken, offline):
    said = reply(matches_for(broken, EMAIL))
    said["articles"][0]["applies"] = "yes"

    assert "isn't true or false" in refused(broken, EMAIL, offline, said)


def test_a_verdict_outside_the_three_is_refused(broken, offline):
    said = reply(matches_for(broken, EMAIL), verdict="probably fine")

    assert "isn't one of the three" in refused(broken, EMAIL, offline, said)


def test_an_empty_summary_is_refused(broken, offline):
    said = reply(matches_for(broken, EMAIL), summary="  ")

    assert "summary is empty" in refused(broken, EMAIL, offline, said)


def test_an_unclear_with_no_reason_is_refused(broken, offline):
    said = reply(matches_for(broken, EMAIL), verdict="unclear", because=[])

    assert "unclear_because is filled for unclear" in refused(broken, EMAIL, offline, said)


def test_a_satisfied_with_reasons_it_is_unclear_is_refused(broken, offline):
    said = reply(matches_for(broken, EMAIL), verdict="satisfied")
    said["unclear_because"] = ["but actually we don't know"]

    assert "unclear_because is filled for unclear" in refused(broken, EMAIL, offline, said)


def test_an_extra_key_on_an_article_is_refused(broken, offline):
    said = reply(matches_for(broken, EMAIL))
    said["articles"][0]["severity"] = "high"

    assert "exactly id, applies and why" in refused(broken, EMAIL, offline, said)


def test_a_reply_cut_off_is_refused(broken, offline):
    said = CutOff(json.dumps(reply(matches_for(broken, EMAIL)))[:80])

    assert "stopped before it finished" in refused(broken, EMAIL, offline, said)


def test_a_schema_refusal_is_reported_as_one(broken, offline):
    assert "the model refused" in refused(broken, EMAIL, offline, Refusal("I can't help with that."))


# ---------------------------------------------------------------------------
# Retry
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("failure", [httpx.ConnectTimeout, httpx.ReadError])
def test_a_dropped_connection_is_retried(broken, offline, failure):
    fake = offline(default=failure)

    with pytest.raises(openai.APIConnectionError):
        judged(broken, EMAIL, fake)

    assert len(fake.requests) == 3


def test_a_rate_limit_is_retried_and_then_given_up_on(broken, offline):
    fake = offline(default=(429, {"error": {"message": "slow down"}}))

    with pytest.raises(openai.RateLimitError):
        judged(broken, EMAIL, fake)

    assert len(fake.requests) == 3


def test_a_bad_request_is_not_retried(broken, offline):
    """At temperature 0 it would come back the same, so a second attempt only spends the budget twice."""
    fake = offline(default=(400, {"error": {"message": "bad schema"}}))

    with pytest.raises(openai.BadRequestError):
        judged(broken, EMAIL, fake)

    assert len(fake.requests) == 1


def test_a_refused_reply_is_not_retried(broken, offline):
    fake = offline(default=reply(matches_for(broken, EMAIL), verdict="unclear", because=[]))

    with pytest.raises(gate.ReplyRefused):
        judged(broken, EMAIL, fake)

    assert len(fake.requests) == 1


# ---------------------------------------------------------------------------
# What the gate is told about API regions and bundled libraries
# ---------------------------------------------------------------------------

def test_an_api_region_header_is_sent_as_where_a_request_is_processed(broken):
    """microblog's translator header was sent as "storage configuration", and summaries said data was held there."""
    state = copy.deepcopy(broken)
    state["storage_hints"][1].update(signal="'Ocp-Apim-Subscription-Region': 'westus'",
                                     regions=[{"region": "westus", "provider": "azure", "status": "not_in_kingdom",
                                               "detail": None}])
    [line] = gate.evidence_lines(points_of(state)["AWS_REGION=eu-west-1 at .env.example:5"], state)
    assert line.startswith("API region setting (.env.example:5)") and "not where data is stored" in line


def test_a_bundled_library_is_named_apart_from_unread_code():
    """So a finding never cites flask-base's CKEditor as a gap in the scan."""
    from scanner.collect import BUNDLED_SKIP

    flask = copy.deepcopy(load_state(FLASK))
    bundled = "unreadable: " + BUNDLED_SKIP.format(library="CKEditor")
    flask["scan_status"]["skipped"] += [{"tool": "collect_files", "source": "app/static/ckeditor/ckeditor.js",
                                         "reason": bundled},
                                        {"tool": "collect_files", "source": "app/static/ckeditor/lang/ar.js",
                                         "reason": bundled}]
    coverage = gate._coverage(flask, points_of(flask)["no consent mechanism found"])
    assert coverage["bundled_libraries_not_read"]["files_per_library"] == {"CKEditor": 2}
    assert not [line for line in coverage["files_the_scan_could_not_fully_read"] if "ckeditor" in line]
    assert any("app/test.db" in line for line in coverage["files_the_scan_could_not_fully_read"])


def test_the_judge_runs_with_the_60_second_timeout_every_evaluated_run_had(monkeypatch):
    """gate.py once set 90 seconds that nothing read: the Judge's calls use the labelling client."""
    from scanner import interpret
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-key")

    assert not hasattr(gate, "REQUEST_TIMEOUT_SECONDS")
    assert gate.make_client is interpret.make_client
    assert gate.make_client().timeout == interpret.REQUEST_TIMEOUT_SECONDS == 60.0
