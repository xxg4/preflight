"""Every word Agent 2 says, and the lists it reads names against. Nothing else in Agent 2 holds wording.

The national ID, consent and auth questions keep the wording STATUS.md gave them, which the user approved word for word,
with one change: the national ID question covers Iqama numbers too. A test keeps every string here clear of redact(),
because generate_questions fails any question whose words redact() would still change.
"""

# ---------------------------------------------------------------------------
# Names and packages
# ---------------------------------------------------------------------------

# National ID and Iqama names, spelled as keywords.DEFINITE_TERMS spells them; a test keeps every one there, and checks
# that fields.py reports each at high confidence. They're read the way fields.py reads a column name, so nationalId,
# national-id and national_id_hash all match, and is_national_id and national_id_verified don't.
NATIONAL_ID_TERMS = (
    "national_id", "national_id_number", "natid", "civil_id", "civil_registry_number", "hawiya", "hawiyah",
    "رقم_الهوية", "الهوية_الوطنية", "رقم_الهوية_الوطنية", "السجل_المدني", "رقم_السجل_المدني",
)
IQAMA_TERMS = ("iqama", "iqama_number", "iqama_no", "iqama_id", "رقم_الإقامة")

# Cloud-storage SDKs whose provider has region tables in keywords.py, so a storage hint can place their data. Every
# other SDK has no provider here, so nothing places it and the vendor question always asks about it.
PACKAGE_PROVIDERS = {
    "boto3": "aws", "aws-sdk": "aws", "@aws-sdk/client-s3": "aws",
    "google-cloud-storage": "gcp", "@google-cloud/storage": "gcp", "firebase-admin": "gcp", "firebase": "gcp",
    "azure-storage-blob": "azure", "@azure/storage-blob": "azure",
    "oss2": "alibaba",
}

# ---------------------------------------------------------------------------
# Lists inside a question
# ---------------------------------------------------------------------------

# A list in a question's text stops at five items and counts the rest, and five listed items get an answer slot each.
# Five is what microblog's real scan needed: five routes without a recognised sign-in check.
LIST_LIMIT = 5
MORE = "{listed} and {count} more"

# ---------------------------------------------------------------------------
# The questions
# ---------------------------------------------------------------------------

NATIONAL_ID_TEXT = ("You collect national ID or Iqama numbers at {places}. Do you verify them with Nafath, Yakeen, "
                    "Absher or a KYC provider?")
NATIONAL_ID_REASON = ("The scan can't see identity checks made through Nafath, Yakeen, Absher or a KYC provider: none "
                      "publishes a package or host to look for.")

# The kinds that together show a consent mechanism, in the order the question names them.
CONSENT_KINDS = ("ui_prompt", "server_check", "storage")
# What the evidence shows, as clauses of "Your code ...". The first clause always names consent itself.
CONSENT_FIRST_CLAUSES = {
    "ui_prompt": "asks for consent at {place}",
    "server_check": "checks consent on the server at {place}",
    "storage": "stores a consent record at {place}",
}
CONSENT_LATER_CLAUSES = {
    "server_check": "checks it on the server at {place}",
    "storage": "stores the record at {place}",
}
CONSENT_FOUND = "Your code {clauses}."
CONSENT_MENTIONED = "Your code mentions consent at {place}."
CONSENT_NONE_FOUND = "We couldn't find consent code in this repo, and your app {data}."
# One ask per missing kind, joined into one sentence as in STATUS.md's example.
CONSENT_ASKS = {
    "ui_prompt": "where are people asked for consent",
    "server_check": "where is that consent checked on the server",
    "storage": "where is the record stored",
}
CONSENT_PROMPTS = {
    "ui_prompt": "Where are people asked for consent?",
    "server_check": "Where is that consent checked on the server?",
    "storage": "Where is the record stored?",
}
CONSENT_OPTIONS = {"ui_prompt": "asked", "server_check": "checked", "storage": "stored"}
CONSENT_INCOMPLETE = "The scan couldn't read every file consent code could be in."
CONSENT_NOT_FOUND = "The scan found no consent code in the files it read."
CONSENT_BLIND_SPOT = ("The scan recognises consent checks and records only in some shapes of code, so a line it didn't "
                      "find may be one it couldn't read.")

AUTH_TEXT = ("These routes accept data, and we couldn't see a sign-in check on them: {routes}. Routes such as signup "
             "and login are often open by design. Should any of them accept only signed-in users, and if so, where is "
             "that checked, for example in a before_request hook, inside the handler, or at a gateway?")
AUTH_REASON = "The scan recognises a sign-in check only as an auth decorator placed under the route decorator."

VENDOR_TEXT = ("Your app uses these third-party services, and we couldn't see where they keep the data it sends them: "
               "{services}. Where does each of them keep that data?")
VENDOR_REASON = ("Where a service keeps data isn't written in code, and no storage setting in this repo places these "
                 "services' data.")

