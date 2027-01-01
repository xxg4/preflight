"""Every word the web server says. The agents' own words stay in their own wording modules.

The step names and descriptions are the design mock-up's (kept at the tag before-final-cleanup). What a check is doing
is never guessed from a timer: jobs.py sets the step as each agent's entry point is entered, and these are only the
words for it.
"""

# ---------------------------------------------------------------------------
# The five steps of a check, one per agent, as the page names them
# ---------------------------------------------------------------------------

READER, INTERVIEWER, RESEARCHER, JUDGE, ADVISOR = "reader", "interviewer", "researcher", "judge", "advisor"
STEPS = (READER, INTERVIEWER, RESEARCHER, JUDGE, ADVISOR)

STEP_NAMES = {
    READER: "The Reader",
    INTERVIEWER: "The Interviewer",
    RESEARCHER: "The Researcher",
    JUDGE: "The Judge",
    ADVISOR: "The Advisor",
}

# The same names inside a sentence: "while the Researcher was looking up the law".
STEP_IN_A_SENTENCE = {step: name.replace("The ", "the ", 1) for step, name in STEP_NAMES.items()}

STEP_DETAILS = {
    READER: ("Reading your code for personal data, outside services, routes that collect data, consent, and where "
             "data is stored."),
    INTERVIEWER: "Recording your answers to the questions the code can't show.",
    RESEARCHER: ("Finding the articles of the Law, the Implementing Regulation and the Transfer Regulation that "
                 "apply."),
    JUDGE: "Deciding, point by point, whether each duty is violated, unclear or met.",
    ADVISOR: "Writing your to-do list and the launch verdict.",
}

# The sub-steps the agents' own log lines show (jobs.Progress), and the wait for another check.
CLONING = "Downloading a copy of your repository. It is deleted as soon as the code has been read."
UNPACKING = "Unpacking your archive. It is deleted as soon as the code has been read."
CHOOSING = "Choosing the questions only you can answer."
QUEUED = "Waiting for another check on this server to finish."
POINTS_DECIDED = "{done} of {total} points decided."

# What each step was doing, for an error that stopped it: "while the Researcher was looking up the law".
DOING = {
    READER: "reading your code",
    INTERVIEWER: "recording your answers",
    RESEARCHER: "looking up the law",
    JUDGE: "judging each point",
    ADVISOR: "writing your plan",
}

# ---------------------------------------------------------------------------
# The questions: a short title for each, beside the question's own words
# ---------------------------------------------------------------------------

QUESTION_TITLES = {
    "national_id_verification": "National ID checks",
    "consent_mechanism": "Consent",
    "endpoint_auth": "Sign-in on routes",
    "vendor_data_location": "Where your services keep data",
    "processing_basics": "Purpose, legal basis, retention",
}

NOT_ANSWERED = "Not answered"
YOU_SAID = "{label} (you said: “{text}”)"
QUOTED = "“{text}”"

# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

# Agent 5's three verdicts, as the page colours them. The words are Agent 5's own (advise/wording.py).
TONES = {
    "Not ready to launch": "not_ready",
    "Review before launch": "review",
    "No major issues found": "no_issues",
}

NOT_JUDGED = ("{count} could not be judged, which is our failure and not a gap in your code. Nothing about {them} is "
              "claimed either way.")
POINT_NOUNS = ("One point", "{count} points")

# A duty Agent 4 found evidence for, titled in words a founder reads as done, never our internal name for the point.
# Keyed as Agent 5 names what a finding is about (advise.agent._fix_name): the two
# rules that can issue satisfied, then each duty the model may find met, then none. A test holds the keys to every
# way a finding can come back satisfied.
MET_TITLES = {
    "regions_in_kingdom": "Your data stays in Saudi Arabia",
    "vendor_no_personal_data": "You send {company} no personal data",
    "transfer_safeguards": "What protects the data leaving Saudi Arabia is in place",
    "vendor_agreement": "You have an agreement with each service that holds the data",
    "notice_at_collection": "People are told what you collect and why",
    "route_access": "Only the callers you intend can reach this route",
    "retention_practice": "Personal data is deleted once you no longer need it",
    "data_minimisation": "You collect only what the purpose needs",
    "security_controls": "The measures that protect the data are in place",
    "record_of_processing": "You keep a record of your processing",
    "storage_location": "You know which region the data is stored in",
    "consent_evidence": "Consent is asked for, checked and recorded",
    "legal_basis_evidence": "Your legal basis is one the Law recognises",
    "health_data_controls": "The extra controls for health data are in place",
    "": "A duty we checked is met",
}
MET_IN_KINGDOM_CITIES = "Your data stays in Saudi Arabia, in {cities}"
MET_BASIS_NAMED = "Your legal basis, {basis}, is one the Law recognises"
MET_NO_DATA_TO_A_SERVICE = "You send this service no personal data"

