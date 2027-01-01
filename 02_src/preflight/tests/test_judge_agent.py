"""judge/agent.py: run_judge on the states Agent 3 saved, and the checks the answer key requires of every run.

Nothing here reaches OpenAI: the gate answers over an httpx MockTransport. The states are the real appended ones, so
these run against exactly what Agent 4 will be given.
"""

import ast
import copy
import json
from pathlib import Path

import pytest

from judge import agent, gate, rules
from judge import wording as w
from judge_helpers import (KEY_JSON, KEY_MARKDOWN, OfflineJudge, REPOS, answer_key, expected,  # noqa: F401
                           load_state, matches_for, offline, points_of, reply, slug)
from rag.pointers import unresolved

BROKEN, CLEAN, FLASK = "broken_shop", "clean_shop", "flask_o_shop"

BASIS = "legal basis answered: contract_or_law"
BUCKET = "S3_BUCKET=broken-shop-signups at .env.example:6"
NATIONAL_ID = "national_id at models/user.py:12"
CLOUD_SQL = "CLOUD_SQL_INSTANCE=clean-shop-prod:me-central2:clean-shop-db at .env.example:6"

FINDING_KEYS = {"finding_ref", "verdict", "severity", "status", "searched_again", "summary", "basis", "rule",
                "articles", "articles_dropped", "evidence", "unclear_because", "resolve_by"}
ARTICLE_KEYS = {"match_id", "citation", "display", "why", "text"}


@pytest.fixture
def judged(offline):
    """judged(repo, **script) runs Agent 4 over a saved state with the gate answering from that script.

    The re-search loop is off here: it has its own file, test_judge_search.py, which stubs Agent 3's retrieval.
    These tests are about what the gate and the rules decide, and a point the gate empties should stay empty for
    them so the emptiness itself can be asserted.
    """
    def run(name: str, default=None, searching_off: bool = True, **script):
        state = load_state(name)
        fake = offline(**script) if default is None else offline(default=default, **script)
        return agent.run_judge(state, searching_off=searching_off), fake
    return run


def by_ref(state: dict) -> dict[str, dict]:
    return {finding["finding_ref"]: finding for finding in state["findings"]}


# ---------------------------------------------------------------------------
# Append-only
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", REPOS)
def test_agent_4_adds_three_keys_and_edits_none_of_the_seventeen(judged, name):
    before = load_state(name)

    after, _ = judged(name)

    assert set(after) - set(before) == set(agent.JUDGE_KEYS)
    assert {key: after[key] for key in before} == before


@pytest.mark.parametrize("name", REPOS)
def test_the_state_it_is_given_is_not_changed(judged, name):
    """Every agent returns a new state rather than editing the one it was handed."""
    given = load_state(name)
    untouched = copy.deepcopy(given)

    agent.run_judge(given)

    assert given == untouched


def test_a_state_agent_3_has_not_written_is_refused():
    with pytest.raises(ValueError, match="no legal_points"):
        agent.run_judge({"repo": {}, "personal_data_fields": []})


def test_a_state_that_already_has_findings_is_refused(judged):
    once, _ = judged(BROKEN)

    with pytest.raises(ValueError, match="runs once per state"):
        agent.run_judge(once)


def test_tracing_being_on_judges_nothing_and_says_so(monkeypatch, offline, caplog):
    """A tool's arguments here are the scan's findings and the founder's answers, which LangSmith would upload (C3)."""
    fake = offline()
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: True)

    with caplog.at_level("ERROR"):
        after = agent.run_judge(load_state(BROKEN))

    assert after["findings"] == []
    assert set(after["judge_status"]["points"].values()) == {agent.NOT_RUN}
    assert fake.requests == []
    assert "LangSmith tracing is on" in caplog.text


# ---------------------------------------------------------------------------
# One finding per point
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", REPOS)
def test_every_point_gets_exactly_one_finding_in_its_own_order(judged, name):
    after, _ = judged(name)

    refs = [point["finding_ref"] for point in after["legal_points"]]
    assert [finding["finding_ref"] for finding in after["findings"]][:len(refs)] == refs


@pytest.mark.parametrize("name", REPOS)
def test_the_only_finding_that_is_not_a_point_is_the_cross_border_one(judged, name):
    after, _ = judged(name)

    refs = {point["finding_ref"] for point in after["legal_points"]}
    extra = [finding["finding_ref"] for finding in after["findings"] if finding["finding_ref"] not in refs]
    assert extra in ([], [w.CROSS_BORDER_REF])


