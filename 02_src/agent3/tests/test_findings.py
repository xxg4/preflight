"""Tests for rag/findings.py: evidence and founder answers turned into findings.

Runs on the two fixtures in tests/fixtures/: the approved agent output (one document, structured
why_asked, questions with parts) and the simpler example from the step prompt (two documents, a
why_asked sentence, {question id: answer}). No API key and no network.
Run: pytest tests/test_findings.py
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag.findings import (  # noqa: E402
    Finding,
    build_findings,
    evidence_topics,
    stays_in_kingdom,
    findings_from_files,
    load_json,
    ref_of,
)

FIXTURES = ROOT / "tests" / "fixtures"
APPROVED = FIXTURES / "preflight_clean_repo.json"
AGENT1 = FIXTURES / "agent1_example.json"
AGENT2 = FIXTURES / "agent2_example.json"
TERRAFORM = FIXTURES / "agent1_terraform_region.json"


@pytest.fixture()
def example():
    return findings_from_files(AGENT1, AGENT2)


@pytest.fixture()
def approved():
    return findings_from_files(APPROVED)


def by_ref(findings: list[Finding]) -> dict[str, Finding]:
    return {f.finding_ref: f for f in findings}


# --------------------------------------------------------------------------
# The example from the step prompt
# --------------------------------------------------------------------------

def test_every_piece_of_evidence_becomes_one_finding_with_the_written_ref(example):
    assert [f.finding_ref for f in example] == [
        "national_id at models/user.py:14",
        "mixpanel at requirements.txt:8",
        "POST /api/signup at app/routes.py:33",
        "AWS_REGION=eu-west-1 at .env.example:3",
        "no consent mechanism found",
        "founder answer q2 (retention_period)",
    ]


def test_each_finding_carries_its_kind_topic_and_evidence(example):
    found = by_ref(example)
    field = found["national_id at models/user.py:14"]
    assert field.kind == "personal_data_field" and field.topic == "sensitive_identifier"
    assert field.code_evidence[0]["snippet"] == "national_id = db.Column(db.String(10))"
    assert found["mixpanel at requirements.txt:8"].kind == "third_party_sdk"
    assert found["no consent mechanism found"].kind == "consent_signal"
    assert found["founder answer q2 (retention_period)"].code_evidence == []


def test_an_answer_is_attached_to_the_finding_its_why_asked_names(example):
    found = by_ref(example)
    field = found["national_id at models/user.py:14"]
    assert [a["id"] for a in field.answers] == ["q1"]
    assert field.answers[0]["answer"].startswith("We use it to verify identity")
    assert field.answers[0]["topic"] == "legal_basis"
    storage = found["AWS_REGION=eu-west-1 at .env.example:3"]
    assert [a["id"] for a in storage.answers] == ["q3"]
    # q2 names no location, so it stands on its own.
    assert [a["id"] for a in found["founder answer q2 (retention_period)"].answers] == ["q2"]


def test_an_endpoint_also_carries_the_fields_it_accepts(example):
    endpoint = by_ref(example)["POST /api/signup at app/routes.py:33"]
    assert endpoint.code_evidence[0]["route"] == "POST /api/signup"
    assert [e.get("field") for e in endpoint.code_evidence[1:]] == ["national_id"]
    assert "sensitive_identifier" in endpoint.topics      # because of the field it accepts


def test_a_guessed_transfer_stays_a_topic_when_nobody_has_answered(example):
    assert "cross_border" in by_ref(example)["mixpanel at requirements.txt:8"].topics


# --------------------------------------------------------------------------
# The approved agent output
# --------------------------------------------------------------------------

def test_the_approved_output_needs_no_second_document(approved):
    assert [f.finding_ref for f in approved] == [
        "email at clean_shop/models/user.py:12",
        "google-cloud-storage at clean_shop/requirements.txt:5",
        "POST /api/signup at clean_shop/app/routes.py:23",
        "POST /api/account/email at clean_shop/app/routes.py:50",
    ]


def test_consent_signals_that_were_found_raise_no_finding(approved):
    assert all(f.kind != "consent_signal" for f in approved)


def test_the_parts_of_one_question_attach_by_their_evidence_pointer(approved):
    email = by_ref(approved)["email at clean_shop/models/user.py:12"]
    assert [a["id"] for a in email.answers] == [
        "processing_basics.purpose_of_processing",
        "processing_basics.legal_basis",
        "processing_basics.retention_period",
    ]
    assert [a["topic"] for a in email.answers] == ["purpose_of_processing", "legal_basis", "retention_period"]
    # A choice is stored as the founder would read it, with the follow-up in brackets.
    assert email.answers[2]["answer"] == "Until the person closes their account (immediately)"
    assert email.answers[2]["value"] == "until_account_closed"
    assert email.answers[0]["answer"] == "for log-in"        # a free-text part


def test_a_choice_that_settles_a_guess_removes_the_topic(approved):
    vendor = by_ref(approved)["google-cloud-storage at clean_shop/requirements.txt:5"]
    assert vendor.code_evidence[0]["data_leaves_country"] == "likely"    # what the scan guessed
    assert vendor.answers[0]["value"] == "in_saudi_arabia"              # what the founder said
    assert "cross_border" not in vendor.topics                          # the answer wins


def test_the_same_question_answered_the_other_way_raises_the_transfer_topic():
    document = copy.deepcopy(load_json(APPROVED))
    for answer in document["answers"]:
        if answer["question_id"] == "vendor_data_location":
            answer["parts"][0]["choice"] = "outside_saudi_arabia"
    vendor = by_ref(build_findings(document))["google-cloud-storage at clean_shop/requirements.txt:5"]
    assert "cross_border" in vendor.topics


def test_an_answer_that_closes_a_question_adds_no_topic(approved):
    signup = by_ref(approved)["POST /api/signup at clean_shop/app/routes.py:23"]
    assert signup.answers[0]["value"] == "open_by_design"
    assert "endpoint_auth" not in signup.topics
    assert "security" not in signup.topics


def test_an_answer_that_says_it_is_not_settled_keeps_its_topic():
    document = copy.deepcopy(load_json(APPROVED))
    for answer in document["answers"]:
        if answer["question_id"] == "endpoint_auth":
            answer["parts"][0]["choice"] = "not_checked_yet"
    signup = by_ref(build_findings(document))["POST /api/signup at clean_shop/app/routes.py:23"]
    assert "security" in signup.topics


# --------------------------------------------------------------------------
# Edges
# --------------------------------------------------------------------------

def test_unanswered_and_orphan_answers_are_left_out():
    document = copy.deepcopy(load_json(APPROVED))
    for answer in document["answers"]:
        for part in answer["parts"]:
            part["status"] = "skipped"
    document["answers"].append({"question_id": "nobody_asked", "parts": [
        {"part_id": "item_1", "status": "answered", "choice": "x", "text": ""}]})
    with pytest.warns(UserWarning, match="has no question"):
        findings = build_findings(document)
    assert all(f.answers == [] for f in findings)
    assert all(f.kind != "founder_answer" for f in findings)


def test_an_empty_scan_gives_no_findings():
    assert build_findings({}) == []
    assert build_findings({"personal_data_fields": [], "consent_signals": {"found": True}}) == []


def test_the_refs_are_stable_across_runs(example):
    again = findings_from_files(AGENT1, AGENT2)
    assert [f.finding_ref for f in again] == [f.finding_ref for f in example]
    assert [f.canonical() for f in again] == [f.canonical() for f in example]


def test_a_finding_survives_a_round_trip_through_a_dict(approved):
    for finding in approved:
        same = Finding.from_dict(json.loads(json.dumps(finding.as_dict())))
        assert same.as_dict() == finding.as_dict() and same.topics == finding.topics


def test_ref_of_falls_back_when_evidence_names_no_place():
    assert ref_of({"field": "email"}, "field") == "email"
    assert ref_of({"field": "email", "source": "a.py", "line": 0}, "field") == "email at a.py:0"
    assert ref_of({}, "field") == "unnamed"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))


# --------------------------------------------------------------------------
# Where a storage hint lives: read from Agent 1's regions, never from its prose
# --------------------------------------------------------------------------

def hint(regions, implication="", signal="AWS_REGION=eu-west-1", line=5):
    """A storage_hints entry as Agent 1 really writes one, contract addition five."""
    return {"signal": signal, "source": ".env.example", "line": line,
            "implication": implication, "regions": regions}


def fact(status, provider="aws", region="eu-west-1", detail=None):
    return {"region": region, "provider": provider, "status": status, "detail": detail}


@pytest.mark.parametrize("status, transfer", [
    ("not_in_kingdom", True),
    ("announced_not_live", True),      # an announced region is not an in-country region (Agent 1, E6)
    ("unknown", True),                 # over-inclusion is Agent 4's to filter; a missed instrument is nobody's
    ("in_kingdom", False),
])
def test_each_region_status_decides_whether_the_transfer_articles_apply(status, transfer):
    assert ("cross_border" in evidence_topics(hint([fact(status)]))) is transfer


def test_a_line_that_names_no_region_says_nothing_about_where_the_data_lives():
    """[] is Agent 1's answer that the line names no region, not a claim that it left the Kingdom."""
    assert "cross_border" not in evidence_topics(hint([], signal="S3_BUCKET=broken-shop-signups"))


