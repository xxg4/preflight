"""judge/rules.py: everything Agent 4 decides in Python, on the states Agent 3 saved.

No model call reaches any of this. Expected values are copied from EXPECTED_VERDICTS.md, which was signed before any
of Agent 4 was written, and from the fixtures themselves; nothing here is computed by Agent 4 and asserted against
itself.
"""

import copy
import inspect
import re

import pytest

from judge import rules
from judge import wording as w
from judge_helpers import load_state, matches_for, points_of

BROKEN, CLEAN, FLASK = "broken_shop", "clean_shop", "flask_o_shop"


@pytest.fixture(scope="module")
def states() -> dict:
    return {name: load_state(name) for name in (BROKEN, CLEAN, FLASK)}


def point(states, name: str, starts: str) -> dict:
    """The one legal point of a repo whose finding_ref starts with this."""
    found = [p for p in states[name]["legal_points"] if p["finding_ref"].startswith(starts)]
    assert len(found) == 1, f"{starts!r} names {len(found)} points in {name}"
    return found[0]


def kept(states, name: str, ref: str) -> list[dict]:
    """Every article Agent 3 delivered for a point, shaped as the gate would keep them."""
    return [{"match_id": m["id"], "citation": m["citation"], "display": m["display"], "why": "", "text": ""}
            for m in matches_for(states[name], ref)]


# ---------------------------------------------------------------------------
# Reading the founder's answers
# ---------------------------------------------------------------------------

def test_the_legal_basis_is_the_founders_own_choice(states):
    assert rules.legal_basis(states[BROKEN]) == "contract_or_law"
    assert rules.legal_basis(states[CLEAN]) == "consent"
    assert rules.legal_basis(states[FLASK]) == "contract_or_law"


def test_a_state_with_no_answers_has_no_legal_basis(states):
    bare = copy.deepcopy(states[BROKEN])
    bare["answers"] = []

    assert rules.legal_basis(bare) == ""


def test_an_unanswered_part_is_not_an_answer(states):
    """broken_shop's retention_period was skipped, and a skipped part is unanswered, never an empty answer."""
    assert rules.answered(states[BROKEN], "processing_basics", "retention_period") is None
    assert rules.answered(states[BROKEN], "processing_basics", "legal_basis")["choice"] == "contract_or_law"


def test_vendor_answers_are_found_through_the_questions_own_pointers(states):
    """Each part of the vendor question points at the third_party_sdks item it asks about."""
    assert {index: given["choice"] for index, given in rules.vendor_answers(states[BROKEN]).items()} == \
        {0: "outside_saudi_arabia"}
    assert {index: given["choice"] for index, given in rules.vendor_answers(states[FLASK]).items()} == \
        {0: "outside_saudi_arabia", 1: "outside_saudi_arabia"}
    assert rules.vendor_answers(states[CLEAN]) == {}  # not_triggered: the me-central2 hints anchor the vendor


# ---------------------------------------------------------------------------
# A national ID is not the Law's Sensitive Data
# ---------------------------------------------------------------------------

def test_a_national_id_is_not_the_laws_sensitive_data(states):
    """Article 1's list has never contained identifiers, so sensitive_identifier is not Sensitive Data.

    It is still high severity, under its own trigger. Reading category alone the other way round -- treating a
    national ID as Sensitive Data -- would make legitimate interest unavailable to a founder the Law allows it to.
    """
    national_id = states[BROKEN]["personal_data_fields"][2]
    assert national_id["field"] == "national_id" and national_id["category"] == "sensitive_identifier"

    assert rules.is_sensitive_data(national_id) is False
    assert rules.sensitive_fields(states[BROKEN]) == []


@pytest.mark.parametrize("category", ["health", "biometric"])
def test_the_laws_categories_are_sensitive_data(category):
    assert rules.is_sensitive_data({"field": "notes", "category": category}) is True


@pytest.mark.parametrize("field", ["religion", "criminal_record", "has_disability", "patient_diagnosis"])
def test_a_sensitive_name_is_sensitive_data_whatever_its_category(field):
    """INTERIM until step 2 adds ethnic_origin, belief and criminal_record: such a column can only be labelled other,
    so reading the category alone would miss exactly the Sensitive Data that rules legitimate interest out."""
    assert rules.is_sensitive_data({"field": field, "category": "other"}) is True


@pytest.mark.parametrize("field", ["email", "phone", "national_id", "iqama_number", "date_of_birth"])
def test_an_ordinary_identifier_is_not_sensitive_data(field):
    assert rules.is_sensitive_data({"field": field, "category": "identifier"}) is False


# ---------------------------------------------------------------------------
# Does this point's data leave the Kingdom?
# ---------------------------------------------------------------------------

def test_a_region_on_the_points_own_line_places_it(states):
    hint = point(states, BROKEN, "AWS_REGION=eu-west-1")

    assert rules.leaves_kingdom(hint, states[BROKEN]) is True


def test_the_founders_own_answer_places_a_vendor_no_hint_anchors(states):
    """mixpanel leaves no storage hint to place it, so the founder's answer is the only evidence there is."""
    assert rules.leaves_kingdom(point(states, BROKEN, "mixpanel at"), states[BROKEN]) is True
    assert rules.leaves_kingdom(point(states, FLASK, "stripe at Pipfile"), states[FLASK]) is True