def test_only_the_in_kingdom_repo_gets_the_cross_border_finding(judged):
    counted = {}
    for name in REPOS:
        after, _ = judged(name)
        counted[name] = w.CROSS_BORDER_REF in by_ref(after)

    assert counted == {BROKEN: False, CLEAN: True, FLASK: False}


@pytest.mark.parametrize("name", REPOS)
def test_every_finding_has_exactly_the_contract_keys(judged, name):
    after, _ = judged(name)

    for finding in after["findings"]:
        assert set(finding) == FINDING_KEYS, finding["finding_ref"]
        for article in finding["articles"]:
            assert set(article) == ARTICLE_KEYS, finding["finding_ref"]
        assert set(finding["articles_dropped"][0]) == {"match_id", "display", "why"} \
            if finding["articles_dropped"] else True


# ---------------------------------------------------------------------------
# What the gate decides, and what it cannot
# ---------------------------------------------------------------------------

def test_an_article_the_gate_drops_does_not_support_the_verdict(judged):
    matches = matches_for(load_state(BROKEN), NATIONAL_ID)
    keeps = {matches[1]["id"]}

    after, _ = judged(BROKEN, default=reply(matches, applies=keeps))

    finding = by_ref(after)[NATIONAL_ID]
    assert [article["match_id"] for article in finding["articles"]] == [matches[1]["id"]]
    assert len(finding["articles_dropped"]) == len(matches) - 1
    assert finding["status"] == agent.JUDGED


def test_a_point_the_gate_empties_is_unclear_and_never_anything_else(judged):
    """An empty gate says something about our retrieval. It says nothing about the founder."""
    after, _ = judged(BROKEN, default=lambda payload: reply(
        [{"id": article["id"], "display": ""} for article in payload["articles"]],
        applies=False, verdict="satisfied", because=None))

    for finding in after["findings"]:
        if finding["basis"] == "rule":
            continue
        assert finding["status"] == agent.NO_ARTICLES
        assert finding["verdict"] == w.UNCLEAR
        assert finding["articles"] == []
        assert finding["unclear_because"]


def test_a_point_the_gate_empties_keeps_the_severity_its_own_facts_earn(judged):
    after, _ = judged(BROKEN, default=lambda payload: reply(
        [{"id": article["id"], "display": ""} for article in payload["articles"]], applies=False))

    assert by_ref(after)[NATIONAL_ID]["severity"] == w.HIGH
    assert by_ref(after)["mixpanel at requirements.txt:4"]["severity"] == w.HIGH


def test_a_point_that_arrived_with_no_article_at_all_is_not_asked_about(judged):
    """legal_unmatched is empty on all three fixtures, so this is proved by taking a point's matches away."""
    state = load_state(BROKEN)
    state["legal_matches"] = [m for m in state["legal_matches"] if m["finding_ref"] != BUCKET]

    from judge_helpers import OfflineJudge as Judge
    fake = Judge(default=lambda payload: reply([{"id": a["id"], "display": ""} for a in payload["articles"]]))
    gate.make_client, before = fake.client, gate.make_client
    try:
        after = agent.run_judge(state, searching_off=True)
    finally:
        gate.make_client = before


    assert by_ref(after)[BUCKET]["status"] == agent.NO_ARTICLES
    assert BUCKET not in [payload["point"]["finding_ref"] for payload in fake.payloads]


def test_a_failed_point_costs_only_itself(judged, caplog):
    with caplog.at_level("ERROR"):
        after, _ = judged(BROKEN, **{slug(NATIONAL_ID): (400, {"error": {"message": "no"}})})

    finding = by_ref(after)[NATIONAL_ID]
    assert finding["status"] == agent.FAILED
    assert finding["verdict"] == w.UNCLEAR and finding["severity"] == w.HIGH
    assert finding["summary"] == w.FAILED_SUMMARY
    assert [f["status"] for f in after["findings"] if f["finding_ref"] != NATIONAL_ID].count(agent.FAILED) == 0
    assert "judging" in caplog.text


# ---------------------------------------------------------------------------
# The curated point, and the rules that override the model
# ---------------------------------------------------------------------------

