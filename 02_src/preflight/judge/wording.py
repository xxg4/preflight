"""Every word Agent 4 writes in Python, and the article lists its rules read against.

The model writes three things and only three: a finding's ``summary``, the one-sentence ``why`` under each article it
keeps, and the lines of ``unclear_because``. Everything else a founder reads from Agent 4 is here.

``resolve_by.fact`` is the sentence Agent 5 prints under "things to confirm", with "Confirm " in front of it, so each
one is written in the second person and reads as a statement the founder can agree or disagree with. Because these are
statements rather than questions the founder must answer, a kind chosen slightly wrong costs a slightly-off sentence
rather than a wasted question, which is why the table below is generous rather than minimal.
"""

# ---------------------------------------------------------------------------
# Verdicts and severities
# ---------------------------------------------------------------------------

VIOLATED, UNCLEAR, SATISFIED = "violated", "unclear", "satisfied"
VERDICTS = (VIOLATED, UNCLEAR, SATISFIED)

HIGH, MEDIUM, LOW, NONE = "high", "medium", "low", "none"
SEVERITIES = (HIGH, MEDIUM, LOW, NONE)

# ---------------------------------------------------------------------------
# The Law's Sensitive Data, which a national ID is not
# ---------------------------------------------------------------------------
#
# Article 1's Sensitive Data list has never contained identifiers: not as first issued, and not as amended by Royal
# Decree M/148, which removed tribal origin, membership in associations, credit data and location data. So Agent 1's
# sensitive_identifier -- a national ID or Iqama number -- is not the Law's Sensitive Data and never makes legitimate
# interest unavailable. Checked against the official Arabic text.
# Agent 3 measured the same thing from the other side (rag/query_builder.py, TEMPLATES["sensitive_identifier"]): asking the index for "sensitive
# personal data" on a government ID reached LAW 26, marketing, and IR 26, health, neither of which binds an identity
# number. A national ID is still high severity here, under its own trigger, and the phrase below may never be used of
# it: a checklist test greps every summary for it.

SENSITIVE_CATEGORIES = ("health", "biometric")
IDENTIFIER_CATEGORIES = ("sensitive_identifier",)
SENSITIVE_DATA_PHRASE = "sensitive data"

# ---------------------------------------------------------------------------
# In-Kingdom storage is stated plainly
# ---------------------------------------------------------------------------
#
# A founder must never read "unclear" on a storage hint whose regions all resolve in_kingdom as doubt about where the
# data is. The location is the one thing that is settled: Agent 1 decided it in Python from a real line, and the
# rule-issued cross-border finding records it as satisfied. So the summary says so first, naming the city, and only
# then names what is still unclear.

# The country, not a preposition with it: the summary may say "in Saudi Arabia" or "inside Saudi Arabia", and a
# guard that only recognised one of them would prepend the sentence to a summary that already said it.
IN_KINGDOM_PHRASE = "Saudi Arabia"
IN_KINGDOM_OPENING = ("This line places the data in {city}, inside Saudi Arabia, which Agent 1 resolved from the line "
                      "itself. Open the summary by saying that plainly, name the city, and only then say what is "
                      "still unclear about this point.")

# ---------------------------------------------------------------------------
# Naming things the way a founder does
# ---------------------------------------------------------------------------
#
# Agent 5 prints these sentences straight to the founder, so nothing in them may be our word for a thing. A package
# is a library; the agreement is with the company behind it. A column is a code name; the data is a kind of personal
# data. And the founder's own words are quoted rather than spliced, because they type anything.