def test_a_storage_hint_places_a_vendors_provider_when_no_one_asked(states):
    """boto3 was never asked about, because eu-west-1 hints anchor AWS. Those hints are what place it."""
    assert rules.vendor_answers(states[BROKEN]).get(1) is None
    assert rules.leaves_kingdom(point(states, BROKEN, "boto3 at"), states[BROKEN]) is True


def test_an_in_kingdom_hint_keeps_a_vendor_in_the_kingdom_whatever_the_model_guessed(states):
    """data_leaves_country is likely for google-cloud-storage, and the me-central2 hints win: the region was resolved
    in Python from a real line, and the label is the model's judgment of a vendor (EXPECTED.md, Known limits)."""
    sdk = states[CLEAN]["third_party_sdks"][0]
    assert sdk["package"] == "google-cloud-storage" and sdk["data_leaves_country"] == "likely"

    assert rules.placed_outside(states[CLEAN], "gcp") is False
    assert rules.leaves_kingdom(point(states, CLEAN, "google-cloud-storage"), states[CLEAN]) is False


def test_a_line_that_names_no_region_places_nothing(states):
    """An empty regions list is an answer -- the line names no region -- and not a transfer (E6)."""
    assert rules.leaves_kingdom(point(states, BROKEN, "S3_BUCKET="), states[BROKEN]) is False


def test_an_article_about_transfer_does_not_make_a_field_leave_the_kingdom(states):
    """Flask-O-shop's phone column drew LAW 29(1). Severity reads the point's facts, never the articles sent."""
    assert any(match["display"].startswith("PDPL Law, Article 29")
               for match in matches_for(states[FLASK], "phone at app/db_models.py:12"))

    assert rules.leaves_kingdom(point(states, FLASK, "phone at"), states[FLASK]) is False


# ---------------------------------------------------------------------------
# Severity
# ---------------------------------------------------------------------------

def test_severity_is_none_only_when_the_point_is_satisfied(states):
    field = point(states, BROKEN, "national_id")

    assert rules.severity(field, states[BROKEN], w.SATISFIED) == w.NONE
    assert rules.severity(field, states[BROKEN], w.UNCLEAR) == w.HIGH


def test_a_national_id_is_high_under_its_own_trigger(states):
    assert rules.severity(point(states, BROKEN, "national_id"), states[BROKEN], w.UNCLEAR) == w.HIGH


def test_a_route_that_collects_a_national_id_is_high(states):
    """The signup route's own evidence carries the field, so the route is rated by what it collects."""
    assert rules.severity(point(states, BROKEN, "POST /api/v1/signup"), states[BROKEN], w.UNCLEAR) == w.HIGH


def test_data_leaving_the_kingdom_is_high(states):
    for starts in ("mixpanel at", "boto3 at", "AWS_REGION=eu-west-1"):
        assert rules.severity(point(states, BROKEN, starts), states[BROKEN], w.UNCLEAR) == w.HIGH


def test_severity_reads_the_point_and_its_verdict_and_nothing_else(states):
    """Severity comes only from the point's own facts, so it takes no resolve_by kind: otherwise one point could get
    two severities, set by which articles survived retrieval."""
    hint = point(states, CLEAN, "GCS_BUCKET=")

    assert list(inspect.signature(rules.severity).parameters) == ["point", "state", "verdict"]
    assert rules.severity(hint, states[CLEAN], w.UNCLEAR) == w.MEDIUM
    assert rules.severity(hint, states[CLEAN], w.VIOLATED) == w.MEDIUM


def test_low_is_never_produced_and_stays_a_valid_value():
    """Nothing produces low until a documentation gap can be read from a point's own facts; the list of kinds that
    once rated low is gone. The value stays valid, so no contract changes."""
    assert not hasattr(w, "LOW_KINDS")
    assert w.LOW in w.SEVERITIES


def test_clean_shop_has_no_high_severity_point(states):
    """The guarantee the answer key rests on: nothing in a compliant app can reach high, so it can never read
    'Not ready to launch'."""
    assert [p["finding_ref"] for p in states[CLEAN]["legal_points"]
            if rules.severity(p, states[CLEAN], w.UNCLEAR) == w.HIGH] == []


def test_a_high_unclear_keeps_its_high_when_nothing_was_retrieved(states):
    """Retrieval failing a point must not sink it down Agent 5's list."""
    assert rules.severity(point(states, BROKEN, "mixpanel at"), states[BROKEN], w.UNCLEAR) == w.HIGH


# ---------------------------------------------------------------------------
# The rules that override a verdict
# ---------------------------------------------------------------------------

def test_a_stated_purpose_beyond_a_contract_basis_is_a_violation(states):
    """broken_shop: contract_or_law beside an analytics SDK. Both halves are established, which is what violated needs."""
    applied = rules.deterministic(states[BROKEN])

    assert applied["rule"] == w.RULE_PURPOSE_BEYOND_BASIS
    assert applied["verdict"] == w.VIOLATED
    assert "mixpanel at requirements.txt:4" in applied["summary"]
    assert [article["citation"] for article in applied["articles"]] == \
        [{"doc": "LAW", "article": 6, "paragraph": 2}]
    assert applied["articles"][0]["match_id"] is None      # looked up, never ranked
    assert applied["articles"][0]["text"].strip()          # and it carries its words