def test_agent_1s_real_wording_reaches_the_transfer_articles():
    """The words Agent 1's prompt actually produces: 'outside Saudi Arabia', never 'outside the Kingdom'."""
    real = hint([fact("not_in_kingdom")],
                implication="The data is held outside Saudi Arabia in AWS region eu-west-1.")

    assert "cross_border" in evidence_topics(real)


def test_the_implication_sentence_is_not_read_at_all():
    """Prose the model wrote cannot decide an instrument: the regions say in the Kingdom, so it stays."""
    contradictory = hint([fact("in_kingdom", provider="gcp", region="me-central2", detail="Dammam")],
                         implication="The data is held outside the Kingdom.")

    assert "cross_border" not in evidence_topics(contradictory)


def test_a_provider_only_the_terraform_block_names_is_still_read():
    """The case recomputing from the signal alone would get wrong.

    Alibaba Cloud's me-central-1 is Riyadh; AWS's is the UAE. The region line names no provider, so
    resolving the signal on its own gives provider None and status unknown, which would cite the
    Transfer Regulation against a deployment that never leaves the Kingdom. Agent 1 read the
    provider from the enclosing Terraform block and carried the answer, so Agent 3 reads it.
    """
    in_riyadh = hint([fact("in_kingdom", provider="alibaba", region="me-central-1", detail="Riyadh")],
                     signal='  region = "me-central-1"')
    in_riyadh["source"] = "main.tf"

    assert "cross_border" not in evidence_topics(in_riyadh)
    # What resolving that signal on its own would have given instead, and what it would have cost:
    unresolved = {**in_riyadh, "regions": [fact("unknown", provider=None, region="me-central-1")]}
    assert "cross_border" in evidence_topics(unresolved)


