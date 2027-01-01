"""Every word Agent 5 says. No model writes any of it.

Agent 5 turns Agent 4's findings into a to-do list and one line of verdict. It recommends; it never judges, and it
never adds a fact Agent 4 did not establish. So the only things here are the shape of an action, the effort table,
the three verdict lines and the disclaimer.

An action names the file and line where there is one, says what to change rather than what the law says, and is
ordered by severity and then by effort, so the quick wins inside a severity come first.
"""

# ---------------------------------------------------------------------------
# The launch verdict
# ---------------------------------------------------------------------------

NOT_READY = "Not ready to launch"
REVIEW = "Review before launch"
NO_MAJOR_ISSUES = "No major issues found"
VERDICTS = (NOT_READY, REVIEW, NO_MAJOR_ISSUES)

REASON_NOT_READY = ("{violations} at high severity, which is what a founder has to fix before launching. "
                    "{rest}")
REASON_REVIEW_VIOLATION = "{violations} to fix, and {unclear} we could not settle. {rest}"
REASON_REVIEW_UNCLEAR = ("Nothing we can call a violation, but {high} we could not settle, and that is where the "
                         "risk is. {rest}")
REASON_NO_MAJOR = "Nothing we can call a violation, and nothing serious left open. {rest}"
REASON_INCOMPLETE = ("{count} of the points could not be judged at all, so this is not a clean bill of health: it is "
                     "as far as we got.")

# The tail of that line, built from whichever of the two counts is not zero. A count of none is said by leaving it
# out: a repo where nothing came back satisfied is not told "no duty we could see
# evidence for". "Things to confirm" counts the numbered items a founder sees, not the findings behind them.
REST_BOTH = "{confirmations} to confirm; {satisfied}."
REST_CONFIRMATIONS = "{confirmations} to confirm."
REST_SATISFIED = "Nothing left to confirm; {satisfied}."
REST_NEITHER = "Nothing left to confirm."

# What the counts are called in that line, singular and plural. The satisfied count carries its own verb, so one duty
# "is met" and two "are met".
NOUNS = {
    "violation": ("one violation", "{count} violations"),
    "unclear": ("one point", "{count} points"),
    "high": ("one high-severity point", "{count} high-severity points"),
    "confirmation": ("one thing", "{count} things"),
    "satisfied": ("one duty we could confirm is met", "{count} duties we could confirm are met"),
}

# An all-clear needs a full read. A clinic API's ten routes went unread and its
# report said "No major issues found": a scan that did not read the code has shown nothing about it. So the all-clear
# needs every finder to have read everything it was meant to read, and the line names what it did not. A skipped
# binary file -- a database, an export -- is not code a finder was meant to read, so it does not block the all-clear;
# it is listed under things to confirm, because it can hold real people's data. Nor does a bundled copy of a published
# library: it is not the founder's code, and it is listed under things to confirm too.
FINDER_NAMES = {
    "personal_data_fields": "the scan for personal data",
    "third_party_sdks": "the scan for third-party services",
    "collection_endpoints": "the scan for routes that collect data",
    "consent_signals": "the scan for consent",
    "storage_hints": "the scan for where data is stored",
}
REASON_UNREAD = ("We could not read all of your code: {what}. So this is not a clean bill of health: it is as far as "
                 "we could read.")
UNREAD_BY_FINDER = "{finder} could not fully read {files}"
UNREAD_FINDER_FAILED = "{finder} did not complete"
UNREAD_BY_COLLECTOR = "{files} could not be read at all"

# Which kinds of action are about where data is held, and so open with the in-Kingdom line when a storage line
# in the group resolves inside the Kingdom. A privacy-notice action is not about where data is held, and opening it
# with "Your data is held in Dammam" read as if it were.
IN_KINGDOM_KINDS = ("vendor_agreement", "security_controls", "storage_location", "transfer_safeguards")

# ---------------------------------------------------------------------------
# The disclaimer, the same in every state
# ---------------------------------------------------------------------------

DISCLAIMER = (
    "This is advisory output, not legal advice. It is produced by reading your code and the answers you gave, and it "
    "cannot see everything: a duty shown here as satisfied means we found evidence that it is met, never that you "
    "comply. Nothing here is a finding by a regulator. Have a qualified adviser review anything that matters before "
    "you launch."
)

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

FIX, CONFIRM = "fix", "confirm"

SMALL, MEDIUM, LARGE = "small", "medium", "large"
EFFORTS = (SMALL, MEDIUM, LARGE)