def test_payments_are_not_analytics(states):
    """Flask-O-shop names the same basis, and stripe is payments, which a prior agreement does cover."""
    assert rules.deterministic(states[FLASK]) is None


def test_consent_as_a_basis_fires_no_rule(states):
    assert rules.deterministic(states[CLEAN]) is None


def test_legitimate_interest_beside_sensitive_data_is_a_violation(states):
    """Fires on no fixture -- all three answer contract_or_law or consent -- so it is proved with a stand-in."""
    made_up = copy.deepcopy(states[CLEAN])
    made_up["personal_data_fields"].append(
        {"field": "blood_type", "source": "models/user.py", "line": 30, "snippet": "blood_type = db.Column(db.String)",
         "category": "other", "confidence": "high"})
    for answer in made_up["answers"]:
        for part in answer["parts"]:
            if part["part_id"] == "legal_basis":
                part["choice"] = "legitimate_interest"

    applied = rules.deterministic(made_up)

    assert applied["rule"] == w.RULE_LEGITIMATE_INTEREST
    assert applied["verdict"] == w.VIOLATED
    assert "blood_type" in applied["summary"]
    assert [article["citation"]["article"] for article in applied["articles"]] == [6, 16]


def test_legitimate_interest_beside_a_national_id_fires_nothing(states):
    """The whole point of that rule: a national ID is not Sensitive Data, so it cannot rule legitimate interest out."""
    made_up = copy.deepcopy(states[BROKEN])
    for answer in made_up["answers"]:
        for part in answer["parts"]:
            if part["part_id"] == "legal_basis":
                part["choice"] = "legitimate_interest"

    assert rules.deterministic(made_up) is None


def health_field(field: str = "disease", category: str = "") -> dict:
    return {"field": field, "source": "models/patient.py", "line": 7,
            "snippet": f"{field} = db.Column(db.String(50))", "category": category, "confidence": "high"}


@pytest.mark.parametrize("field", ["disease", "allergies", "has_allergy", "medications", "الأدوية"])
def test_a_health_word_is_sensitive_data_by_its_name_alone(field):
    """The rule must not depend on the model labelling the field. An unlabelled
    field -- the model's call failed, or it said other -- is Health Data by the name Agent 1 reported it for."""
    assert rules.is_sensitive_data(health_field(field, category=""))
    assert rules.is_sensitive_data(health_field(field, category="other"))


def test_legitimate_interest_beside_an_unlabelled_disease_column_is_a_violation(states):
    """The clinic repo's breach, with no label at all: legitimate interest is not available for Health Data, and the
    rule says so in Python whatever the model did or did not label."""
    made_up = copy.deepcopy(states[BROKEN])
    made_up["personal_data_fields"].append(health_field(category=""))
    for answer in made_up["answers"]:
        for part in answer["parts"]:
            if part["part_id"] == "legal_basis":
                part["choice"] = "legitimate_interest"

    fired = rules.deterministic(made_up)

    assert fired["rule"] == w.RULE_LEGITIMATE_INTEREST
    assert fired["verdict"] == w.VIOLATED
    assert "disease" in fired["summary"]
    assert fired["evidence"][-1] == {"key": "personal_data_fields", "index": len(made_up["personal_data_fields"]) - 1,
                                     "source": "models/patient.py", "line": 7}


# ---------------------------------------------------------------------------
# The finding Agent 3 can never deliver
# ---------------------------------------------------------------------------

def test_every_region_inside_the_kingdom_earns_the_cross_border_finding(states):
    finding = rules.cross_border_finding(states[CLEAN])

    assert finding["finding_ref"] == w.CROSS_BORDER_REF
    assert finding["verdict"] == w.SATISFIED and finding["severity"] == w.NONE
    assert finding["basis"] == "rule" and finding["rule"] == w.RULE_REGIONS_IN_KINGDOM
    assert "Dammam" in finding["summary"] and "Saudi Arabia" in finding["summary"]
    assert finding["resolve_by"] is None and finding["unclear_because"] == []


def test_the_cross_border_finding_cites_law_29_with_its_words(states):
    """rag.corpus.get_article, not a search: Agent 3's own scope means it delivered none to cite."""
    article = rules.cross_border_finding(states[CLEAN])["articles"][0]

    assert article["citation"] == {"doc": "LAW", "article": 29, "paragraph": None}
    assert article["display"] == "PDPL Law, Article 29"
    assert article["match_id"] is None
    assert "outside the Kingdom" in article["text"]


def test_the_cross_border_finding_cites_the_hints_that_earned_it(states):
    """The two me-central2 lines, not the bucket that names no region."""
    finding = rules.cross_border_finding(states[CLEAN])

    assert [pointer["line"] for pointer in finding["evidence"]] == [6, 7]


def test_data_outside_the_kingdom_earns_nothing(states):
    assert rules.stays_in_kingdom(states[BROKEN]) is False
    assert rules.cross_border_finding(states[BROKEN]) is None