def test_agent_1s_own_output_for_a_terraform_region_stays_in_the_kingdom():
    """The whole chain on a real scan, not a hand-built fact.

    tests/fixtures/agent1_terraform_region.json is scan_repo's own output for a repo holding

        provider "alicloud" {
          region = "me-central-1"
        }

    Agent 1 read the provider from the block and resolved the code to Alibaba Cloud's Riyadh
    region, in the Kingdom. The signal it carries is the bare `region = "me-central-1"` line, which
    on its own resolves to provider None and status unknown, so an agent that re-derived the facts
    would cite the Transfer Regulation against a deployment that never leaves the Kingdom.
    """
    [finding] = [f for f in build_findings(load_json(TERRAFORM)) if f.kind == "storage_hint"]

    assert finding.code_evidence[0]["regions"] == [
        {"region": "me-central-1", "provider": "alibaba", "status": "in_kingdom", "detail": "Riyadh"}]
    assert finding.topic == "storage" and "cross_border" not in finding.topics


def test_a_storage_hint_finding_takes_its_topic_from_the_regions():
    scan = {"storage_hints": [hint([fact("not_in_kingdom")])], "personal_data_fields": [],
            "third_party_sdks": [], "collection_endpoints": [], "consent_signals": {"found": True, "evidence": []}}

    [finding] = build_findings(scan)

    assert finding.topic == "cross_border"


