"""Tests for clarify/triggers.py: which questions fire, and what each one says and cites.

Expected values are copied by hand from EXPECTED_QUESTIONS.md, never computed by Agent 2's code. Each trigger is called
with the parts of the state its tool reads.
"""

import pytest

from clarify_helpers import (
    ANSWER_PART, AUTH_REASON, AUTH_TEXT_TAIL, BASIS, CONSENT_BLIND_SPOT, CONSENT_INCOMPLETE, CONSENT_NOT_FOUND,
    NATIONAL_ID_REASON, PROCESSING_PARTS, PROCESSING_REASON, PROCESSING_TEXT_TAIL, ROUTE, SERVER_CHECK_PART,
    STORAGE_PART, UI_PROMPT_PART, VENDOR, VENDOR_REASON, agent_1_state, endpoint, evidence, field, hint, part, pointer,
    scanned, sdk,
)
from helpers import BROKEN_SHOP, CLEAN_SHOP, CLEAN_SHOP_JS
from scanner import fields

from clarify import triggers

NOT_TRIGGERED = {"status": "not_triggered", "question": None}
NO_EVIDENCE = {"status": "no_evidence", "question": None}
ALL_THREE_ASKED = ("Where are people asked for consent, where is that consent checked on the server, and where is the "
                   "record stored?")


def national_id(state):
    return triggers.national_id_question(state["personal_data_fields"], state["collection_endpoints"])


def consent(state):
    return triggers.consent_question(state["consent_signals"], state["unknowns"], state["scan_status"],
                                     state["personal_data_fields"], state["collection_endpoints"])


def auth(state):
    return triggers.auth_question(state["collection_endpoints"])


def vendor(state):
    return triggers.vendor_question(state["third_party_sdks"], state["storage_hints"])


def processing(state):
    return triggers.processing_question(state["unknowns"], state["personal_data_fields"],
                                        state["collection_endpoints"], state["consent_signals"])


def asked(result):
    assert result["status"] == "triggered"
    return result["question"]


# ---------------------------------------------------------------------------
# national_id_verification
# ---------------------------------------------------------------------------

def test_broken_shop_s_national_id_is_cited_at_its_column_then_at_its_route():
    assert national_id(scanned(BROKEN_SHOP)) == {"status": "triggered", "question": {
        "id": "national_id_verification",
        "text": ("You collect national ID or Iqama numbers at models/user.py:12 and app/routes.py:19. "
                 "Do you verify them with Nafath, Yakeen, Absher or a KYC provider?"),
        "why_asked": {"reason": NATIONAL_ID_REASON, "evidence": [
            pointer("personal_data_fields", 2, "models/user.py", 12),
            pointer("collection_endpoints", 0, "app/routes.py", 19),
        ]},
        "parts": [ANSWER_PART],
    }}


def test_clean_shop_has_no_national_id_to_ask_about():
    assert national_id(scanned(CLEAN_SHOP)) == NOT_TRIGGERED
    assert national_id(scanned(CLEAN_SHOP_JS)) == NOT_TRIGGERED


@pytest.mark.parametrize("key", [
    "nationalId", "NATIONAL_ID", "national-id", "guardian_national_id", "national_id_hash", "nationalIdEncrypted",
    "civilRegistryNumber", "رقم_الهوية", "iqamaNumber", "iqama_no", "رقم_الإقامة",
    "رقم_الهوية_للعميل",  # Arabic puts the owner after the thing owned, so the term needn't end the name
])
def test_a_request_key_naming_a_national_id_or_iqama_in_any_spelling_triggers(key):
    state = agent_1_state(endpoints=[endpoint("POST /signup", "app/routes.py", 19, fields=["email", key])])

    assert asked(national_id(state))["why_asked"]["evidence"] == [pointer("collection_endpoints", 0, "app/routes.py", 19)]