# The company behind each package of keywords.PACKAGE_PURPOSES: the party that actually receives the data, which is
# who a data processing agreement is with. A package with no entry here is named as a package and never guessed at.
PACKAGE_COMPANIES = {
    "@adyen/api-library": "Adyen", "adyen": "Adyen",
    "@amplitude/analytics-browser": "Amplitude", "amplitude-analytics": "Amplitude",
    "@anthropic-ai/sdk": "Anthropic", "anthropic": "Anthropic",
    "@auth0/auth0-react": "Auth0", "@auth0/nextjs-auth0": "Auth0", "auth0-python": "Auth0",
    "@aws-sdk/client-s3": "Amazon Web Services", "aws-sdk": "Amazon Web Services",
    "boto3": "Amazon Web Services", "amazon-cognito-identity-js": "Amazon Web Services",
    "@azure/msal-browser": "Microsoft", "msal": "Microsoft", "@azure/storage-blob": "Microsoft Azure",
    "azure-storage-blob": "Microsoft Azure",
    "@clerk/nextjs": "Clerk",
    "@geideasdk/payment-sdk-react-native": "Geidea",
    "@google-cloud/storage": "Google Cloud", "google-cloud-storage": "Google Cloud",
    "firebase": "Google Firebase", "firebase-admin": "Google Firebase",
    "react-ga4": "Google Analytics",
    "@network-international/react-native-ngenius": "Network International",
    "@paypal/paypal-js": "PayPal", "paypalrestsdk": "PayPal", "braintree": "Braintree",
    "@paytabs/react-native-clickpay": "ClickPay",
    "@paytabs/react-native-paytabs": "PayTabs", "com.paytabs.cordova.plugin": "PayTabs",
    "paytabs-ionic-native": "PayTabs", "paytabs_pt2": "PayTabs",
    "@segment/analytics-next": "Segment", "segment-analytics-python": "Segment",
    "@sendgrid/mail": "Twilio SendGrid", "sendgrid": "Twilio SendGrid",
    "@sentry/node": "Sentry", "@sentry/react": "Sentry", "sentry-sdk": "Sentry",
    "@stripe/stripe-js": "Stripe", "stripe": "Stripe",
    "@supabase/supabase-js": "Supabase", "supabase": "Supabase",
    "@tap-payments/card-sdk": "Tap Payments", "@tap-payments/card-web": "Tap Payments",
    "@tap-payments/checkout-v2": "Tap Payments", "@tap-payments/gosell": "Tap Payments",
    "@tap-payments/gosell-sdk-react-native": "Tap Payments",
    "@telrsdk/rn-telr-sdk": "Telr",
    "@vercel/analytics": "Vercel",
    "@vonage/server-sdk": "Vonage", "vonage": "Vonage",
    "algoliasearch": "Algolia",
    "cloudinary": "Cloudinary",
    "cordova-plugin-myfatoorah": "MyFatoorah", "myfatoorah-javascript": "MyFatoorah",
    "myfatoorah-reactnative": "MyFatoorah",
    "mailgun.js": "Mailgun",
    "mixpanel": "Mixpanel", "mixpanel-browser": "Mixpanel",
    "moyasar": "Moyasar", "react-native-moyasar-sdk": "Moyasar",
    "okta": "Okta", "openai": "OpenAI", "oss2": "Alibaba Cloud",
    "posthog": "PostHog", "posthog-js": "PostHog", "posthog-node": "PostHog",
    "postmark": "Postmark", "postmarker": "Postmark",
    "resend": "Resend", "slack-sdk": "Slack",
    "tabby-react-native-sdk": "Tabby", "tamara-sdk": "Tamara", "twilio": "Twilio",
}
# checkout-sdk is deliberately absent: the name does not confirm a vendor, and the dictionary's own rule is that only
# confirmed names are listed (EXPECTED.md, Known limits). It reads as "the checkout-sdk package" instead.
UNKNOWN_COMPANY = "the {package} package"

# The provider codes storage.region_facts resolves, as a founder would write them. "AWS eu-west-1" is how that region
# is named everywhere; "aws eu-west-1" is not.
PROVIDER_COMPANIES = {
    "aws": "AWS", "gcp": "Google Cloud", "azure": "Azure", "alibaba": "Alibaba Cloud",
    "huawei": "Huawei Cloud", "oracle": "Oracle Cloud", "tencent": "Tencent Cloud",
}