def test_a_curated_article_is_kept_whatever_the_gate_says(judged):
    """It was looked up from the founder's own answer and checked by hand against the indexed chunks, because a
    search written from the scan's evidence cannot be relied on to find the ground they claimed."""
    after, _ = judged(CLEAN, default=lambda payload: reply(
        [{"id": a["id"], "display": ""} for a in payload["articles"]], applies=False))

    finding = by_ref(after)["legal basis answered: consent"]
    assert [article["citation"]["article"] for article in finding["articles"]] == [5, 11]
    assert finding["articles_dropped"] == []
    assert finding["status"] == agent.JUDGED
    assert all(article["why"] == w.CURATED_WHY for article in finding["articles"])


def test_the_rule_overrides_whatever_the_model_said(judged):
    after, _ = judged(BROKEN, default=lambda payload: reply(
        [{"id": a["id"], "display": ""} for a in payload["articles"]], verdict="satisfied", because=None))

    finding = by_ref(after)[BASIS]
    assert finding["verdict"] == w.VIOLATED and finding["severity"] == w.HIGH
    assert finding["basis"] == "rule" and finding["rule"] == w.RULE_PURPOSE_BEYOND_BASIS
    assert finding["resolve_by"] is None


def test_the_rules_article_replaces_the_curated_one_rather_than_repeating_it(judged):
    """purpose_beyond_basis cites LAW 6(2), which is also the curated article for that same answer."""
    after, _ = judged(BROKEN)

    finding = by_ref(after)[BASIS]
    assert [article["citation"] for article in finding["articles"]] == [{"doc": "LAW", "article": 6, "paragraph": 2}]
    assert finding["articles"][0]["why"] == w.RULE_WHYS[w.RULE_PURPOSE_BEYOND_BASIS]


def test_no_rule_fires_where_the_basis_covers_every_use(judged):
    for name in (CLEAN, FLASK):
        after, _ = judged(name)
        assert [f for f in after["findings"] if f["basis"] == "rule" and f["rule"] != w.RULE_REGIONS_IN_KINGDOM] == []


# ---------------------------------------------------------------------------
# resolve_by and the verdicts' own shape
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", REPOS)
def test_every_unclear_carries_a_fact_and_nothing_else_does(judged, name):
    after, _ = judged(name)

    for finding in after["findings"]:
        if finding["verdict"] == w.UNCLEAR:
            assert finding["resolve_by"] and finding["resolve_by"]["fact"], finding["finding_ref"]
            assert finding["unclear_because"], finding["finding_ref"]
        else:
            assert finding["resolve_by"] is None and finding["unclear_because"] == []


RECORDS_DUTY = {("LAW", 31), ("IR", 33)}


@pytest.mark.parametrize("name", REPOS)
def test_no_point_is_low_even_when_the_records_duty_is_all_that_survives(judged, name):
    """Severity comes only from the point's own facts. The gate here keeps nothing
    but the records-of-processing duty, the one kind that rated a point low until that day: clean_shop's GCS_BUCKET
    was low in five runs of five that way. Every point is now high, medium or none."""
    records = {match["id"] for match in load_state(name)["legal_matches"]
               if (match["citation"]["doc"], match["citation"]["article"]) in RECORDS_DUTY}
    after, _ = judged(name, default=lambda payload: reply(
        [{"id": a["id"], "display": ""} for a in payload["articles"]],
        applies={a["id"] for a in payload["articles"]} & records))

    assert {finding["severity"] for finding in after["findings"]} <= {w.HIGH, w.MEDIUM, w.NONE}
    if name == CLEAN:
        bucket = by_ref(after)["GCS_BUCKET=clean-shop-consent-receipts at .env.example:8"]
        assert (bucket["resolve_by"]["kind"], bucket["severity"]) == (w.RECORD_OF_PROCESSING, w.MEDIUM)


@pytest.mark.parametrize("name", REPOS)
def test_satisfied_and_only_satisfied_has_no_severity(judged, name):
    after, _ = judged(name, default=lambda payload: reply(
        [{"id": a["id"], "display": ""} for a in payload["articles"]], verdict="satisfied", because=None))

    for finding in after["findings"]:
        assert (finding["severity"] == w.NONE) == (finding["verdict"] == w.SATISFIED), finding["finding_ref"]