@pytest.mark.parametrize("name", [
    "national_id_verified", "is_national_id", "national_id_type", "nid", "id_number", "identity_number",
    "passport_number", "nationality",
])
def test_a_name_that_only_looks_like_a_national_id_doesnt_trigger(name):
    state = agent_1_state(fields=[field(name)], endpoints=[endpoint("POST /signup", fields=[name])])

    assert national_id(state) == NOT_TRIGGERED


def test_a_column_fields_py_reports_as_an_iqama_triggers_the_question():
    reported = fields.find_personal_data_fields({"models/resident.py": (
        "from app import db\n\n\nclass Resident(db.Model):\n    iqamaNo = db.Column(db.String(10))\n")})

    question = asked(national_id(agent_1_state(fields=reported)))

    assert question["text"].startswith("You collect national ID or Iqama numbers at models/resident.py:5. Do you")


def test_two_ids_on_one_line_are_cited_once_and_both_kept_as_evidence():
    state = agent_1_state(fields=[field("national_id", "db/tables.py", 7), field("iqama_number", "db/tables.py", 7)])

    question = asked(national_id(state))

    assert question["text"].startswith("You collect national ID or Iqama numbers at db/tables.py:7. Do you")
    assert question["why_asked"]["evidence"] == [pointer("personal_data_fields", 0, "db/tables.py", 7),
                                                 pointer("personal_data_fields", 1, "db/tables.py", 7)]


def test_places_after_the_fifth_are_counted_rather_than_listed():
    state = agent_1_state(fields=[field("national_id", f"models/m{number}.py", number) for number in range(1, 8)])

    question = asked(national_id(state))

    assert question["text"] == ("You collect national ID or Iqama numbers at models/m1.py:1, models/m2.py:2, "
                                "models/m3.py:3, models/m4.py:4, models/m5.py:5 and 2 more. Do you verify them with "
                                "Nafath, Yakeen, Absher or a KYC provider?")
    assert len(question["why_asked"]["evidence"]) == 7


def test_a_secret_shaped_field_name_is_masked_where_the_question_quotes_it():
    question = asked(processing(agent_1_state(fields=[field("aB3dE5fG7hJ9kL2mN4pQ6rS8tU0vW1xY3z", "models/user.py", 10)])))

    assert question["text"].startswith("Your app stores [REDACTED] (models/user.py:10). Code can't show")


def test_a_token_in_a_route_is_masked_where_the_question_quotes_it():
    state = agent_1_state(endpoints=[endpoint("POST /hooks/AKIAIOSFODNN7EXAMPLE", "app/hooks.py", 8, ["event"])])

    question = asked(auth(state))

    assert question["text"].startswith("These routes accept data, and we couldn't see a sign-in check on them: "
                                       "POST /hooks/[REDACTED] (app/hooks.py:8).")
    assert question["parts"][0]["prompt"] == "POST /hooks/[REDACTED] (app/hooks.py:8)"


def test_a_secret_shaped_path_is_masked_in_the_text_and_kept_exact_in_the_pointer():
    source = "src/lib/aB3dE5fG7hJ9kL2mN4pQ6rS8tU0vW1xY3z.py"

    question = asked(national_id(agent_1_state(fields=[field("national_id", source, 3)])))

    assert question["text"].startswith("You collect national ID or Iqama numbers at [REDACTED].py:3. Do you")
    assert question["why_asked"]["evidence"] == [pointer("personal_data_fields", 0, source, 3)]


# ---------------------------------------------------------------------------
# consent_mechanism
# ---------------------------------------------------------------------------

def test_broken_shop_found_no_consent_so_all_three_kinds_are_asked_about_citing_its_stored_data():
    assert consent(scanned(BROKEN_SHOP)) == {"status": "triggered", "question": {
        "id": "consent_mechanism",
        "text": ("We couldn't find consent code in this repo, and your app stores email (models/user.py:10), "
                 "phone (models/user.py:11), national_id (models/user.py:12) and date_of_birth (models/user.py:13). "
                 + ALL_THREE_ASKED),
        "why_asked": {"reason": CONSENT_NOT_FOUND, "evidence": [
            pointer("personal_data_fields", 0, "models/user.py", 10),
            pointer("personal_data_fields", 1, "models/user.py", 11),
            pointer("personal_data_fields", 2, "models/user.py", 12),
            pointer("personal_data_fields", 3, "models/user.py", 13),
        ]},
        "parts": [UI_PROMPT_PART, SERVER_CHECK_PART, STORAGE_PART],
    }}