# A column's code name is not what the data is. Only the irregular ones need an entry: anything else becomes words by
# replacing its separators, so blood_type reads "the blood type". The code name follows in brackets either way, so a
# founder can find the column.
FIELD_WORDS = {
    "national_id": "the national ID numbers", "national_id_number": "the national ID numbers",
    "natid": "the national ID numbers", "civil_id": "the civil ID numbers",
    "iqama": "the Iqama numbers", "iqama_number": "the Iqama numbers", "iqama_no": "the Iqama numbers",
    "iqama_id": "the Iqama numbers",
    "email": "the email addresses", "phone": "the phone numbers", "mobile": "the mobile numbers",
    "date_of_birth": "the dates of birth", "dob": "the dates of birth",
    "name": "the names", "username": "the usernames", "address": "the addresses",
    "ip_address": "the IP addresses", "id_number": "the ID numbers",
}
FIELD_NAMED = "{words} you store ({field})"

# The founder's own words are quoted, never spliced into a sentence of ours: they type anything, including typos, and
# a sentence that reads as ours while carrying their words is one neither of us wrote.
QUOTED = '{where} (you said: "{said}")'
WHERE_BY_CHOICE = {
    "outside_saudi_arabia": "outside Saudi Arabia",
    "not_known": "wherever they keep it",
    "in_saudi_arabia": "inside Saudi Arabia",
    "no_personal_data": "wherever they keep it",
}

# ---------------------------------------------------------------------------
# resolve_by: the one fact that would settle an unclear finding
# ---------------------------------------------------------------------------

ROUTE_ACCESS = "route_access"
STORAGE_LOCATION = "storage_location"
TRANSFER_SAFEGUARDS = "transfer_safeguards"
VENDOR_AGREEMENT = "vendor_agreement"
SECURITY_CONTROLS = "security_controls"
RETENTION_PRACTICE = "retention_practice"
DATA_MINIMISATION = "data_minimisation"
RECORD_OF_PROCESSING = "record_of_processing"
CONSENT_EVIDENCE = "consent_evidence"
NOTICE_AT_COLLECTION = "notice_at_collection"
LEGAL_BASIS_EVIDENCE = "legal_basis_evidence"
# The controls the Law adds for Health Data (LAW 23, IR 26), a kind of its own: without it a clinic's patient records
# would draw only the records-of-processing duty.
HEALTH_DATA_CONTROLS = "health_data_controls"

# {name} is what the point is about: a field, a package, a route, or a place for a storage line. {where} is where the
# founder said the data goes, or the region a storage hint places the vendor's provider in.
RESOLVE_FACTS = {
    ROUTE_ACCESS: "only the callers you intend can reach {name}, and that is checked on every request",
    STORAGE_LOCATION: "you know which region {name} is in, and it is the one you intend",
    TRANSFER_SAFEGUARDS: "you have a data processing agreement with {name} covering the transfer {where}",
    VENDOR_AGREEMENT: "you have a written agreement with {name} covering the personal data you send it",
    SECURITY_CONTROLS: "the measures protecting {name} are written down and actually in place",
    RETENTION_PRACTICE: "{name} is actually deleted once the reason for holding it ends",
    DATA_MINIMISATION: "you need {name} for the purpose you gave, and keep no more of it than that",
    RECORD_OF_PROCESSING: "your record of processing activities lists {name}, what is in it and how long it is kept",
    CONSENT_EVIDENCE: "where consent is asked for, checked and recorded, if anywhere the scan could not read",
    NOTICE_AT_COLLECTION: ("people are told at {name} what their data is used for, who is collecting it and what "
                           "their rights are"),
    LEGAL_BASIS_EVIDENCE: "the legal basis you gave covers every use of the data you named",
    HEALTH_DATA_CONTROLS: ("the extra controls the Law sets for Health Data are in place for {name}: only the people "
                           "who need it to provide care can see it, and every stage of processing it is documented, "
                           "with someone named for each"),
}