# One row per resolve_by kind and per rule, set here and never by the model. Effort is how much work the fix is, not
# how much it matters: severity already carries that, and ordering by severity and then by effort puts the quick wins
# inside a severity first.
EFFORT = {
    "record_of_processing": SMALL,
    "storage_location": SMALL,
    "legal_basis_evidence": SMALL,
    "unread_files": SMALL,
    "health_data_controls": MEDIUM,
    "notice_at_collection": MEDIUM,
    "route_access": MEDIUM,
    "retention_practice": MEDIUM,
    "data_minimisation": MEDIUM,
    "security_controls": MEDIUM,
    "consent_evidence": MEDIUM,
    "vendor_agreement": LARGE,          # someone else has to sign it
    "transfer_safeguards": LARGE,       # an assessment, and usually a contract too
    "purpose_beyond_basis": MEDIUM,
    "legitimate_interest_sensitive": LARGE,
    "no_legal_basis": MEDIUM,           # choosing a basis, and for most startups building the consent step
    "route_not_protected": SMALL,       # a decorator or a hook on each route the founder named
    "bundled_libraries": SMALL,
    "": MEDIUM,
}

# What each group of findings is called in the list, and what to do about it. Imperative, and about the change rather
# than about the Law: the articles travel beside the action for anyone who wants them.
TITLES = {
    "transfer_safeguards": "Document what protects the data that leaves Saudi Arabia",
    "vendor_agreement": "Put written agreements in place with the services that hold your data",
    "notice_at_collection": "Tell people what you collect and why, where you collect it",
    "route_access": "Settle who can reach these routes",
    "retention_practice": "Delete personal data once the reason for holding it ends",
    "data_minimisation": "Keep only the fields you need for the purpose you gave",
    "security_controls": "Write down the measures that protect your data",
    "record_of_processing": "Keep a record of your processing activities",
    "storage_location": "Find out which region your storage is in",
    "consent_evidence": "Show where consent is asked for, checked and recorded",
    "legal_basis_evidence": "Check your legal basis covers every use",
    "unread_files": "Check the files the scan could not read",
    "bundled_libraries": "Check the libraries bundled into your repository",
    "health_data_controls": "Put the extra controls for health data in place",
    "": "Look at these points yourself",
}

CHANGES = {
    "transfer_safeguards": ("Before personal data leaves the Kingdom, assess the transfer and write the assessment "
                            "down, and make sure your contract with each service covers it."),
    "vendor_agreement": ("Sign a written agreement with each service that processes personal data for you, covering "
                         "what they may do with it and what happens when you stop using them."),
    "notice_at_collection": ("Put a privacy notice where people hand you their data, saying what it is for, who is "
                             "collecting it, how long you keep it and what rights they have."),
    "route_access": ("Decide for each route whether it should be open, and put the check where the next person "
                     "reading the code will see it."),
    "retention_practice": ("Set a retention period, and make the deletion actually happen -- a scheduled job, or a "
                           "documented step someone owns."),
    "data_minimisation": ("Drop any field you cannot tie to the purpose you gave, and stop collecting it rather than "
                          "keeping it unused."),
    "security_controls": ("Write down the controls protecting this data -- access, encryption, backups -- and check "
                          "they are actually in place."),
    "record_of_processing": ("Keep a record of what personal data you process, why, where it is kept and how long "
                             "for. It is a document, not a change to the code."),
    "storage_location": "Find out which region each store is in, and set it explicitly rather than by default.",
    "consent_evidence": ("Make consent visible in one place: where it is asked for, where the server checks it, and "
                         "where the record is kept."),
    "legal_basis_evidence": ("Write down which basis covers each use of the data. If one use has no basis, either "
                             "stop that use or find a basis for it."),
    "health_data_controls": ("Limit who can see health data to the people who need it to provide care, document "
                             "every stage of processing it, and name who is responsible for each stage. The Law adds "
                             "these controls for health data on top of the usual ones."),
    # Said of one file or of several, as the bundled-library fact is: one binary file is never "these files".
    "unread_files": ("The scan skipped {these_files} because {they_are} binary, so nothing in {them} was read. A "
                     "database or data export committed to your repository can hold real people's personal data, and "
                     "anyone who can read the repository can read it too."),
    "bundled_libraries": ("The scan did not read these files as your code: each opens with, or sits in a folder "
                          "beside, the licence banner of a published library, and carries that library's name. If you "
                          "changed any of them, or put your own code among them, the scan has not seen that code."),
    "": ("We could not find an article that settles these points, so there is nothing for us to recommend. The "
         "evidence is beside each finding: read it and decide."),
}

# The legal-basis confirmation after "none of these apply" or "we're not sure", which may not speak of "your legal
# basis" as if one had been given.
TITLES_NO_BASIS = {
    "legal_basis_evidence": "Find a legal basis for each use of the data",
}