def test_clean_shop_js_is_asked_only_where_its_consent_record_is_stored():
    assert consent(scanned(CLEAN_SHOP_JS)) == {"status": "triggered", "question": {
        "id": "consent_mechanism",
        "text": ("Your code asks for consent at components/SignupForm.tsx:6 and checks it on the server at "
                 "app/api/signup/route.ts:8. Where is the record stored?"),
        "why_asked": {"reason": CONSENT_BLIND_SPOT, "evidence": [
            pointer("consent_signals.evidence", 3, "components/SignupForm.tsx", 6),
            pointer("consent_signals.evidence", 0, "app/api/signup/route.ts", 8),
        ]},
        "parts": [STORAGE_PART],
    }}


def test_clean_shop_shows_all_three_kinds_so_it_isnt_asked():
    assert consent(scanned(CLEAN_SHOP)) == NOT_TRIGGERED


def test_a_prompt_alone_renders_status_md_s_example_citing_its_line():
    question = asked(consent(agent_1_state(evidence=[evidence("ui_prompt", "app/templates/signup.html", 14)])))

    assert question["text"] == ("Your code asks for consent at app/templates/signup.html:14. Where is that consent "
                                "checked on the server, and where is the record stored?")
    assert question["why_asked"]["reason"] == CONSENT_BLIND_SPOT
    assert question["parts"] == [SERVER_CHECK_PART, STORAGE_PART]


def test_without_a_prompt_the_first_clause_names_consent_and_the_prompt_is_asked_about():
    state = agent_1_state(evidence=[evidence("server_check", "app/routes.py", 29), evidence("storage", "models/user.py", 18)])

    question = asked(consent(state))

    assert question["text"] == ("Your code checks consent on the server at app/routes.py:29 and stores the record at "
                                "models/user.py:18. Where are people asked for consent?")
    assert question["parts"] == [UI_PROMPT_PART]


def test_a_record_found_alone_is_named_a_consent_record():
    question = asked(consent(agent_1_state(evidence=[evidence("storage", "models/user.py", 18)])))

    assert question["text"] == ("Your code stores a consent record at models/user.py:18. Where are people asked for "
                                "consent, and where is that consent checked on the server?")
    assert question["parts"] == [UI_PROMPT_PART, SERVER_CHECK_PART]


def test_lines_that_only_mention_consent_are_cited_as_a_mention():
    state = agent_1_state(evidence=[evidence("policy_doc", "app/routes.py", 11), evidence("other", "requirements.txt", 3)])

    question = asked(consent(state))

    assert question["text"] == "Your code mentions consent at app/routes.py:11. " + ALL_THREE_ASKED
    assert question["why_asked"]["evidence"] == [pointer("consent_signals.evidence", 0, "app/routes.py", 11)]


def test_nothing_found_cites_the_routes_that_take_data_when_no_field_is_stored():
    state = agent_1_state(endpoints=[endpoint("POST /api/signup", "app/routes.py", 23, fields=["email"])])

    question = asked(consent(state))

    assert question["text"] == ("We couldn't find consent code in this repo, and your app takes data at "
                                "POST /api/signup (app/routes.py:23). " + ALL_THREE_ASKED)
    assert question["why_asked"]["evidence"] == [pointer("collection_endpoints", 0, "app/routes.py", 23)]


def test_nothing_found_with_nothing_to_cite_is_no_evidence():
    assert consent(agent_1_state()) == NO_EVIDENCE


def test_an_incomplete_read_says_so_rather_than_that_nothing_was_found():
    state = agent_1_state(fields=[field("email")], tools={"consent_signals": "partial"},
                          skipped=[{"tool": "consent_signals", "source": "app/templates/signup.html", "reason": "timeout: 5 s"}])

    assert asked(consent(state))["why_asked"]["reason"] == CONSENT_INCOMPLETE