# The same kind of fact reads differently depending on what the point is about. A transfer out of the Kingdom is
# something you sign an agreement about with a vendor and something you assess about a place; a notice is given at a
# route and given when you collect a field; and you sign an agreement with a provider, never with one of its regions.
# Anything not named here uses RESOLVE_FACTS; a None here means the sentence works better with nothing named at all,
# and falls to UNNAMED_FACTS.
FACTS_BY_POINT_KIND = {
    ("transfer_safeguards", "storage_hint"):
        "the personal data kept at {name} has been assessed for transfer outside the Kingdom, and you can show what "
        "protects it there",
    ("transfer_safeguards", "personal_data_field"): None,
    ("transfer_safeguards", "collection_endpoint"): None,
    ("transfer_safeguards", "consent_signal"): None,
    # {are} and {them} agree with the field's name: "the email addresses you store
    # are", but "the first name you store is" -- a generated name is singular unless it already ends in a plural s.
    ("notice_at_collection", "personal_data_field"):
        "people are told what {name} {are} used for, who is collecting {them} and what their rights are, at the "
        "point you collect {them}",
    # A storage line is a place data is kept, not a place it is collected.
    ("notice_at_collection", "storage_hint"):
        "people were told, when the data kept at {name} was collected, what it is used for, who is collecting it "
        "and what their rights are",
    ("retention_practice", "personal_data_field"):
        "{name} {are} actually deleted once the reason for holding {them} ends",
    ("data_minimisation", "personal_data_field"):
        "you need {name} for the purpose you gave, and keep no more of {them} than that",
    # A route is where data arrives, never the thing deleted or listed, so nothing reads "Confirm POST /removeTrip is
    # actually deleted".
    ("retention_practice", "collection_endpoint"):
        "the personal data that reaches {name} is actually deleted once the reason for holding it ends",
    ("record_of_processing", "collection_endpoint"):
        "your record of processing activities lists the personal data that reaches {name}, what it is for and how "
        "long it is kept",
    # A written agreement is with a service, never with a field or a route, so nothing reads "a written agreement with
    # the usernames you store". Such a point says the same thing without naming one.
    ("vendor_agreement", "personal_data_field"): None,
    ("vendor_agreement", "collection_endpoint"): None,
    # {name} is already the provider and its region, so naming the provider again would say it twice.
    ("vendor_agreement", "storage_hint"):
        "you have a written agreement covering the personal data you keep at {name}",
    ("retention_practice", "storage_hint"):
        "the personal data kept at {name} is actually deleted once the reason for holding it ends",
    ("data_minimisation", "storage_hint"): None,
    ("data_minimisation", "collection_endpoint"): None,
    # A column is kept in a record, and the controls are on the record: "for the names you store" read as if a name
    # were health data.
    ("health_data_controls", "personal_data_field"):
        "the extra controls the Law sets for Health Data are in place for the records that hold {name}: only the "
        "people who need them to provide care can see them, and every stage of processing them is documented, with "
        "someone named for each",
}

# A storage line that sets the region an API call is processed in keeps nothing there: microblog's translator sends
# post text to Azure's westus, and keeps nothing there. storage.is_api_region_header tells the two apart; these replace the storage-line sentences above.
API_REGION_FACTS = {
    TRANSFER_SAFEGUARDS: ("the personal data sent to {name} for processing has been assessed for transfer outside the "
                          "Kingdom, and you can show what protects it there"),
    VENDOR_AGREEMENT: "you have a written agreement covering the personal data you send to {name} for processing",
    RETENTION_PRACTICE: "the personal data you send to {name} for processing is not kept there once it is processed",
    NOTICE_AT_COLLECTION: ("people are told, when you collect the data you send to {name} for processing, what it is "
                           "used for, who receives it and what their rights are"),
    SECURITY_CONTROLS: "the measures protecting the personal data you send to {name} are written down and in place",
    RECORD_OF_PROCESSING: ("your record of processing activities lists the personal data you send to {name}, what it "
                           "is for and how long it is kept"),
}

# After "none of these apply" or "we're not sure" there is no basis to cover anything, so the legal-basis fact may not
# say "the legal basis you gave".
NO_BASIS_FACT = "you have a legal basis for each use of the data you named, and know which one it is"