# Where the data is: what processing_basics cites, and what the consent question cites when nothing was found.
STORES = "stores {fields}"
TAKES = "takes data at {routes}"
APP_OPENING = "Your app {data}."
FORM_OPENING = "Your form at {place} asks people for consent."
DATA_NOUNS = {"fields": "this data", "routes": "this data", "form": "the form's data"}

# What a founder reads instead of a listing an earlier question already showed, when both rest on exactly the same
# places (display.py). Presentation only: the saved question keeps its listing.
LISTED_ABOVE = "the {count} {noun} listed above"
LISTED_ABOVE_ONE = "the {noun} listed above"
LISTED_NOUNS = {"fields": ("field", "fields"), "routes": ("route", "routes")}
COUNT_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
SAME_PLACES = "the same {places} as question {number}"

# processing_basics: one part per topic unknowns holds, in E10's order, named as unknowns names it.
PROCESSING_TOPICS = ("purpose_of_processing", "legal_basis", "retention_period")
PROCESSING_CANT_SHOW = {
    "purpose_of_processing": "what {noun} is used for",
    "legal_basis": "the legal basis for processing it",
    "retention_period": "how long it's kept",
}
PROCESSING_TEXT = "{opening} Code can't show {things}."
PROCESSING_PROMPTS = {
    "purpose_of_processing": "What is it used for? Name each use.",
    "legal_basis": "Which legal basis do you rely on to process it?",
    "retention_period": "How long do you keep it?",
}
PROCESSING_OPTIONS = {"purpose_of_processing": None, "legal_basis": "basis", "retention_period": "retention"}
PROCESSING_REASON = "No code can show these, so the scan always leaves them to you."

# ---------------------------------------------------------------------------
# Option sets: (value, label, detail). A detail is the prompt for optional words that go with that choice.
# ---------------------------------------------------------------------------

OPTIONS = {
    "verification": (
        ("nafath", "Nafath", ""),
        ("yakeen", "Yakeen", ""),
        ("absher", "Absher", ""),
        ("kyc_provider", "A KYC provider", "Which provider?"),
        ("another_way", "Another way", "How?"),
        ("not_verified", "We don't verify them", ""),
    ),
    "asked": (
        ("in_code", "In our app or website", "Which file?"),
        ("elsewhere", "Somewhere else", "Where?"),
        ("not_yet", "People aren't asked yet", ""),
    ),
    "checked": (
        ("in_code", "In our server code", "Which file or function?"),
        ("elsewhere", "Outside this codebase", "Where, for example a gateway or a consent platform?"),
        ("not_yet", "It isn't checked yet", ""),
    ),
    "stored": (
        ("in_code", "In our database or storage", "Which table, file or bucket?"),
        ("elsewhere", "Outside this codebase", "Where, for example a consent platform?"),
        ("not_yet", "It isn't stored yet", ""),
    ),
    "route": (
        ("open_by_design", "Open by design", ""),
        ("checked_elsewhere", "Signed-in users only, checked where the scan couldn't see",
         "Where, for example a before_request hook, inside the handler, or a gateway?"),
        ("not_checked_yet", "Should be signed-in users only, but it isn't checked yet", ""),
    ),
    "vendor": (
        ("in_saudi_arabia", "In Saudi Arabia", ""),
        ("outside_saudi_arabia", "Outside Saudi Arabia", "Where, if you know?"),
        ("no_personal_data", "We don't send it personal data", ""),
        ("not_known", "We don't know", ""),
    ),
    # The user's grounded set, checked against the Law's official text. All seven are offered on every repo: a founder
    # choosing legitimate interest beside Sensitive Data is Agent 4's to judge (EXPECTED.md, Known limits), never an
    # option to hide.
    "basis": (
        ("consent", "We asked for and got the user's explicit consent", ""),  # Art. 5(1)
        ("contract_or_law",  # Art. 6(2), one ground in Saudi law
         "It's necessary to fulfil a contract with the user, or required by another law", ""),
        ("users_interest",  # Art. 6(1); the evidence duty is IR Art. 14, to be checked against Agent 3's corpus
         "It serves the user's own interest and we couldn't reasonably reach them to ask first",
         "What evidence do you keep that it served the user's interest and that they couldn't be reached?"),
        ("legitimate_interest", "It's a legitimate business interest of ours", ""),  # Art. 6(4), added by M/148
        ("public_entity", "We're a public entity acting for security or judicial reasons", ""),  # Art. 6(3)
        ("none_apply", "None of these apply", ""),
        ("not_sure", "We're not sure", ""),
    ),
    "retention": (
        ("until_account_closed", "Until the person closes their account", "How soon after that is it deleted?"),
        ("fixed_period", "For a fixed period", "How long, counted from when?"),
        ("another_law", "As long as another law requires", "Which law?"),
        ("not_set", "No period is set yet", ""),
    ),
}