def test_a_repo_with_no_storage_hint_has_shown_nothing(states):
    """Flask-O-shop names no region at all. Naming none is not the same as naming one inside the Kingdom."""
    assert states[FLASK]["storage_hints"] == []
    assert rules.stays_in_kingdom(states[FLASK]) is False


def test_a_partial_storage_read_cannot_earn_it(states):
    """A tool that did not read everything could have missed the line that names a region abroad."""
    unread = copy.deepcopy(states[CLEAN])
    unread["scan_status"]["tools"]["storage_hints"] = "partial"

    assert rules.stays_in_kingdom(unread) is False


@pytest.mark.parametrize("choice", ["outside_saudi_arabia", "not_known"])
def test_a_founder_saying_the_data_goes_out_cannot_earn_it(states, choice):
    """A vendor like Mixpanel leaves no hint to place it, so the answer is the only evidence there is."""
    told = copy.deepcopy(states[CLEAN])
    told["questions"].append({
        "id": "vendor_data_location", "text": "", "why_asked": {"reason": "", "evidence": []},
        "parts": [{"id": "item_1", "about": {"key": "third_party_sdks", "index": 0,
                                             "source": "requirements.txt", "line": 5},
                   "prompt": "", "type": "choice", "options": []}]})
    told["answers"].append({"question_id": "vendor_data_location",
                            "parts": [{"part_id": "item_1", "status": "answered", "choice": choice, "text": ""}]})

    assert rules.stays_in_kingdom(told) is False


# ---------------------------------------------------------------------------
# resolve_by
# ---------------------------------------------------------------------------

def test_a_route_nobody_was_asked_about_needs_an_access_answer_first(states):
    """Agent 2 asks about at most five routes; Flask-O-shop's webhook and admin routes were never reached. The
    article that survived there is IR 23, security, and access control still comes first."""
    webhook = point(states, FLASK, "POST /stripe-webhook")

    assert rules.resolve_by(webhook, states[FLASK], kept(states, FLASK, webhook["finding_ref"]))["kind"] == \
        w.ROUTE_ACCESS


def test_a_route_the_founder_did_answer_about_is_not_asked_again(states):
    """broken_shop's signup route was answered open_by_design, so access is settled and the notice is not."""
    signup = point(states, BROKEN, "POST /api/v1/signup")

    assert rules.resolve_by(signup, states[BROKEN], kept(states, BROKEN, signup["finding_ref"]))["kind"] == \
        w.NOTICE_AT_COLLECTION


def test_a_line_naming_no_region_asks_where_it_is(states):
    bucket = point(states, BROKEN, "S3_BUCKET=")

    assert rules.resolve_by(bucket, states[BROKEN], kept(states, BROKEN, bucket["finding_ref"]))["kind"] == \
        w.STORAGE_LOCATION


def test_a_line_naming_no_region_in_an_in_kingdom_repo_does_not(states):
    """clean_shop's bucket names no region either, but every region the repo does name is in Dammam, so where the
    bucket sits is not the useful thing to confirm about it."""
    bucket = point(states, CLEAN, "GCS_BUCKET=")
    articles = [article for article in kept(states, CLEAN, bucket["finding_ref"])
                if article["citation"]["article"] == 33]

    assert rules.resolve_by(bucket, states[CLEAN], articles)["kind"] == w.RECORD_OF_PROCESSING


def test_the_most_decisive_fact_wins_over_the_best_ranked_article(states):
    """broken_shop's email point ranks IR 8, destruction, above LAW 13, the notice duty. Rank is Agent 3's fusion
    score, which measures how far two rankings agreed, so it does not decide what a founder should confirm first."""
    email = point(states, BROKEN, "email at")
    articles = kept(states, BROKEN, email["finding_ref"])

    assert articles[0]["display"].startswith("Implementing Regulation, Article 8")
    assert rules.resolve_by(email, states[BROKEN], articles)["kind"] == w.NOTICE_AT_COLLECTION


def test_a_point_with_no_article_still_has_something_to_confirm(states):
    """The gate coming back empty is a statement about our retrieval. The founder still gets a useful sentence."""
    vendor = point(states, BROKEN, "mixpanel at")

    assert rules.resolve_by(vendor, states[BROKEN], [])["kind"] == w.VENDOR_AGREEMENT


def test_a_storage_line_is_never_named_by_the_whole_line(states):
    """"an agreement with DATABASE_URL=postgresql://[REDACTED]@..." is not a sentence anyone can act on."""
    hint = point(states, BROKEN, "DATABASE_URL=")

    resolved = rules.resolve_by(hint, states[BROKEN], kept(states, BROKEN, hint["finding_ref"]))

    assert rules.point_name(hint, states[BROKEN]) == "AWS eu-west-1"
    assert "DATABASE_URL" not in resolved["fact"]
    assert resolved["fact"].startswith("the personal data kept at AWS eu-west-1")


def test_a_point_that_names_nothing_says_the_same_thing_without_a_name(states):
    """The consent point rests on the key itself, so there is no field, package or route to name."""
    consent = point(states, BROKEN, "no consent mechanism found")

    resolved = rules.resolve_by(consent, states[BROKEN], kept(states, BROKEN, consent["finding_ref"]))

    assert rules.point_name(consent, states[BROKEN]) == ""
    assert resolved["fact"] == w.UNNAMED_FACTS[w.NOTICE_AT_COLLECTION]