# --------------------------------------------------------------------------
# Whether Agent 1's facts rule the Transfer Regulation out for a finding
# --------------------------------------------------------------------------

def storage_finding(regions, answers=()):
    finding = Finding("x at .env.example:5", "storage_hint", "storage", [hint(regions)])
    finding.answers = list(answers)
    return finding


def test_a_finding_whose_regions_are_all_in_the_kingdom_rules_out_a_transfer():
    assert stays_in_kingdom(storage_finding([fact("in_kingdom", "gcp", "me-central2", "Dammam")]))


@pytest.mark.parametrize("status", ["not_in_kingdom", "announced_not_live", "unknown"])
def test_a_finding_whose_regions_leave_the_kingdom_rules_nothing_out(status):
    assert not stays_in_kingdom(storage_finding([fact(status)]))


def test_a_finding_naming_no_region_rules_nothing_out():
    """[] says nothing about where the data lives, so the instrument stays available."""
    assert not stays_in_kingdom(storage_finding([]))


def test_a_finding_with_one_region_outside_rules_nothing_out():
    mixed = storage_finding([fact("in_kingdom", "gcp", "me-central2", "Dammam"), fact("not_in_kingdom")])

    assert not stays_in_kingdom(mixed)


def test_cross_border_raised_by_anything_else_rules_nothing_out():
    """An answer or a vendor guess can raise a transfer that the region facts know nothing about."""
    answered = storage_finding([fact("in_kingdom", "gcp", "me-central2", "Dammam")],
                               [{"id": "q.1", "question": "", "answer": "Outside Saudi Arabia",
                                 "value": "outside_saudi_arabia", "topic": "vendor_data_location"}])

    assert not stays_in_kingdom(answered)


# --------------------------------------------------------------------------
# A storage hint outranks the model's guess about the same provider
# --------------------------------------------------------------------------

def sdk_topics(package, data_leaves_country, hints, answers=()):
    scan = {"personal_data_fields": [], "collection_endpoints": [],
            "consent_signals": {"found": True, "evidence": []}, "storage_hints": list(hints),
            "third_party_sdks": [{"package": package, "source": "requirements.txt", "line": 5,
                                  "purpose_guess": "cloud_storage",
                                  "data_leaves_country": data_leaves_country}]}
    [sdk] = [f for f in build_findings(scan) if f.kind == "third_party_sdk"]
    sdk.answers = list(answers)
    return sdk.topics


def gcp(status, detail=None, line=7):
    return hint([fact(status, "gcp", "me-central2", detail)], signal="GCP_REGION=me-central2", line=line)


def test_a_vendor_whose_every_hint_is_in_the_kingdom_raises_no_transfer():
    """EXPECTED.md's hierarchy: the hint's region was resolved in Python, the guess was not."""
    assert "cross_border" not in sdk_topics("google-cloud-storage", "likely",
                                            [gcp("in_kingdom", "Dammam")])


def test_one_hint_outside_the_kingdom_keeps_the_transfer_question_open():
    assert "cross_border" in sdk_topics("google-cloud-storage", "likely", [gcp("not_in_kingdom")])


@pytest.mark.parametrize("status", ["not_in_kingdom", "announced_not_live", "unknown"])
def test_mixed_hints_for_one_provider_keep_the_transfer_question_open(status):
    mixed = [gcp("in_kingdom", "Dammam", line=7), gcp(status, line=8)]

    assert "cross_border" in sdk_topics("google-cloud-storage", "likely", mixed)


def test_a_vendor_no_hint_places_falls_back_to_its_own_signal():
    """No gcp hint at all, so nothing outranks the guess and it still raises the question."""
    assert "cross_border" in sdk_topics("google-cloud-storage", "likely",
                                        [hint([fact("in_kingdom", "aws", "me-central-1", "Riyadh")])])