# The law box of the two things to confirm Agent 5 makes by rule from what the scan skipped, the binary files and the
# bundled libraries. No finding is behind either, so neither cites an article: each is
# about what the scan could read, and this one plain line stands where an article would.
NO_ARTICLE_FROM_THE_SCAN = "No article applies — this is about what the scan could read, not a duty under the Law."

# ---------------------------------------------------------------------------
# Errors: a title, and what happened in words a founder can act on
# ---------------------------------------------------------------------------

BAD_LINK, NOT_FOUND, CLONE_FAILED = "bad_link", "not_found", "clone_failed"
NOT_A_ZIP, TOO_LARGE, UNSAFE = "not_a_zip", "too_large", "unsafe_archive"
AI_UNAVAILABLE, SERVER_SETUP, UNREADABLE, INTERNAL = "ai_unavailable", "server_setup", "unreadable", "internal"
NO_CREDIT, SPEND_LIMIT = "no_credit", "spend_limit"
NO_SUCH_CHECK, NOT_WAITING, BAD_ANSWERS = "no_such_check", "not_waiting", "bad_answers"

TITLES = {
    BAD_LINK: "That link can't be scanned",
    NOT_FOUND: "We couldn't open that repository",
    CLONE_FAILED: "We couldn't download that repository",
    AI_UNAVAILABLE: "The AI service didn't respond",
    NO_CREDIT: "The OpenAI account has no credit left",
    SPEND_LIMIT: "The OpenAI project has reached its spending limit",
    SERVER_SETUP: "This server isn't ready to run a check",
    UNREADABLE: "We couldn't read that repository",
    INTERNAL: "Couldn't finish the check",
    NO_SUCH_CHECK: "There is no such check",
    NOT_WAITING: "That can't be done now",
    BAD_ANSWERS: "Those answers don't fit the questions",
    NOT_A_ZIP: "That isn't a .zip file",
    TOO_LARGE: "That archive is too large",
    UNSAFE: "That archive can't be unpacked safely",
}

# An uploaded archive, refused before anything from it reaches the scan (uploads.py). Each kind has one title above
# and one message per reason here.
NOT_A_ZIP_MESSAGE = "Preflight takes a .zip of your code. On GitHub: Code → Download ZIP."
NOT_A_ZIP_CONTENT_MESSAGE = ("The file is named .zip, but it isn't a zip archive, or it is damaged. On GitHub: Code → "
                             "Download ZIP.")
EMPTY_ARCHIVE_MESSAGE = "The .zip holds no files to scan."
LEAVE_OUT = "Leave out what isn't code, such as build output, dependencies or data files, and try again."
UPLOAD_TOO_LARGE_MESSAGE = f"A .zip can be up to 200 MB. {LEAVE_OUT}"
UNPACKS_TOO_LARGE_MESSAGE = f"It unpacks to more than 1 GB. {LEAVE_OUT}"
TOO_MANY_ENTRIES_MESSAGE = f"It holds more than 50,000 files and folders. {LEAVE_OUT}"
UNSAFE_PATH_MESSAGE = ("One of its entries would be written outside the folder it is unpacked into, or has a name this "
                       "machine can't store as a plain file. Nothing from it was kept.")
ENCRYPTED_MESSAGE = "It is password-protected. Make a .zip without a password and try again."
DUPLICATE_MESSAGE = "Two of its entries have the same name. Make a fresh .zip of your code and try again."
COMPRESSION_MESSAGE = ("It is compressed in a way Preflight can't read. Make a standard .zip, as GitHub's Download ZIP "
                       "is, and try again.")