def test_every_fact_points_back_at_the_evidence_it_rests_on(states):
    for name, state in states.items():
        for legal_point in state["legal_points"]:
            resolved = rules.resolve_by(legal_point, state, kept(states, name, legal_point["finding_ref"]))
            assert resolved["about"] == legal_point["evidence"][0], legal_point["finding_ref"]


def test_every_fact_is_a_sentence_and_not_a_template(states):
    for name, state in states.items():
        for legal_point in state["legal_points"]:
            fact = rules.resolve_by(legal_point, state, kept(states, name, legal_point["finding_ref"]))["fact"]
            assert fact and "{" not in fact and "}" not in fact, legal_point["finding_ref"]


# ---------------------------------------------------------------------------
# Nothing a founder reads is our word for a thing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("package, company", [
    ("boto3", "Amazon Web Services"), ("aws-sdk", "Amazon Web Services"),
    ("google-cloud-storage", "Google Cloud"), ("mixpanel", "Mixpanel"), ("stripe", "Stripe"),
    ("@stripe/stripe-js", "Stripe"), ("paytabs_pt2", "PayTabs"), ("oss2", "Alibaba Cloud"),
])
def test_a_package_is_named_by_the_company_behind_it(package, company):
    """boto3 is a library; the agreement is with Amazon Web Services."""
    assert rules.company_of(package) == company


def test_a_package_with_no_confirmed_company_is_named_as_a_package(states):
    """Guessing one from the name is how a founder is told to sign with the wrong party. The dictionary's own rule
    is that only confirmed names are listed (EXPECTED.md, Known limits)."""
    assert rules.company_of("checkout-sdk") == "the checkout-sdk package"
    assert rules.company_of("some-internal-lib") == "the some-internal-lib package"


def test_every_package_the_scanner_can_report_has_a_company_or_is_named_as_a_package():
    from scanner import keywords
    for package in keywords.PACKAGE_PURPOSES:
        named = rules.company_of(package)
        assert named == w.PACKAGE_COMPANIES.get(package) or named == f"the {package} package"


def test_a_company_name_is_capitalised(states):
    for package in w.PACKAGE_COMPANIES.values():
        assert package[0].isupper(), package


@pytest.mark.parametrize("field, words", [
    ("national_id", "the national ID numbers you store (national_id)"),
    ("email", "the email addresses you store (email)"),
    ("date_of_birth", "the dates of birth you store (date_of_birth)"),
    ("blood_type", "the blood type you store (blood_type)"),
])
def test_a_column_is_named_in_plain_words_with_its_code_name_beside_it(field, words):
    assert rules.field_words(field) == words


def test_a_storage_line_is_named_by_the_provider_a_founder_would_recognise(states):
    hint = point(states, CLEAN, "GCP_REGION=")

    assert rules.point_name(hint, states[CLEAN]) == "Google Cloud me-central2"


def founder_words(state: dict) -> list[str]:
    """Everything the founder typed, as it would be quoted."""
    return [rules._quotable(part["text"]) for answer in state.get("answers", [])
            for part in answer["parts"] if part.get("text", "").strip()]


def facts_of(states, name: str) -> list[str]:
    state = states[name]
    return [rules.resolve_by(p, state, kept(states, name, p["finding_ref"]))["fact"]
            for p in state["legal_points"]]


@pytest.mark.parametrize("name", [BROKEN, CLEAN, FLASK])
def test_no_fact_names_a_package_where_a_company_is_known(states, name):
    """The checklist rule: Agent 5 prints these straight to the founder, so none may say boto3 where it means
    Amazon Web Services.

    A route the founder named after a vendor is theirs, not ours: Flask-O-shop's POST /stripe-webhook is the route's
    real path, so the routes in the state are taken out of the sentence before it is checked.
    """
    named = {package for package in w.PACKAGE_COMPANIES if package in
             {sdk["package"] for sdk in states[name]["third_party_sdks"]}}
    routes = [endpoint["route"] for endpoint in states[name]["collection_endpoints"]]
    assert named, name

    for fact in facts_of(states, name):
        ours = fact
        for route in routes:
            ours = ours.replace(route, "")
        for package in named:
            assert package not in ours, f"{package!r} in {fact!r}"


@pytest.mark.parametrize("name", [BROKEN, CLEAN, FLASK])
def test_the_founders_own_words_appear_only_inside_quotes(states, name):
    """They type anything, including typos. A sentence that reads as ours while carrying their words is one neither
    of us wrote, so theirs are quoted and attributed."""
    said = founder_words(states[name])
    assert said, name

    for fact in facts_of(states, name):
        outside = re.sub(r'\(you said: "[^"]*"\)', "", fact)
        for words in said:
            assert words not in outside, f"{words!r} spliced into {fact!r}"


def test_a_quoted_answer_is_attributed_and_built_from_the_choice(states):
    vendor = point(states, BROKEN, "mixpanel at")

    fact = rules.resolve_by(vendor, states[BROKEN], kept(states, BROKEN, vendor["finding_ref"]))["fact"]

    assert fact == ('you have a data processing agreement with Mixpanel covering the transfer outside Saudi Arabia '
                    '(you said: "United States, Mixpanel\'s default")')