def test_a_vendor_with_no_provider_of_its_own_is_never_placed():
    """Mixpanel has no region tables behind it, so no storage hint can speak for it."""
    assert "cross_border" in sdk_topics("mixpanel", "likely", [gcp("in_kingdom", "Dammam")])


def test_the_founders_answer_still_outranks_an_in_kingdom_hint():
    """A hint outranks the model's guess, not the people who run the system."""
    said_outside = [{"id": "vendor_data_location.item_1", "question": "", "answer": "Outside Saudi Arabia",
                     "value": "outside_saudi_arabia", "topic": "vendor_data_location"}]

    assert "cross_border" in sdk_topics("google-cloud-storage", "likely",
                                        [gcp("in_kingdom", "Dammam")], said_outside)


def sdk_finding(package, data_leaves_country, hints):
    scan = {"personal_data_fields": [], "collection_endpoints": [],
            "consent_signals": {"found": True, "evidence": []}, "storage_hints": list(hints),
            "third_party_sdks": [{"package": package, "source": "requirements.txt", "line": 5,
                                  "purpose_guess": "cloud_storage",
                                  "data_leaves_country": data_leaves_country}]}
    return next(f for f in build_findings(scan) if f.kind == "third_party_sdk")


def test_a_vendor_a_storage_hint_places_in_the_kingdom_rules_out_a_transfer():
    """The vendor carries no region of its own; the hint that places its provider speaks for it.

    Without this the topic is settled but the search is not, and the rewriter reading
    data_leaves_country "likely" pulls the Transfer Regulation back in anyway.
    """
    placed = sdk_finding("google-cloud-storage", "likely", [gcp("in_kingdom", "Dammam")])

    assert stays_in_kingdom(placed)


def test_a_vendor_no_hint_places_rules_nothing_out():
    assert not stays_in_kingdom(sdk_finding("mixpanel", "likely", [gcp("in_kingdom", "Dammam")]))


# --------------------------------------------------------------------------
# Each point cites the evidence Agents 1 and 2 wrote, instead of copying it
# --------------------------------------------------------------------------

def test_every_pointer_of_every_point_resolves_against_the_state():
    """Agent 2's rule, applied to Agent 3: a citation that does not land is not a citation."""
    from rag.pointers import unresolved

    state = load_json(APPROVED)

    for finding in build_findings(state):
        assert not unresolved(state, finding.evidence_pointers), finding.finding_ref


def test_a_field_point_cites_the_field_it_rests_on():
    from rag.pointers import resolve

    state = load_json(APPROVED)
    point = next(f for f in build_findings(state) if f.kind == "personal_data_field")

    [pointer] = point.evidence_pointers
    assert pointer["key"] == "personal_data_fields"
    assert resolve(state, pointer)["field"] == point.finding_ref.split(" at ")[0]


def test_an_endpoint_point_also_cites_the_fields_it_accepts():
    from rag.pointers import resolve

    state = load_json(APPROVED)
    point = next(f for f in build_findings(state) if f.kind == "collection_endpoint")

    keys = [pointer["key"] for pointer in point.evidence_pointers]
    assert keys[0] == "collection_endpoints"
    assert all(resolve(state, pointer) for pointer in point.evidence_pointers)


def test_the_no_consent_point_cites_the_key_it_rests_on():
    """It rests on consent_signals saying found is false, not on any line inside it."""
    scan = {"personal_data_fields": [], "third_party_sdks": [], "collection_endpoints": [],
            "storage_hints": [], "consent_signals": {"found": False, "evidence": [],
                                                     "searched_for": ["consent"]}}

    [point] = [f for f in build_findings(scan) if f.kind == "consent_signal"]

    assert point.evidence_pointers == [{"key": "consent_signals"}]


def test_an_answer_is_cited_by_its_part():
    from rag.pointers import resolve

    state = load_json(APPROVED)
    answered = [f for f in build_findings(state) if f.answers]
    assert answered, "the approved fixture carries answers"

    for point in answered:
        for answer in point.answers:
            assert answer["pointer"]["key"] == "answers"
            assert resolve(state, answer["pointer"])["part_id"] == answer["pointer"]["part_id"]