# ---------------------------------------------------------------------------
# judge_status
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", REPOS)
def test_a_findings_own_status_and_judge_status_never_disagree(judged, name):
    after, _ = judged(name)

    said = after["judge_status"]["points"]
    for finding in after["findings"]:
        if finding["finding_ref"] in said:
            assert finding["status"] == said[finding["finding_ref"]], finding["finding_ref"]


@pytest.mark.parametrize("name", REPOS)
def test_judge_status_covers_every_point_and_counts_what_the_gate_did(judged, name):
    after, _ = judged(name)

    status = after["judge_status"]
    assert set(status["points"]) == {point["finding_ref"] for point in after["legal_points"]}
    assert status["model"] == "gpt-5.6-luna"
    assert status["articles_kept"] == sum(len(f["articles"]) for f in after["findings"])
    assert status["articles_dropped"] == sum(len(f["articles_dropped"]) for f in after["findings"])
    assert status["index_chunks_hash"] == after["legal_retrieval"]["index_chunks_hash"]
    assert status["searches"] == {"points_retried": 0, "attempts": 0, "points_rescued": 0}


@pytest.mark.parametrize("name", REPOS)
def test_no_point_is_searched_again_when_there_is_nothing_to_search_for(judged, name):
    """Every point here ends with an article that applies, so the loop has nothing to do and records nothing."""
    after, _ = judged(name)

    assert after["judge_searches"] == []
    assert after["judge_status"]["searches"] == {"points_retried": 0, "attempts": 0, "points_rescued": 0}
    assert all(finding["searched_again"] == 0 for finding in after["findings"])


# ---------------------------------------------------------------------------
# The checklist the answer key requires of every run
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", REPOS)
def test_every_cited_article_was_delivered_for_that_point_or_looked_up_by_a_rule(judged, name):
    after, _ = judged(name)

    for finding in after["findings"]:
        delivered = {match["id"] for match in after["legal_matches"]
                     if match["finding_ref"] == finding["finding_ref"]}
        for article in finding["articles"]:
            assert article["match_id"] in delivered or article["match_id"] is None, finding["finding_ref"]
            if article["match_id"] is None:
                assert finding["basis"] == "rule" or finding["finding_ref"] == w.CROSS_BORDER_REF


@pytest.mark.parametrize("name", REPOS)
def test_every_evidence_pointer_resolves(judged, name):
    after, _ = judged(name)

    for finding in after["findings"]:
        assert unresolved(after, finding["evidence"]) == [], finding["finding_ref"]
        if finding["resolve_by"] and finding["resolve_by"]["about"]:
            assert unresolved(after, [finding["resolve_by"]["about"]]) == [], finding["finding_ref"]


@pytest.mark.parametrize("name", REPOS)
def test_nothing_calls_a_national_id_sensitive_data(judged, name):
    """Article 1's Sensitive Data list has never contained identifiers. A national ID is high severity under its own
    trigger, and calling it Sensitive Data would also rule out a legal basis the Law allows."""
    after, _ = judged(name)

    for finding in after["findings"]:
        if rules.sensitive_fields(after):
            continue
        written = " ".join([finding["summary"], *finding["unclear_because"],
                            *(article["why"] for article in finding["articles"])])
        assert w.SENSITIVE_DATA_PHRASE not in written.lower(), finding["finding_ref"]


def test_an_in_kingdom_summary_names_the_city_and_the_kingdom(judged):
    """A founder must never read "unclear" on such a point as doubt about where their data is."""
    after, _ = judged(CLEAN)

    for finding in after["findings"]:
        point = points_of(after).get(finding["finding_ref"])
        city = gate.in_kingdom_city(point, after) if point else ""
        if city:
            assert city in finding["summary"], finding["finding_ref"]
            assert w.IN_KINGDOM_PHRASE.lower() in finding["summary"].lower(), finding["finding_ref"]
    assert any(gate.in_kingdom_city(point, after) for point in after["legal_points"])


@pytest.mark.parametrize("name", REPOS)
def test_nothing_agent_4_wrote_holds_a_secret(judged, name):
    from scanner import redact
    after, _ = judged(name)

    assert redact.unredacted({key: after[key] for key in agent.JUDGE_KEYS}) == []


# ---------------------------------------------------------------------------
# The answer key, and what it may not disagree with
# ---------------------------------------------------------------------------