def test_a_quote_the_founder_typed_does_not_break_the_quoting(states):
    told = copy.deepcopy(states[BROKEN])
    for answer in told["answers"]:
        if answer["question_id"] == "vendor_data_location":
            answer["parts"][0]["text"] = 'they call it "the US region", gg'
    vendor = point(states, BROKEN, "mixpanel at")

    fact = rules.resolve_by(vendor, told, kept(states, BROKEN, vendor["finding_ref"]))["fact"]

    assert fact.endswith('(you said: "they call it \'the US region\', gg")')
    assert fact.count('"') == 2


def test_an_answer_with_no_words_is_not_quoted_at_all(states):
    told = copy.deepcopy(states[BROKEN])
    for answer in told["answers"]:
        if answer["question_id"] == "vendor_data_location":
            answer["parts"][0]["text"] = ""
    vendor = point(states, BROKEN, "mixpanel at")

    fact = rules.resolve_by(vendor, told, kept(states, BROKEN, vendor["finding_ref"]))["fact"]

    assert fact.endswith("covering the transfer outside Saudi Arabia")
    assert "you said" not in fact


def test_a_vendor_nobody_asked_about_is_placed_by_pythons_own_region(states):
    """No answer to quote, so the region Agent 1 resolved is named instead of a shrug."""
    vendor = point(states, BROKEN, "boto3 at")

    fact = rules.resolve_by(vendor, states[BROKEN], kept(states, BROKEN, vendor["finding_ref"]))["fact"]

    assert fact == ("you have a data processing agreement with Amazon Web Services covering the transfer to "
                    "AWS eu-west-1")
    assert "you said" not in fact


def test_a_dangling_pointer_costs_its_own_line_and_not_the_judgment(states, caplog):
    """The pipeline forbids editing an earlier key, so this should never happen; if it does, it is logged and the
    rest of the point is still judged."""
    broken = copy.deepcopy(states[BROKEN])
    legal_point = copy.deepcopy(point(states, BROKEN, "email at"))
    legal_point["evidence"].insert(0, {"key": "personal_data_fields", "index": 99, "source": "x.py", "line": 1})

    with caplog.at_level("ERROR"):
        resolved = rules.resolve_by(legal_point, broken, [])

    assert resolved["kind"] == w.NOTICE_AT_COLLECTION
    assert "no longer resolves" in caplog.text


# ---------------------------------------------------------------------------
# The health-data articles have a kind of their own
# ---------------------------------------------------------------------------

def looked_up(doc: str, article: int, paragraph: int | None) -> dict:
    return {"match_id": f"{doc}-{article}-{paragraph}", "display": f"{doc} {article}",
            "citation": {"doc": doc, "article": article, "paragraph": paragraph}, "why": "", "text": ""}


def test_a_health_data_article_outranks_the_records_duty(states):
    """The clinic repo's patient name kept LAW 31 and IR 26(4). With the health articles a kind of their own, the founder
    is asked about the health-data controls, and the severity never reads the kind."""
    field = point(states, BROKEN, "email")
    kept = [looked_up("LAW", 31, None), looked_up("IR", 26, 4)]

    resolved = rules.resolve_by(field, states[BROKEN], kept)

    assert resolved["kind"] == w.HEALTH_DATA_CONTROLS
    assert resolved["fact"].startswith("the extra controls the Law sets for Health Data are in place for the records "
                                       "that hold the email addresses you store (email)")
    assert rules.severity(field, states[BROKEN], w.UNCLEAR) == w.MEDIUM


def test_law_23_is_a_health_data_article_too():
    assert w.ARTICLE_KINDS[("LAW", 23)] == w.ARTICLE_KINDS[("IR", 26)] == w.HEALTH_DATA_CONTROLS
    assert w.HEALTH_DATA_CONTROLS in w.KIND_PRIORITY
    assert w.KIND_PRIORITY.index(w.HEALTH_DATA_CONTROLS) < w.KIND_PRIORITY.index(w.RECORD_OF_PROCESSING)


def test_the_records_duty_alone_chooses_what_to_confirm_and_not_the_severity(states):
    """The kind decides what the founder is asked to confirm, and never the severity."""
    field = point(states, BROKEN, "email")

    resolved = rules.resolve_by(field, states[BROKEN], [looked_up("LAW", 31, None)])

    assert resolved["kind"] == w.RECORD_OF_PROCESSING
    assert rules.severity(field, states[BROKEN], w.UNCLEAR) == w.MEDIUM



# ---------------------------------------------------------------------------
# The four rules that decide one point from the founder's own answers
# ---------------------------------------------------------------------------

def hospital_management() -> dict:
    """The third unseen repo's saved Agent 3 state: its founder said POST /doctors needs a sign-in check it lacks."""
    import json
    from judge_helpers import PROJECT
    path = PROJECT / "tests" / "fixtures" / "hospital_management" / "hospital_management.agent3.json"
    return json.loads(path.read_text(encoding="utf-8"))


def answering(state: dict, question: str, part: str, choice: str) -> dict:
    """The state with one answered part changed, as if the founder had chosen differently."""
    state = copy.deepcopy(state)
    for answer in state["answers"]:
        if answer["question_id"] != question:
            continue
        for given in answer["parts"]:
            if given["part_id"] == part:
                given.update(status="answered", choice=choice, text="")
    return state