# A fix is named after what the founder actually did. Most come from a rule. A violation the model found with no rule
# behind it gets one too, so the plan never says there is nothing to recommend: a legal-basis point judged violated
# when the founder named no ground -- none_apply or not_sure -- is NO_LEGAL_BASIS, and any other such violation is
# named for the duty its articles state, as a thing to confirm is (agent._fix_name).
#
# **A fix never shares a title with a thing to confirm**, or a report would print one duty's title twice, once as a
# fix and once as a thing to confirm. So every duty has a fix title of its own, written as the change to make, and a
# test holds the two lists apart. A fix's change reads CHANGES when
# FIX_CHANGES has nothing better to say.
NO_LEGAL_BASIS = "no_legal_basis"

FIX_TITLES = {
    "purpose_beyond_basis": "Get consent for product analytics, or stop the analytics",
    "legitimate_interest_sensitive": "Choose a basis that covers the sensitive data you store",
    "regions_in_kingdom": "",
    NO_LEGAL_BASIS: "Choose a legal basis for each use before you process the data",
    "route_not_protected": "Add the sign-in check you said these routes need",
    "retention_practice": "Set how long you keep each kind of data, and delete it when that time is up",
    "transfer_safeguards": "Assess each transfer outside Saudi Arabia before the data goes",
    "vendor_agreement": "Sign an agreement with each service that processes your data",
    "notice_at_collection": "Add a privacy notice where you collect personal data",
    "route_access": "Restrict these routes to the callers who should reach them",
    "data_minimisation": "Stop collecting the fields you don't need",
    "security_controls": "Put the missing security measures in place",
    "record_of_processing": "Write your record of processing activities",
    "storage_location": "Set your storage region explicitly",
    "consent_evidence": "Build the consent step: ask for it, check it and record it",
    "legal_basis_evidence": "Match a legal basis to each use of the data",
    "health_data_controls": "Add the controls the Law requires for health data",
    "": "Decide how to fix these points",
}
FIX_CHANGES = {
    "purpose_beyond_basis": ("You gave a contract or another law as your basis, and that does not cover product "
                             "analytics. Either ask people for consent to analytics before any data reaches the "
                             "analytics service and keep the record, or take the analytics out."),
    "legitimate_interest_sensitive": ("Legitimate interest is not available for the Law's Sensitive Data. Either "
                                      "stop processing that data or rely on a basis that does cover it, which for "
                                      "most startups means explicit consent."),
    NO_LEGAL_BASIS: ("You answered that no legal basis applies to this data, or that you are not sure which one does. "
                     "Without a basis the data cannot be processed at all. Choose one for each use you named. For most "
                     "startups that means explicit consent, asked for before the data is collected, with a record kept "
                     "of each consent."),
    "retention_practice": ("Keeping personal data after the reason for holding it has ended is not allowed. Set a "
                           "retention period for each kind of data, delete it when the period ends, and make the "
                           "deletion actually happen -- a scheduled job, or a documented step someone owns."),
    "route_not_protected": ("You said these routes should accept only signed-in users, and they don't check yet. Add "
                            "the check to each one where the next person reading the code will see it -- a sign-in "
                            "decorator on the route, or a hook that runs before it -- and make sure a request from "
                            "someone who isn't signed in is refused."),
    "": ("These points were judged violated, and no article behind them names one change to make. Read each "
         "finding's summary and articles, decide the change, and make it."),
}

# Each finding's own "the one fact that would settle it", as Agent 5 prints it.
CONFIRM_LINE = "Confirm {fact}."

# Two actions come from the scan rather than from a finding, made by a fixed rule from what the scan skipped. Both are
# low: they are minor, and they come out the same on every run, so they rank after the findings' own actions.
# A finding's severity is still Agent 4's alone, high or medium
# from its point's own facts, and an action made from findings takes the most serious of them.
FROM_THE_SCAN_SEVERITY = "low"

# The first: a binary file the scan skipped. Its fact names the file, which has no line to point at.
UNREAD_FILES = "unread_files"
UNREAD_FILE_FACT = "{file} holds no real person's data, or it is taken out of the repository"

# The other: a bundled copy of a published library the scan did not read as the founder's code. It does not hold the
# all-clear back, and it is confirmed once per library rather than once per file: flask-base's CKEditor is 142 files.
BUNDLED_LIBRARIES = "bundled_libraries"
BUNDLED_LIBRARY_FACT = ("the {library} {files} {where} {are} the published library, with none of your own code "
                        "in {them}")

# The storage wording rule. An in-Kingdom location is stated as confirmed, with its
# city, before anything still unclear -- so a founder never reads a list of things to confirm as doubt about where
# their data is. Agent 4 does the same for a summary; this is the same fact, said in the same place in the sentence.
IN_KINGDOM_FIRST = ("Your data is held in {cities}, inside Saudi Arabia, which is confirmed from your own "
                    "configuration. What is still open here:")