def test_the_answer_key_is_signed():
    """The scorer refuses an unsigned key, so a label edited later shows up rather than moving the numbers quietly."""
    key = answer_key()

    assert key["verified_by"] == ["Mohannad"] and key["signed_off"] == "2026-09-22"
    assert key["written_before_code"] is True


def test_the_answer_key_names_every_point_of_every_repo():
    key = answer_key()

    for name in REPOS:
        state = load_state(name)
        named = {point["finding_ref"] for point in key["repos"][name]["points"]}
        assert {point["finding_ref"] for point in state["legal_points"]} <= named, name


def test_the_answer_keys_two_copies_agree():
    """EXPECTED_VERDICTS.md is the record that was signed; the JSON is what the scorer reads."""
    key, prose = answer_key(), KEY_MARKDOWN.read_text(encoding="utf-8")

    for name, repo in key["repos"].items():
        assert repo["launch_verdict"] in prose, name
        counts = repo["counts"]
        assert f"{counts['violated']} / {counts['unclear']} / {counts['satisfied']}" in prose, name
        assert f"{counts['high']} / {counts['medium']} / {counts['low']} / {counts['none']}" in prose, name


@pytest.mark.parametrize("name", REPOS)
def test_the_key_and_the_state_agree_on_what_a_verdict_may_be(name):
    for point in answer_key()["repos"][name]["points"]:
        assert point["verdict"] in w.VERDICTS
        assert point["severity"] in w.SEVERITIES
        assert (point["severity"] == w.NONE) == (point["verdict"] == w.SATISFIED)
        assert point["resolve_by"] in (None, *w.RESOLVE_FACTS)


def test_clean_shop_can_never_be_told_it_is_not_ready_to_launch():
    """Structural, not a prediction: nothing in that repo can reach a high severity, so no violation can either."""
    state = load_state(CLEAN)

    assert [point["finding_ref"] for point in state["legal_points"]
            if rules.severity(point, state, w.VIOLATED) == w.HIGH] == []
    assert answer_key()["repos"][CLEAN]["launch_verdict"] != "Not ready to launch"


# ---------------------------------------------------------------------------
# C4': what Agent 4 may import, and what the scanning pipeline may not
# ---------------------------------------------------------------------------

AGENT_3_ONLY = {"numpy", "faiss", "jsonschema", "rag"}
NETWORK_AND_PROCESS_MODULES = {"subprocess", "socket", "ssl", "urllib", "http", "httpx", "requests", "ftplib",
                               "smtplib", "xmlrpc", "multiprocessing", "asyncio", "webbrowser", "pty", "git",
                               "pygit2", "dulwich"}


def imports_of(folder: Path) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for module in sorted(folder.glob("*.py")):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                found.setdefault(name.split(".")[0], set()).add(module.name)
    return found


@pytest.mark.parametrize("package", ["scanner", "clarify"])
def test_the_scanning_pipeline_still_imports_none_of_agent_3s_stack(package):
    """C4' scopes C4's guarantee to the scanning pipeline and makes it a test, rather than resting on a venv that
    happens not to hold more. Agent 4 declares the seven packages; scanner/ and clarify/ still declare four."""
    imported = imports_of(Path(agent.__file__).resolve().parent.parent / package)

    assert {name: files for name, files in imported.items() if name in AGENT_3_ONLY} == {}


def test_agent_4_imports_agent_3_in_two_places_and_for_two_reasons():
    """rules.py takes the two modules that need nothing but the standard library: rag.pointers, the one resolver,
    and rag.corpus.get_article, which is how LAW 29 is cited when Agent 3's own scope means it delivered none.
    search.py takes the retrieval path itself, which is the whole point of the re-search loop: Agent 3's search,
    not a second one, so every scope applies because it is the same code."""
    imported = imports_of(Path(agent.__file__).resolve().parent)

    assert imported["rag"] == {"rules.py", "search.py"}
    assert {name: files for name, files in imported.items()
            if name in AGENT_3_ONLY - {"rag"}} == {}        # numpy and faiss arrive through rag, never directly


def test_agent_3s_retrieval_is_imported_inside_the_functions_that_use_it():
    """It pulls numpy, faiss and the embedding stack, which C4' admits for judge/ and nothing else. Importing it
    lazily means a run that never re-searches never loads it, and a test that stubs the search needs none of it."""
    source = (Path(agent.__file__).resolve().parent / "search.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    at_module_level = {node.module.split(".")[0] for node in tree.body
                       if isinstance(node, ast.ImportFrom) and node.module}
    assert "rag" not in at_module_level
    assert any(isinstance(node, ast.ImportFrom) and (node.module or "").startswith("rag")
               for node in ast.walk(tree))