def doctors_route(state: dict) -> dict:
    return next(p for p in state["legal_points"] if p["finding_ref"] == "POST /doctors at main.py:92")


def test_a_route_the_founder_says_needs_a_check_it_lacks_is_violated_on_their_word():
    """The hospital-management key's point 12: violated, medium, under LAW 19 and IR 23, which retrieval never
    delivered for that route in any of five runs."""
    state = hospital_management()

    ruled = rules.point_rule(doctors_route(state), state)

    assert (ruled["rule"], ruled["verdict"], ruled["only_when"]) == (w.RULE_ROUTE_NOT_PROTECTED, w.VIOLATED, None)
    assert [(a["citation"]["doc"], a["citation"]["article"]) for a in ruled["articles"]] == [("LAW", 19), ("IR", 23)]
    assert all(a["text"] and a["match_id"] is None for a in ruled["articles"])
    assert "POST /doctors" in ruled["summary"] and "main.py:92" in ruled["summary"]
    assert rules.severity(doctors_route(state), state, ruled["verdict"]) == w.MEDIUM


@pytest.mark.parametrize("choice", ["open_by_design", "checked_elsewhere"])
def test_a_route_the_founder_says_is_open_or_checked_elsewhere_is_left_to_the_model(choice):
    state = answering(hospital_management(), "endpoint_auth", "item_1", choice)
    assert rules.point_rule(doctors_route(state), state) is None


def test_a_vendor_the_founder_says_gets_no_personal_data_is_settled(states):
    """An e-commerce app's founder said Stripe gets no personal data, and was still asked for a written agreement."""
    state = answering(states[BROKEN], "vendor_data_location", "item_1", "no_personal_data")
    mixpanel = point({BROKEN: state}, BROKEN, "mixpanel")

    ruled = rules.point_rule(mixpanel, state)

    assert (ruled["rule"], ruled["verdict"]) == (w.RULE_VENDOR_NO_PERSONAL_DATA, w.SATISFIED)
    assert [(a["citation"]["doc"], a["citation"]["article"], a["citation"]["paragraph"]) for a in ruled["articles"]] \
        == [("IR", 17, 1), ("LAW", 29, None)]
    assert "Mixpanel" in ruled["summary"] and all("Mixpanel" in a["why"] for a in ruled["articles"])
    assert rules.severity(mixpanel, state, ruled["verdict"]) == w.NONE


def test_a_vendor_the_founder_says_is_abroad_is_left_to_the_model(states):
    assert rules.point_rule(point(states, BROKEN, "mixpanel"), states[BROKEN]) is None


def test_consent_can_not_be_violated_when_the_basis_given_is_not_consent(states):
    """Flask-O-shop's point 14 and the realworld key's point 11: the basis is contract, so consent isn't required."""
    consent = point(states, FLASK, "no consent mechanism found")

    ruled = rules.point_rule(consent, states[FLASK])

    assert (ruled["rule"], ruled["verdict"], ruled["only_when"]) == (w.RULE_CONSENT_NOT_THE_BASIS, w.UNCLEAR,
                                                                    w.VIOLATED)
    assert ruled["articles"] == [] and "a contract or another law" in ruled["summary"]
    assert ruled["because"] and "not a breach" in ruled["because"][0]


def test_consent_can_be_violated_when_consent_is_the_basis(states):
    state = answering(states[BROKEN], "processing_basics", "legal_basis", "consent")
    assert rules.point_rule(point({BROKEN: state}, BROKEN, "no consent mechanism found"), state) is None


def test_with_no_basis_answered_at_all_consent_is_left_to_the_model(states):
    state = copy.deepcopy(states[BROKEN])
    for answer in state["answers"]:
        for given in answer["parts"]:
            if given["part_id"] == "legal_basis":
                given.update(status="unanswered", choice="")
    assert rules.point_rule(point({BROKEN: state}, BROKEN, "no consent mechanism found"), state) is None


@pytest.mark.parametrize("choice", ["none_apply", "not_sure"])
@pytest.mark.parametrize("starts", ["email at", "no consent mechanism found"])
def test_a_missing_basis_is_one_breach_on_the_legal_basis_point_only(states, choice, starts):
    """NauticalTours' email was violated for the same missing basis the legal-basis point carries."""
    state = answering(states[BROKEN], "processing_basics", "legal_basis", choice)

    ruled = rules.point_rule(point({BROKEN: state}, BROKEN, starts), state)

    assert (ruled["rule"], ruled["verdict"], ruled["only_when"]) == (w.RULE_ONE_BASIS_BREACH, w.UNCLEAR, w.VIOLATED)
    assert "recorded once" in ruled["summary"]


@pytest.mark.parametrize("starts", ["legal basis answered", "boto3 at", "AWS_REGION=eu-west-1"])
def test_a_missing_basis_leaves_the_basis_point_and_points_without_that_answer_alone(states, starts):
    state = answering(states[BROKEN], "processing_basics", "legal_basis", "none_apply")
    assert rules.point_rule(point({BROKEN: state}, BROKEN, starts), state) is None