DAMAGED_MESSAGE = ("It couldn't be unpacked: it may be damaged, or hold a path too long for this machine. Nothing from "
                   "it was kept.")

BAD_LINK_MESSAGE = "{reason} Paste the link to a public repository, such as https://github.com/owner/repo."
# Only with run_web.py's developer switch on, which is the only time the server speaks of folders.
NOT_A_FOLDER_MESSAGE = ("That is neither a public repository's https:// link nor a folder on this machine. The "
                        "developer switch is on, so either is accepted.")
NOT_FOUND_MESSAGE = ("It may be private, or the link may be mistyped. Preflight can only scan public repositories for "
                     "now. Check the link, or make the repository public, and try again.")
CLONE_FAILED_MESSAGE = "{reason}. Nothing was scanned. Check the link and your connection, and try again."
AI_UNAVAILABLE_MESSAGE = ("We hit a problem while {step} was {doing}: the AI service didn't give a usable answer. "
                          "Nothing in your code was changed. Try again, or come back later.")
# A spent quota (OpenAI's insufficient_quota), said as what it is rather than as the service not answering.
# Retrying cannot help until someone adds credit, so the message says to do that first.
NO_CREDIT_MESSAGE = ("We hit a problem while {step} was {doing}: the OpenAI account this server uses has no credit "
                     "left, so the AI service refused the request. Nothing in your code was changed. Add credit to "
                     "the account, then try again.")
# The spending limit set for the OpenAI project, reached (project_spend_limit_exceeded): the account may
# still hold credit, so this is said apart from it.
SPEND_LIMIT_MESSAGE = ("We hit a problem while {step} was {doing}: the OpenAI project this server uses has reached "
                       "its spending limit, so the AI service refused the request. Nothing in your code was changed. "
                       "Raise the project's limit, then try again.")
# When the OpenAI account ran out of credit, or its project reached its spending limit, while the Judge was working,
# the rest of the points were never judged, and the page says why rather than leaving it to the log.
# The report is still shown: every point that was judged stands.
NOT_JUDGED_SPENT = {
    NO_CREDIT: ("{count} could not be judged: the OpenAI account this server uses ran out of credit while the Judge "
                "was working. That is not a gap in your code, and nothing about {them} is claimed either way. Add "
                "credit to the account, then try again."),
    SPEND_LIMIT: ("{count} could not be judged: the OpenAI project this server uses reached its spending limit while "
                  "the Judge was working. That is not a gap in your code, and nothing about {them} is claimed either "
                  "way. Raise the project's limit, then try again."),
}
UNREADABLE_MESSAGE = "The Reader couldn't read any of its files, so nothing was checked."
INTERNAL_MESSAGE = ("Something went wrong on our side while {step} was {doing} ({error}). Nothing in your code was "
                    "changed. Try again, or come back later.")
NO_SUCH_CHECK_MESSAGE = "This server doesn't hold that check. It may have been restarted since: start a new one."
NOT_WAITING_MESSAGE = "This check is not {waiting_for} right now."
NO_STATE_YET = "This check hasn't finished reading your code yet, so there is nothing to download."

# Why this server can't run a check at all, each named before a founder spends time on the questions.
NO_KEY = ("The AI service isn't set up: OPENAI_API_KEY isn't set in the environment this server was started in. Set "
          "it and restart the server.")
TRACING_ON = ("LangSmith tracing is on in this server's process, so the agents would upload your code. Start the "
              "server with LANGSMITH_TRACING=false.")
NO_GIT = "git isn't installed or isn't on PATH, so no repository can be downloaded."
NO_INDEX = ("The Researcher's legal index isn't built. Build it once, from agent3/, with "
            "python -m rag.store --models openai-3-large, and restart the server.")
NO_AGENT_3 = ("The Researcher's packages aren't installed in this server's venv. Install the repo root's "
              "requirements.txt and restart the server.")

# What a retry does: resume runs the stages the state lacks, from the last state an agent wrote; rescan starts over.
RESUME, RESCAN = "resume", "rescan"