def test_agent_4_reaches_the_network_only_through_the_one_client():
    """openai belongs to gate.py and search.py, which asks for its client through gate.make_client, and nothing
    under judge/ starts a process or opens a socket of its own."""
    imported = imports_of(Path(agent.__file__).resolve().parent)

    assert imported["openai"] == {"gate.py", "search.py"}
    assert imported["langchain_core"] == {"agent.py"}       # behind the tracing guard
    assert {name: files for name, files in imported.items()
            if name in NETWORK_AND_PROCESS_MODULES} == {}


def test_pymupdf_is_the_data_preparation_scripts_alone():
    """The root requirements.txt pins PyMuPDF for one job, rebuilding agent3/data/ from the PDFs. No agent, command,
    web module or other script imports it, so nothing a founder runs needs it."""
    preflight = Path(agent.__file__).resolve().parent.parent
    agent_3 = preflight.parent / "agent3"
    folders = [preflight, *(preflight / name for name in ("scanner", "clarify", "judge", "advise", "web")),
               agent_3, agent_3 / "rag", agent_3 / "scripts"]
    importers = {f"{folder.name}/{module}" for folder in folders for name, modules in imports_of(folder).items()
                 if name in {"pymupdf", "fitz"} for module in modules}

    assert importers == {"agent3/data_preparation.py"}


# ---------------------------------------------------------------------------
# The rules that decide one point from the founder's own answers
# ---------------------------------------------------------------------------

DOCTORS = "POST /doctors at main.py:92"
CONSENT = "no consent mechanism found"
MIXPANEL = "mixpanel at requirements.txt:4"


def hospital_management() -> dict:
    from judge_helpers import PROJECT
    path = PROJECT / "tests" / "fixtures" / "hospital_management" / "hospital_management.agent3.json"
    return json.loads(path.read_text(encoding="utf-8"))


def says(verdict: str, applies: bool = True):
    """A gate reply giving this verdict on whatever it was sent."""
    def build(payload: dict) -> dict:
        return {"articles": [{"id": article["id"], "applies": applies, "why": "It binds here."}
                             for article in payload["articles"]],
                "verdict": verdict, "summary": "Your code does this.",
                "unclear_because": ["The evidence does not settle it."] if verdict == w.UNCLEAR else []}
    return build


@pytest.mark.parametrize("model_said", [w.UNCLEAR, w.SATISFIED])
def test_the_hospital_route_its_founder_says_is_unprotected_is_violated_whatever_the_model_said(offline, model_said):
    """The hospital-management key's point 12, which every one of five runs left unclear."""
    offline(**{slug(DOCTORS): says(model_said)})

    after = agent.run_judge(hospital_management(), searching_off=True)

    doctors = by_ref(after)[DOCTORS]
    assert (doctors["verdict"], doctors["severity"], doctors["basis"], doctors["rule"]) == (
        w.VIOLATED, w.MEDIUM, "rule", w.RULE_ROUTE_NOT_PROTECTED)
    cited = [(a["citation"]["doc"], a["citation"]["article"]) for a in doctors["articles"]]
    assert ("LAW", 19) in cited and ("IR", 23) in cited
    assert doctors["unclear_because"] == [] and doctors["resolve_by"] is None
    assert after["judge_status"]["points"][DOCTORS] == doctors["status"] == agent.JUDGED


def test_a_route_the_gate_emptied_is_judged_once_the_rule_cites_its_articles(offline):
    """Nothing Agent 3 delivered applied, and the rule's own articles are what the point is judged on: no re-search."""
    offline(**{slug(DOCTORS): says(w.UNCLEAR, applies=False)})

    after = agent.run_judge(hospital_management(), searching_off=False)

    doctors = by_ref(after)[DOCTORS]
    assert (doctors["verdict"], doctors["status"], doctors["searched_again"]) == (w.VIOLATED, agent.JUDGED, 0)
    assert [(a["citation"]["doc"], a["citation"]["article"]) for a in doctors["articles"]] == [("LAW", 19), ("IR", 23)]
    assert not [record for record in after["judge_searches"] if record["finding_ref"] == DOCTORS]