@pytest.mark.parametrize(("skipped_source", "reason"), [
    ("app/templates/signup.html", CONSENT_INCOMPLETE),  # a file consent.py reads
    ("tests/test_signup.py", CONSENT_NOT_FOUND),  # test code, which consent.py doesn't read
])
def test_a_file_the_collector_skipped_counts_only_when_consent_py_would_read_it(skipped_source, reason):
    state = agent_1_state(fields=[field("email")], tools={"collect_files": "partial"},
                          skipped=[{"tool": "collect_files", "source": skipped_source, "reason": "undecodable: bytes"}])

    assert asked(consent(state))["why_asked"]["reason"] == reason


# ---------------------------------------------------------------------------
# endpoint_auth
# ---------------------------------------------------------------------------

def test_broken_shop_s_signup_route_is_listed_with_its_own_answer_slot():
    route = pointer("collection_endpoints", 0, "app/routes.py", 19)

    assert auth(scanned(BROKEN_SHOP)) == {"status": "triggered", "question": {
        "id": "endpoint_auth",
        "text": ("These routes accept data, and we couldn't see a sign-in check on them: POST /api/v1/signup "
                 "(app/routes.py:19)." + AUTH_TEXT_TAIL),
        "why_asked": {"reason": AUTH_REASON, "evidence": [route]},
        "parts": [part("item_1", "POST /api/v1/signup (app/routes.py:19)", ROUTE, about=route)],
    }}


def test_clean_shop_lists_only_the_route_without_a_recognised_check():
    question = asked(auth(scanned(CLEAN_SHOP)))

    assert question["text"] == ("These routes accept data, and we couldn't see a sign-in check on them: "
                                "POST /api/signup (app/routes.py:23)." + AUTH_TEXT_TAIL)
    assert question["why_asked"]["evidence"] == [pointer("collection_endpoints", 0, "app/routes.py", 23)]


def test_routes_that_all_have_a_recognised_check_arent_asked_about():
    state = agent_1_state(endpoints=[endpoint("POST /api/account/email", "app/routes.py", 50, ["email"], auth=True)])

    assert auth(state) == NOT_TRIGGERED
    assert auth(scanned(CLEAN_SHOP_JS)) == NOT_TRIGGERED


def test_six_routes_get_five_answer_slots_and_a_count_in_the_text():
    state = agent_1_state(endpoints=[endpoint(f"POST /r{n}", "app/routes.py", n * 10) for n in range(1, 7)])

    question = asked(auth(state))

    assert question["text"] == ("These routes accept data, and we couldn't see a sign-in check on them: "
                                "POST /r1 (app/routes.py:10), POST /r2 (app/routes.py:20), POST /r3 (app/routes.py:30), "
                                "POST /r4 (app/routes.py:40), POST /r5 (app/routes.py:50) and 1 more." + AUTH_TEXT_TAIL)
    assert [(item["id"], item["about"]["index"], item["prompt"]) for item in question["parts"]] == [
        ("item_1", 0, "POST /r1 (app/routes.py:10)"), ("item_2", 1, "POST /r2 (app/routes.py:20)"),
        ("item_3", 2, "POST /r3 (app/routes.py:30)"), ("item_4", 3, "POST /r4 (app/routes.py:40)"),
        ("item_5", 4, "POST /r5 (app/routes.py:50)"),
    ]
    assert len(question["why_asked"]["evidence"]) == 6


# ---------------------------------------------------------------------------
# vendor_data_location
# ---------------------------------------------------------------------------

def test_broken_shop_is_asked_about_mixpanel_and_not_about_boto3():
    mixpanel = pointer("third_party_sdks", 0, "requirements.txt", 4)

    assert vendor(scanned(BROKEN_SHOP)) == {"status": "triggered", "question": {
        "id": "vendor_data_location",
        "text": ("Your app uses these third-party services, and we couldn't see where they keep the data it sends "
                 "them: mixpanel (requirements.txt:4). Where does each of them keep that data?"),
        "why_asked": {"reason": VENDOR_REASON, "evidence": [mixpanel]},
        "parts": [part("item_1", "mixpanel (requirements.txt:4)", VENDOR, about=mixpanel)],
    }}