# When nothing in the point names a field, a package, a route or a place, the sentence says the same thing without
# one, rather than naming the finding, which is our word for it and not the founder's.
UNNAMED_FACTS = {
    NOTICE_AT_COLLECTION: ("people are told what their data is used for, who is collecting it and what their rights "
                           "are, wherever you collect it"),
    RETENTION_PRACTICE: "the personal data your app stores is actually deleted once the reason for holding it ends",
    DATA_MINIMISATION: "you need every field you collect for the purpose you gave, and keep no more than that",
    SECURITY_CONTROLS: "the measures protecting the personal data your app stores are written down and in place",
    RECORD_OF_PROCESSING: "your record of processing activities lists this data, what is in it and how long it is kept",
    STORAGE_LOCATION: "you know which region this data is stored in, and it is the one you intend",
    VENDOR_AGREEMENT: "you have a written agreement with each service you send personal data to",
    ROUTE_ACCESS: "only the callers you intend can reach this route, and that is checked on every request",
    TRANSFER_SAFEGUARDS: ("the personal data that leaves the Kingdom has been assessed for transfer, and you can show "
                          "what protects it"),
    HEALTH_DATA_CONTROLS: ("the extra controls the Law sets for Health Data are in place: only the people who need it "
                           "to provide care can see it, and every stage of processing it is documented, with someone "
                           "named for each"),
}

# Which fact is worth confirming first when several articles survived. Read in this order rather than in the order
# the articles ranked: rank is Agent 3's fusion score, which measures how far two rankings agreed and not how much a
# duty matters to a founder, and using it to choose here would be the misuse EXPECTED.md warns against.
KIND_PRIORITY = (
    ROUTE_ACCESS,            # who can reach the data at all
    TRANSFER_SAFEGUARDS,     # whether it leaves the Kingdom
    STORAGE_LOCATION,        # where it sits
    VENDOR_AGREEMENT,        # who else holds it
    NOTICE_AT_COLLECTION,    # whether the people it belongs to were told
    CONSENT_EVIDENCE,        # whether their consent can be shown
    LEGAL_BASIS_EVIDENCE,    # whether a ground covers every use
    HEALTH_DATA_CONTROLS,    # whether Health Data has the controls the Law adds for it
    DATA_MINIMISATION,       # whether it was needed
    SECURITY_CONTROLS,       # how it is protected
    RETENTION_PRACTICE,      # when it goes
    RECORD_OF_PROCESSING,    # whether it is written down
)

# What a point with no article that applies and no kind/topic row is still missing. It is not a founder's fact.
NO_FACT = ("no article retrieved for this point was found to apply to it, so there is nothing here for you to "
           "confirm yet")

# ---------------------------------------------------------------------------
# When the model did not decide the point
# ---------------------------------------------------------------------------
#
# Both leave the point unclear, never satisfied and never violated, and rules.severity still gives it the severity
# its own facts earn. An empty gate says something about our retrieval; it says nothing about the founder.

NO_ARTICLES_SUMMARY = ("We could not find an article of the Law that settles this point, so we are not able to tell "
                       "you whether it is met. The evidence itself stands: it is beside this finding.")
NO_ARTICLES_BECAUSE = ("None of the articles the legal search returned for this point was found to apply to it, so "
                       "there was nothing to judge it against.")
FAILED_SUMMARY = ("We could not judge this point. The evidence behind it stands and is beside this finding, but the "
                  "verdict is ours to fix, not yours.")
FAILED_BECAUSE = "Judging this point failed, so no verdict was reached. This is our failure, not a gap in your code."

# A curated article was looked up from the founder's own answer and verified by hand against the indexed chunks, so
# it is kept whatever the gate says: it is the ground they claimed, and it is the article we are surest of.
CURATED_WHY = ("This is the article behind the legal basis you gave. It was looked up from your answer and checked "
               "by hand, not found by a search.")