@pytest.mark.parametrize("model_said, verdict", [(w.VIOLATED, w.UNCLEAR), (w.SATISFIED, w.SATISFIED),
                                                 (w.UNCLEAR, w.UNCLEAR)])
def test_consent_is_never_violated_under_a_contract_basis(judged, model_said, verdict):
    """A cap only takes a violation back to unclear, and says why; it never overrides another verdict."""
    after, _ = judged(FLASK, **{slug(CONSENT): says(model_said)})

    consent = by_ref(after)[CONSENT]
    assert consent["verdict"] == verdict
    if model_said == w.VIOLATED:
        assert (consent["basis"], consent["rule"]) == ("rule", w.RULE_CONSENT_NOT_THE_BASIS)
        assert consent["unclear_because"] and "not a breach" in consent["unclear_because"][0]
        assert consent["resolve_by"] and consent["severity"] == w.MEDIUM
    else:
        assert consent["basis"] == "model"


def test_a_vendor_the_founder_says_gets_no_personal_data_is_satisfied(offline):
    state = load_state(BROKEN)
    for answer in state["answers"]:
        if answer["question_id"] == "vendor_data_location":
            answer["parts"][0].update(choice="no_personal_data", text="")
    offline()

    after = agent.run_judge(state, searching_off=True)

    mixpanel = by_ref(after)[MIXPANEL]
    assert (mixpanel["verdict"], mixpanel["severity"], mixpanel["rule"]) == (
        w.SATISFIED, w.NONE, w.RULE_VENDOR_NO_PERSONAL_DATA)
    assert mixpanel["resolve_by"] is None and mixpanel["unclear_because"] == []


def test_a_finding_a_basis_rule_decided_is_never_decided_again():
    state = load_state(BROKEN)
    consent = points_of(state)[CONSENT]
    decided = {"finding_ref": CONSENT, "verdict": w.VIOLATED, "severity": w.HIGH, "status": agent.JUDGED,
               "basis": "rule", "rule": w.RULE_PURPOSE_BEYOND_BASIS, "articles": [], "summary": "",
               "unclear_because": [], "resolve_by": None, "evidence": []}
    assert agent.with_point_rule(decided, consent, state) is decided


# ---------------------------------------------------------------------------
# A point Agent 3 found nothing for
# ---------------------------------------------------------------------------

def unmatched(state: dict, *refs: str) -> dict:
    """The state as Agent 3 writes it when nothing it retrieved for these points cleared the floor: each named in
    legal_unmatched, and in neither legal_points nor legal_matches."""
    moved = copy.deepcopy(state)
    moved["legal_points"] = [point for point in moved["legal_points"] if point["finding_ref"] not in refs]
    moved["legal_matches"] = [match for match in moved["legal_matches"] if match["finding_ref"] not in refs]
    moved["legal_unmatched"] = list(refs)
    return moved


def test_a_point_agent_3_found_nothing_for_is_judged_like_one_that_arrived_with_no_article(offline):
    """Named in legal_unmatched, it still becomes a finding, and so never leaves the report."""
    state = load_state(BROKEN)
    point = points_of(state)[NATIONAL_ID]
    fake = offline()

    after = agent.run_judge(unmatched(state, NATIONAL_ID), searching_off=True)

    finding = by_ref(after)[NATIONAL_ID]
    assert (finding["verdict"], finding["severity"], finding["status"]) == (w.UNCLEAR, w.HIGH, agent.NO_ARTICLES)
    assert finding["severity"] == rules.severity(point, state, w.UNCLEAR)          # its own facts, as before
    assert finding["evidence"] == point["evidence"] and finding["articles"] == []   # rebuilt as Agent 3 built it
    assert finding["resolve_by"] and finding["summary"] == w.NO_ARTICLES_SUMMARY
    assert after["judge_status"]["points"][NATIONAL_ID] == agent.NO_ARTICLES
    assert [f["finding_ref"] for f in after["findings"]][-1] == NATIONAL_ID        # after Agent 3's own points
    assert NATIONAL_ID not in [payload["point"]["finding_ref"] for payload in fake.payloads]
    assert "legal_points" in after and NATIONAL_ID not in points_of(after)            # Agent 3's key is not edited