def test_clean_shop_s_cloud_storage_is_placed_by_its_region_so_it_isnt_asked_about():
    assert vendor(scanned(CLEAN_SHOP)) == NOT_TRIGGERED


def test_a_region_named_for_aws_on_the_hint_s_own_line_places_boto3():
    state = agent_1_state(sdks=[sdk("boto3", purpose="cloud_storage")], hints=[hint("AWS_REGION=eu-west-1")])

    assert vendor(state) == NOT_TRIGGERED


@pytest.mark.parametrize("unplaced", [
    hint("S3_BUCKET=signups", ".env", 3),  # a bucket name alone says nothing about where
    hint('region = "eu-west-1"', "infra/main.tf", 2),  # AWS is named only by the Terraform block, off this line
    hint("GCP_REGION=me-central2", ".env", 4),  # another provider's region
])
def test_boto3_without_an_aws_region_on_a_hint_s_own_line_is_asked_about(unplaced):
    state = agent_1_state(sdks=[sdk("boto3", "requirements.txt", 5, "cloud_storage")], hints=[unplaced])

    assert asked(vendor(state))["why_asked"]["evidence"] == [pointer("third_party_sdks", 0, "requirements.txt", 5)]


def test_a_region_whose_provider_cant_be_told_places_no_vendor():
    """A region with no provider resolves to unknown, which places nothing, not even a vendor with no provider."""
    state = agent_1_state(sdks=[sdk("mixpanel", "requirements.txt", 4)], hints=[hint('region = "eu-west-1"', "infra/main.tf", 2)])

    assert asked(vendor(state))["why_asked"]["evidence"] == [pointer("third_party_sdks", 0, "requirements.txt", 4)]


def test_firebase_is_placed_by_a_google_cloud_region():
    state = agent_1_state(sdks=[sdk("firebase", purpose="cloud_storage")], hints=[hint("GCP_REGION=me-central2")])

    assert vendor(state) == NOT_TRIGGERED


def test_six_unplaced_vendors_get_five_answer_slots_and_a_count_in_the_text():
    packages = ["mixpanel", "stripe", "twilio", "sentry-sdk", "posthog", "openai"]
    state = agent_1_state(sdks=[sdk(package, "requirements.txt", n) for n, package in enumerate(packages, 1)])

    question = asked(vendor(state))

    assert question["text"] == ("Your app uses these third-party services, and we couldn't see where they keep the data "
                                "it sends them: mixpanel (requirements.txt:1), stripe (requirements.txt:2), twilio "
                                "(requirements.txt:3), sentry-sdk (requirements.txt:4), posthog (requirements.txt:5) and "
                                "1 more. Where does each of them keep that data?")
    assert [item["id"] for item in question["parts"]] == ["item_1", "item_2", "item_3", "item_4", "item_5"]
    assert len(question["why_asked"]["evidence"]) == 6


# ---------------------------------------------------------------------------
# processing_basics
# ---------------------------------------------------------------------------

def test_broken_shop_s_stored_data_anchors_its_three_basics():
    assert processing(scanned(BROKEN_SHOP)) == {"status": "triggered", "question": {
        "id": "processing_basics",
        "text": ("Your app stores email (models/user.py:10), phone (models/user.py:11), national_id "
                 "(models/user.py:12) and date_of_birth (models/user.py:13)." + PROCESSING_TEXT_TAIL),
        "why_asked": {"reason": PROCESSING_REASON, "evidence": [
            pointer("personal_data_fields", 0, "models/user.py", 10),
            pointer("personal_data_fields", 1, "models/user.py", 11),
            pointer("personal_data_fields", 2, "models/user.py", 12),
            pointer("personal_data_fields", 3, "models/user.py", 13),
        ]},
        "parts": PROCESSING_PARTS,
    }}