# ---------------------------------------------------------------------------
# The sentences a founder confirms
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("field, plural", [
    ("first_name", False), ("birthday", False), ("status", False), ("home_address", False),
    ("email", True), ("username", True), ("comments", True), ("national_id", True),
])
def test_a_field_is_named_in_the_number_its_words_are(field, plural):
    """A field is named in the number its words are: "the first name you store (first_name) is used for", never
    "are"."""
    assert rules.field_is_plural(field) is plural


def a_field_point(states, field: str) -> tuple[dict, dict]:
    state = copy.deepcopy(states[BROKEN])
    state["personal_data_fields"][0]["field"] = field
    return point({BROKEN: state}, BROKEN, "email at"), state


def test_a_singular_field_reads_is_and_it(states):
    email, state = a_field_point(states, "first_name")
    assert rules._fact(w.NOTICE_AT_COLLECTION, email, state) == (
        "people are told what the first name you store (first_name) is used for, who is collecting it and what their "
        "rights are, at the point you collect it")
    assert rules._fact(w.RETENTION_PRACTICE, email, state) == (
        "the first name you store (first_name) is actually deleted once the reason for holding it ends")
    assert rules._fact(w.DATA_MINIMISATION, email, state) == (
        "you need the first name you store (first_name) for the purpose you gave, and keep no more of it than that")


def test_a_plural_field_still_reads_are_and_them(states):
    email = point(states, BROKEN, "email at")
    assert rules._fact(w.RETENTION_PRACTICE, email, states[BROKEN]) == (
        "the email addresses you store (email) are actually deleted once the reason for holding them ends")


def test_the_deletion_sentence_never_makes_a_route_the_thing_deleted(states):
    """"Confirm POST /removeTrip is actually deleted" (NauticalTours), and POST /delete/<string:pid> five times."""
    signup = point(states, BROKEN, "POST /api/v1/signup")
    fact = rules._fact(w.RETENTION_PRACTICE, signup, states[BROKEN])
    assert fact == ("the personal data that reaches POST /api/v1/signup is actually deleted once the reason for "
                    "holding it ends")
    assert rules._fact(w.RECORD_OF_PROCESSING, signup, states[BROKEN]).startswith(
        "your record of processing activities lists the personal data that reaches POST /api/v1/signup")


@pytest.mark.parametrize("starts", ["email at", "POST /api/v1/signup"])
def test_the_vendor_agreement_sentence_never_names_a_field_or_a_route(states, starts):
    """Never "a written agreement with the usernames you store (username)"."""
    fact = rules._fact(w.VENDOR_AGREEMENT, point(states, BROKEN, starts), states[BROKEN])
    assert fact == w.UNNAMED_FACTS[w.VENDOR_AGREEMENT]


def test_the_vendor_agreement_sentence_still_names_the_company(states):
    fact = rules._fact(w.VENDOR_AGREEMENT, point(states, BROKEN, "mixpanel"), states[BROKEN])
    assert fact.startswith("you have a written agreement with Mixpanel")


@pytest.mark.parametrize("choice", ["none_apply", "not_sure"])
def test_after_no_basis_the_fact_never_speaks_of_the_basis_you_gave(states, choice):
    state = answering(states[BROKEN], "processing_basics", "legal_basis", choice)
    basis = point({BROKEN: state}, BROKEN, "legal basis answered")
    fact = rules._fact(w.LEGAL_BASIS_EVIDENCE, basis, state)
    assert fact == w.NO_BASIS_FACT and "you gave" not in fact


def test_a_named_basis_keeps_its_own_fact(states):
    basis = point(states, BROKEN, "legal basis answered")
    assert rules._fact(w.LEGAL_BASIS_EVIDENCE, basis, states[BROKEN]) == w.RESOLVE_FACTS[w.LEGAL_BASIS_EVIDENCE]


def api_region_line(states) -> tuple[dict, dict]:
    """broken_shop's AWS_REGION line, turned into microblog's translator header."""
    state = copy.deepcopy(states[BROKEN])
    state["storage_hints"][1].update(signal="'Ocp-Apim-Subscription-Region': 'westus'",
                                     regions=[{"region": "westus", "provider": "azure", "status": "not_in_kingdom",
                                               "detail": None}])
    return point({BROKEN: state}, BROKEN, "AWS_REGION=eu-west-1"), state


def test_data_sent_to_an_api_region_is_never_called_kept_there(states):
    """microblog's translator: "the personal data kept at Azure westus" was untrue; post text is sent there."""
    header, state = api_region_line(states)
    assert rules._fact(w.TRANSFER_SAFEGUARDS, header, state) == (
        "the personal data sent to Azure westus for processing has been assessed for transfer outside the Kingdom, "
        "and you can show what protects it there")
    for kind in w.API_REGION_FACTS:
        fact = rules._fact(kind, header, state)
        assert "kept at" not in fact and ("sent to Azure westus" in fact or "you send to Azure westus" in fact)


def test_an_ordinary_storage_line_is_still_where_data_is_kept(states):
    region = point(states, BROKEN, "AWS_REGION=eu-west-1")
    assert rules._fact(w.TRANSFER_SAFEGUARDS, region, states[BROKEN]).startswith(
        "the personal data kept at AWS eu-west-1")