# Which resolve_by kind an article points to, read after the two kind/topic rows below. (doc, article) only:
# a paragraph never changes which duty the article is.
ARTICLE_KINDS = {
    ("LAW", 29): TRANSFER_SAFEGUARDS,
    ("LAW", 8): VENDOR_AGREEMENT, ("IR", 17): VENDOR_AGREEMENT,
    ("LAW", 19): SECURITY_CONTROLS, ("IR", 23): SECURITY_CONTROLS,
    ("LAW", 18): RETENTION_PRACTICE, ("IR", 8): RETENTION_PRACTICE,
    ("LAW", 11): DATA_MINIMISATION, ("IR", 19): DATA_MINIMISATION, ("IR", 31): DATA_MINIMISATION,
    ("LAW", 28): DATA_MINIMISATION, ("LAW", 10): DATA_MINIMISATION,
    ("IR", 33): RECORD_OF_PROCESSING, ("LAW", 31): RECORD_OF_PROCESSING,
    ("LAW", 5): CONSENT_EVIDENCE, ("IR", 11): CONSENT_EVIDENCE, ("IR", 12): CONSENT_EVIDENCE,
    ("LAW", 12): NOTICE_AT_COLLECTION, ("LAW", 13): NOTICE_AT_COLLECTION, ("LAW", 14): NOTICE_AT_COLLECTION,
    ("IR", 4): NOTICE_AT_COLLECTION,
    # The Law's Health Data articles: LAW 23 restricts who may access it and process it, IR 26 sets the controls.
    ("LAW", 23): HEALTH_DATA_CONTROLS, ("IR", 26): HEALTH_DATA_CONTROLS,
}
# Every article of the Transfer Regulation is about a transfer, whatever its number.
TRANSFER_DOC = "TRANSFER"

# The default when nothing else matched, by the point's kind. A point whose kind is not here gets NO_FACT.
KIND_DEFAULTS = {
    "personal_data_field": NOTICE_AT_COLLECTION,
    "collection_endpoint": NOTICE_AT_COLLECTION,
    "consent_signal": NOTICE_AT_COLLECTION,
    "third_party_sdk": VENDOR_AGREEMENT,
    "storage_hint": SECURITY_CONTROLS,
    "legal_basis": LEGAL_BASIS_EVIDENCE,
}

DEFAULT_ELSEWHERE = "outside Saudi Arabia"

# ---------------------------------------------------------------------------
# The rule-issued cross-border finding
# ---------------------------------------------------------------------------
#
# Agent 3's cross-border scope excludes LAW 29 and the whole Transfer Regulation when Agent 1's region facts place
# every region inside the Kingdom, so such a point arrives with no transfer article at all and Agent 3 cannot tell the
# difference between "this duty is met" and "nobody looked" (EXPECTED.md, For Agent 4's author). Agent 4 issues the
# verdict itself and cites the article by direct lookup. This is the only finding_ref that does not resolve in
# legal_points, and a test pins that.

CROSS_BORDER_REF = "cross-border transfer"
CROSS_BORDER_ARTICLE = ("LAW", 29)
CROSS_BORDER_SUMMARY = ("Every region named in your configuration is inside Saudi Arabia ({cities}), so the personal "
                        "data this code stores does not leave the Kingdom and Article 29 is met. Agent 1 resolved "
                        "each region from the line itself, in Python.")
CROSS_BORDER_WHY = ("Article 29 governs transferring personal data outside the Kingdom. Nothing here is transferred "
                    "outside it, so its conditions do not arise.")

# ---------------------------------------------------------------------------
# What the three deterministic rules say
# ---------------------------------------------------------------------------

RULE_LEGITIMATE_INTEREST = "legitimate_interest_sensitive"
RULE_REGIONS_IN_KINGDOM = "regions_in_kingdom"
RULE_PURPOSE_BEYOND_BASIS = "purpose_beyond_basis"