def test_clean_shop_s_one_column_anchors_its_basics():
    question = asked(processing(scanned(CLEAN_SHOP)))

    assert question["text"] == "Your app stores email (models/user.py:12)." + PROCESSING_TEXT_TAIL
    assert question["why_asked"]["evidence"] == [pointer("personal_data_fields", 0, "models/user.py", 12)]


def test_clean_shop_js_s_consent_prompt_anchors_its_basics_when_nothing_else_was_read():
    question = asked(processing(scanned(CLEAN_SHOP_JS)))

    assert question["text"] == ("Your form at components/SignupForm.tsx:6 asks people for consent. Code can't show "
                                "what the form's data is used for, the legal basis for processing it, or how long "
                                "it's kept.")
    assert question["why_asked"]["evidence"] == [pointer("consent_signals.evidence", 3, "components/SignupForm.tsx", 6)]
    assert question["parts"] == PROCESSING_PARTS


def test_a_column_reported_twice_is_named_once_and_kept_twice_as_evidence():
    migration = "migrations/versions/e517276bb1c2_users_table.py"
    state = agent_1_state(fields=[field("email", "app/models.py", 102), field("email", migration, 24)])

    question = asked(processing(state))

    assert question["text"] == "Your app stores email (app/models.py:102)." + PROCESSING_TEXT_TAIL
    assert question["why_asked"]["evidence"] == [pointer("personal_data_fields", 0, "app/models.py", 102),
                                                 pointer("personal_data_fields", 1, migration, 24)]


def test_routes_that_take_data_anchor_the_basics_when_no_field_is_stored():
    state = agent_1_state(endpoints=[endpoint("GET /api/users", "app/api/users.py", 12, fields=[]),
                                     endpoint("POST /api/users", "app/api/users.py", 30, fields=["username"])])

    question = asked(processing(state))

    assert question["text"] == "Your app takes data at POST /api/users (app/api/users.py:30)." + PROCESSING_TEXT_TAIL
    assert question["why_asked"]["evidence"] == [pointer("collection_endpoints", 1, "app/api/users.py", 30)]


def test_nothing_to_cite_is_no_evidence():
    assert processing(agent_1_state()) == NO_EVIDENCE


def test_a_topic_unknowns_doesnt_hold_gets_no_part_and_isnt_named():
    state = agent_1_state(fields=[field("email", "models/user.py", 12)],
                          unknowns=["purpose_of_processing", "retention_period"])

    question = asked(processing(state))

    assert question["text"] == ("Your app stores email (models/user.py:12). Code can't show what this data is used for "
                                "or how long it's kept.")
    assert question["parts"] == [PROCESSING_PARTS[0], PROCESSING_PARTS[2]]


def test_no_basic_left_unknown_means_no_question():
    assert processing(agent_1_state(fields=[field("email")], unknowns=[])) == NOT_TRIGGERED


def test_all_seven_legal_bases_are_offered_beside_sensitive_data():
    """Nothing is suppressed: Agent 4 judges legitimate interest against Sensitive Data (EXPECTED.md, Known limits)."""
    state = agent_1_state(fields=[field("diagnosis", category="health")])

    legal_basis = asked(processing(state))["parts"][1]

    assert (legal_basis["id"], legal_basis["options"]) == ("legal_basis", BASIS)


def test_a_bundled_library_the_collector_skipped_never_makes_the_consent_read_incomplete():
    """E10's own exception: flask-base's CKEditor is a published library, not the founder's consent code."""
    from scanner.collect import BUNDLED_SKIP

    state = agent_1_state(fields=[field("email")], tools={"collect_files": "partial"},
                          skipped=[{"tool": "collect_files", "source": "app/static/ckeditor/ckeditor.js",
                                    "reason": "unreadable: " + BUNDLED_SKIP.format(library="CKEditor")}])

    assert asked(consent(state))["why_asked"]["reason"] == CONSENT_NOT_FOUND