def test_a_point_agent_3_found_nothing_for_is_searched_again(offline, monkeypatch):
    from judge import search
    searched = []

    def research(finding, point, state, client):
        searched.append((finding["finding_ref"], point["kind"], point["evidence"]))
        return [], []

    monkeypatch.setattr(search, "research", research)
    offline()
    state = load_state(BROKEN)

    after = agent.run_judge(unmatched(state, NATIONAL_ID))

    assert searched == [(NATIONAL_ID, points_of(state)[NATIONAL_ID]["kind"], points_of(state)[NATIONAL_ID]["evidence"])]
    assert by_ref(after)[NATIONAL_ID]["status"] == agent.NO_ARTICLES


def test_a_point_agent_3_found_nothing_for_holds_back_the_all_clear(offline):
    """The false all-clear direction. With broken_shop's national ID as its only point, and that point unmatched, the
    Judge read no point at all and Agent 5 said "No major issues found"; now the point is judged, at its high."""
    from advise import wording as advice
    from advise.agent import run_advisor
    only = copy.deepcopy(load_state(BROKEN))
    only["legal_points"], only["legal_matches"], only["legal_unmatched"] = [], [], []
    offline()

    as_before = run_advisor(agent.run_judge(copy.deepcopy(only), searching_off=True))
    only["legal_unmatched"] = [NATIONAL_ID]
    now = run_advisor(agent.run_judge(only, searching_off=True))

    assert as_before["verdict"] == advice.NO_MAJOR_ISSUES
    assert now["verdict"] == advice.REVIEW
    assert [action["finding_refs"] for action in now["action_plan"]] == [[NATIONAL_ID]]


def test_a_name_the_state_no_longer_builds_is_recorded_as_failed_and_never_reads_as_clean(offline, caplog):
    from advise import wording as advice
    from advise.agent import run_advisor
    state = load_state(BROKEN)
    state["legal_points"], state["legal_matches"], state["legal_unmatched"] = [], [], ["nothing at nowhere.py:1"]
    offline()

    with caplog.at_level("ERROR"):
        after = agent.run_judge(state, searching_off=True)

    assert after["judge_status"]["points"] == {"nothing at nowhere.py:1": agent.FAILED}
    assert after["findings"] == []
    assert "no longer builds it" in caplog.text
    assert run_advisor(after)["verdict"] == advice.REVIEW


def test_tracing_being_on_names_an_unmatched_point_as_not_run_too(monkeypatch, offline):
    offline()
    monkeypatch.setattr(agent, "_tracing_v2_is_enabled", lambda: True)

    after = agent.run_judge(unmatched(load_state(BROKEN), NATIONAL_ID))

    assert after["judge_status"]["points"][NATIONAL_ID] == agent.NOT_RUN


def test_no_saved_state_has_a_point_agent_3_found_nothing_for():
    """So on every saved state the Judge reads exactly the points it always read, and nothing it measured moves."""
    from judge import search
    from judge_helpers import EVALUATION, PROJECT, SCORED
    places = [EVALUATION, SCORED.parent, PROJECT / "tests" / "fixtures"]
    states = [json.loads(path.read_text(encoding="utf-8")) for place in places for path in sorted(place.rglob("*.json"))]
    with_agent_3 = [state for state in states if isinstance(state, dict) and "legal_points" in state]

    assert len(with_agent_3) >= 93
    assert all(search.unmatched_points(state) == ([], []) for state in with_agent_3)


@pytest.mark.parametrize("code, said", [("insufficient_quota", "the OpenAI account has no credit left"),
                                        ("project_spend_limit_exceeded",
                                         "the OpenAI project has reached its spending limit")])
def test_an_account_that_cant_pay_fails_each_point_in_plain_words_after_the_usual_retries(judged, caplog, code, said):
    """No credit, or the project's spend limit: retried like any rate limit, then
    named for what it is."""
    refused = (429, {"error": {"message": "The account can't pay for this request.", "type": "insufficient_quota",
                               "param": None, "code": code}})

    with caplog.at_level("ERROR"):
        after, fake = judged(BROKEN, default=refused)

    points = load_state(BROKEN)["legal_points"]
    assert set(after["judge_status"]["points"].values()) == {agent.FAILED}
    assert len(fake.requests) == len(points) * gate.MAX_ATTEMPTS
    assert caplog.text.count(said) == len(points)