RULE_SUMMARIES = {
    RULE_LEGITIMATE_INTEREST: ("You gave legitimate interest as your legal basis, and your code stores {fields}, "
                               "which the Law treats as Sensitive Data. Article 6(4) is not available for Sensitive "
                               "Data, and Implementing Regulation Article 16(1)(c) says the same, so this basis does "
                               "not cover that data."),
    RULE_PURPOSE_BEYOND_BASIS: ("You gave your legal basis as a contract or another law, and you named product "
                                "analytics as one of the things the data is used for. Your code confirms analytics "
                                "runs: {packages}. Analytics is not needed to fulfil an agreement with the person "
                                "whose data it is, so that one use has no legal basis you have stated."),
}
RULE_WHYS = {
    RULE_LEGITIMATE_INTEREST: ("This is the ground you claimed, and it excludes Sensitive Data, which is what your "
                               "code stores."),
    RULE_PURPOSE_BEYOND_BASIS: ("This is the ground you claimed. It covers processing in implementation of a prior "
                                "agreement with the person, which product analytics is not."),
}

# ---------------------------------------------------------------------------
# What the four rules on one point say
# ---------------------------------------------------------------------------
#
# Each decides one point from the founder's own answer, and beats the model (rules.point_rule). The first two decide
# the point and cite, by direct lookup, the articles the answer settles; the last two only take a violation back to
# unclear, because the breach they would count is carried elsewhere.

RULE_ROUTE_NOT_PROTECTED = "route_not_protected"
RULE_VENDOR_NO_PERSONAL_DATA = "vendor_no_personal_data"
RULE_CONSENT_NOT_THE_BASIS = "consent_not_the_basis"
RULE_ONE_BASIS_BREACH = "one_basis_breach"

# (doc, article, paragraph, why) for each article a deciding rule cites. LAW 19 and IR 23 are the duties the
# hospital-management key names for its point 12, an open route the founder said needs a sign-in check.
POINT_RULE_ARTICLES = {
    RULE_ROUTE_NOT_PROTECTED: (
        ("LAW", 19, None, "The controller must have the measures in place that protect personal data. You said this "
                          "route needs a sign-in check, and it has none."),
        ("IR", 23, None, "The controller must take the security measures that limit the risk of a personal data "
                         "breach. A route you say should be closed, and is open, is that risk."),
    ),
    RULE_VENDOR_NO_PERSONAL_DATA: (
        ("IR", 17, 1, "A controller needs a written agreement with each processor of its personal data. You said "
                      "{company} processes none of yours."),
        ("LAW", 29, None, "Article 29 governs sending personal data outside the Kingdom. You said none is sent to "
                          "{company}."),
    ),
}

POINT_RULE_SUMMARIES = {
    RULE_ROUTE_NOT_PROTECTED: ("You said {route} ({where}) should accept only signed-in users, and that it doesn't "
                               "check yet. That is your own answer that a protection this route needs is missing, so "
                               "anyone can reach it today."),
    RULE_VENDOR_NO_PERSONAL_DATA: ("You said you send {company} no personal data, so there is no processing agreement "
                                   "or transfer to assess for it. This rests on your answer: the code shows the "
                                   "package, not what your app sends through it."),
    RULE_CONSENT_NOT_THE_BASIS: ("Your legal basis is {basis}, not consent, so a missing consent step is not a breach "
                                 "here: consent is needed only where it is the ground you rely on. Whether {basis} "
                                 "covers every use you named is checked on the legal-basis point."),
    RULE_ONE_BASIS_BREACH: ("You named no legal basis, and that is recorded once, as a breach on the legal-basis "
                            "point. This point turns on the same missing basis, so it is left open here rather than "
                            "counted as a second breach."),
}
POINT_RULE_BECAUSE = {
    RULE_CONSENT_NOT_THE_BASIS: ("Consent is not the ground you gave, so its absence is not a breach. What stays open "
                                 "is whether {basis} covers every use you named."),
    RULE_ONE_BASIS_BREACH: ("You named no legal basis. That is one breach, carried by the legal-basis point, and it "
                            "is not counted again here."),
}

# The grounds of Article 6 as a sentence names them, for the founder's answer to processing_basics.legal_basis.
BASIS_WORDS = {
    "contract_or_law": "a contract or another law",
    "users_interest": "the person's own interest",
    "legitimate_interest": "legitimate interest",
    "public_entity": "a public entity's duty",
}
