"""Turn the scanning agent's evidence and the founder's answers into findings.

    build_findings(agent1, agent2=None) -> [Finding]

Agent 1 scans a repository and reports what it saw: personal data fields, third-party SDKs,
collection endpoints, storage hints and whether it found any consent mechanism. Agent 2 asks the
founder what code cannot show (purpose, legal basis, retention, where a vendor keeps data) and
records the answers. One finding is one thing to check: a piece of code evidence, the answers
attached to it, and a topic that rag/query_builder.py turns into search queries.

    Finding = {"finding_ref", "kind", "topic", "code_evidence": [...], "answers": [...]}

finding_ref names the thing in the words a person would use, and is stable because it is built
from the evidence itself:

    national_id at models/user.py:14          a personal data field
    mixpanel at requirements.txt:8            a third-party SDK
    POST /api/signup at app/routes.py:33      a collection endpoint
    AWS_REGION=eu-west-1 at .env.example:3    a storage hint
    no consent mechanism found                consent_signals.found is false
    founder answer q2 (retention_period)      an answer that matches no code evidence

Two input shapes are accepted, and both end up as the same findings:

- The approved agent output (tests/fixtures/preflight_clean_repo.json): one document that also
  carries "questions" and "answers". A question points at its evidence with
  why_asked.evidence[] = {"key", "index", "source", "line"}, each part may point at its own with
  "about", and an answer is {"question_id", "parts": [{"part_id", "status", "choice", "text"}]}.
- The simpler example in the step prompt (tests/fixtures/agent1_example.json and
  agent2_example.json): a separate questions document, where why_asked is a sentence naming a
  location ("national_id at models/user.py:14") and answers is {question id: answer}.

An answer is attached to the finding its question points at: by the evidence pointer when there is
one, otherwise by the source:line written in why_asked. An answer that matches nothing becomes a
finding of its own, because something was learned that no code shows.

Nothing here judges compliance or cites an article; it only says what was seen and what was said.
"""

from __future__ import annotations

import json
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from rag import pointers as refs   # the module; pointers() below is this file's own function

# The lists Agent 1 reports, in the order findings are built:
# (key in the scan, the finding's kind, the field naming it, the field holding its topic)
EVIDENCE_LISTS = (
    ("personal_data_fields", "personal_data_field", "field", "category"),
    ("third_party_sdks", "third_party_sdk", "package", "purpose_guess"),
    ("collection_endpoints", "collection_endpoint", "route", None),
    ("storage_hints", "storage_hint", "signal", None),
)

NO_CONSENT_REF = "no consent mechanism found"
# The three answered parts of Agent 2's consent question, by the id read_answers gives them.
CONSENT_ANSWER_IDS = ("consent_mechanism.ui_prompt", "consent_mechanism.server_check",
                      "consent_mechanism.storage")

# Cloud-storage SDKs whose provider has region tables behind it, so a storage hint can place the
# data they send. Copied from Agent 2's clarify/wording.PACKAGE_PROVIDERS, which answers the same
# question when it decides which vendors to ask the founder about: the two must not disagree, or
# Agent 3 cites a transfer for a vendor Agent 2 never thought worth asking about. Every other
# package has no provider here, so nothing places it and its own signal stands.
PACKAGE_PROVIDERS = {
    "boto3": "aws", "aws-sdk": "aws", "@aws-sdk/client-s3": "aws",
    "google-cloud-storage": "gcp", "@google-cloud/storage": "gcp", "firebase-admin": "gcp", "firebase": "gcp",
    "azure-storage-blob": "azure", "@azure/storage-blob": "azure",
    "oss2": "alibaba",
}

# Topics with no field of their own in the scan.
TOPIC_COLLECTION = "collection_endpoint"
TOPIC_CROSS_BORDER = "cross_border"
TOPIC_CONSENT = "consent"
TOPIC_PERSONAL_DATA = "personal_data"

# A source:line written inside a why_asked sentence, e.g. "national_id at models/user.py:14".
LOCATION = re.compile(r"[\w./\\-]*[\w-]\.[A-Za-z0-9]+:\d+")

# Answers that decide a topic instead of the scan's guess. The scan only guesses where a vendor
# keeps data (label_basis marks it "model_judgment"), so the founder's answer wins.
ANSWER_TOPICS: dict[str, dict[str, tuple[str, ...]]] = {
    "vendor_data_location": {
        "outside_saudi_arabia": (TOPIC_CROSS_BORDER,),
        "not_known": (TOPIC_CROSS_BORDER,),
        "in_saudi_arabia": (),          # stays in the Kingdom: not a transfer
        "no_personal_data": (),
    },
    "legal_basis": {
        "consent": (TOPIC_CONSENT,),
        "legitimate_interest": ("legitimate_interest",),
    },
    "endpoint_auth": {
        "open_by_design": (),           # meant to be open: nothing left to ask
        "checked_elsewhere": (),        # the check exists, the scan could not see it
        "not_checked_yet": ("security",),
    },
}
# Choices that answer a question by saying the thing is not settled: the topic still applies.
UNSETTLED = {"not_set", "not_sure", "none_apply", "not_known", "not_checked_yet"}

# The article behind each legal_basis the founder can choose, and the Regulation article that
# carries its controls. Hand-listed and read against data/chunks.jsonl, IR 14 and IR 16 included:
# both hold.
#
# Agent 3 attaches these without searching. On clean_shop the founder answered contract_or_law and
# LAW 6(2) appeared nowhere in the output, so Agent 4 could not check the ground they claimed
# against the ground itself. A search cannot be relied on to find it: the queries are written from
# the scan's evidence, not from the answer.
LEGAL_BASIS_ARTICLES: dict[str, tuple[tuple[str, int, int | None], ...]] = {
    # Art. 5(1): consent is the rule. IR 11(1) sets its conditions, including that it be
    # documented so it can be verified later -- what a founder with a checkbox cannot show.
    "consent": (("LAW", 5, 1), ("IR", 11, 1)),
    # Art. 6(2): "pursuant to another law or in implementation of a previous agreement to which
    # the Data Subject is a party". The Regulations add no controls for this ground.
    "contract_or_law": (("LAW", 6, 2),),
    # Art. 6(1): an actual interest of the Data Subject where contacting them is impossible or
    # difficult. IR 14 is the evidence duty, and it says exactly that.
    "users_interest": (("LAW", 6, 1), ("IR", 14, None)),
    # Art. 6(4), added by M/148. IR 16(1) adds four conditions, including no Sensitive Data, and
    # IR 16(3) requires a documented assessment before processing.
    "legitimate_interest": (("LAW", 6, 4), ("IR", 16, 1), ("IR", 16, 3)),
    # Art. 6(3): only a Public Entity, for security or judicial requirements. This is the one
    # answer that also keeps retrieve.PUBLIC_ENTITY_CHUNKS in scope.
    "public_entity": (("LAW", 6, 3),),
    # No ground applies, or the founder does not know: consent is the rule that then governs, so
    # both point at it. The point records which of the two was answered.
    "none_apply": (("LAW", 5, 1),),
    "not_sure": (("LAW", 5, 1),),
}
LEGAL_BASIS_PART = ("processing_basics", "legal_basis")     # where the answer lives in Agent 2's keys


@dataclass
class Finding:
    """One thing to check: evidence, what the founder said about it, and its topic."""

    finding_ref: str
    kind: str
    topic: str                                          # Agent 1's category, or the answer's topic
    code_evidence: list[dict] = field(default_factory=list)
    answers: list[dict] = field(default_factory=list)   # {"id", "question", "answer", "value", "topic"}
    settled: list[str] = field(default_factory=list)    # topics this finding's own evidence cannot raise
    evidence_pointers: list[dict] = field(default_factory=list)  # where code_evidence lives in the state

    def as_dict(self) -> dict:
        return {"finding_ref": self.finding_ref, "kind": self.kind, "topic": self.topic,
                "code_evidence": self.code_evidence, "answers": self.answers, "settled": self.settled,
                "evidence_pointers": self.evidence_pointers}

    @classmethod
    def from_dict(cls, data: dict) -> Finding:
        return cls(data["finding_ref"], data.get("kind", ""), data.get("topic", ""),
                   list(data.get("code_evidence", [])), list(data.get("answers", [])),
                   list(data.get("settled", [])), list(data.get("evidence_pointers", [])))

    @property
    def topics(self) -> list[str]:
        """Every topic this finding raises: its own, its evidence's and its answers', in order.

        A topic the scan guessed at is dropped when an answer has settled it: a vendor the
        founder says keeps data in the Kingdom raises no transfer question.

        ``settled`` drops a topic this finding's own evidence cannot raise, and only there: an
        answer still raises what it raises, because a storage hint outranks the model's guess about
        a vendor, never the people who run the system.
        """
        found = [self.topic]
        for evidence in self.code_evidence:
            found += [topic for topic in evidence_topics(evidence) if topic not in self.settled]
        for answer in self.answers:
            found += answer_topics(answer)
        settled = suppressed_topics(self.answers)
        return [t for i, t in enumerate(found) if t and t not in found[:i] and t not in settled]

    def canonical(self) -> str:
        """A stable text of the finding, for hashing and caching."""
        return json.dumps(self.as_dict(), ensure_ascii=False, sort_keys=True)


# --------------------------------------------------------------------------
# Reading the inputs
# --------------------------------------------------------------------------

def load_json(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def location_of(evidence: dict) -> str:
    """"models/user.py:14", or "" when the evidence names no place."""
    source, line = evidence.get("source"), evidence.get("line")
    return f"{source}:{line}" if source and line is not None else ""


def ref_of(evidence: dict, name_field: str) -> str:
    """The finding_ref for a piece of code evidence: what it is, and where it is."""
    name = str(evidence.get(name_field, "")).strip() or "unnamed"
    place = location_of(evidence)
    return f"{name} at {place}" if place else name


IN_KINGDOM = "in_kingdom"


def region_topics(evidence: dict) -> list[str]:
    """cross_border unless every region Agent 1 resolved for this line is in the Kingdom.

    ``storage_hints[].regions`` is Agent 1's own answer, resolved in Python from its region tables
    (its rule E6) and never written by a model. Each entry carries a status:

        in_kingdom          the data stays in the Kingdom, so there is no transfer to ask about
        not_in_kingdom      a transfer: the Transfer Regulation applies
        announced_not_live  an announced region is not an in-country region, so treat it as outside
        unknown             a region code nobody could place. Still ask: over-inclusion is Agent 4's
                            to filter, while an instrument nobody retrieves is nobody's to catch

    An empty list is Agent 1 saying the line names no region at all (``S3_BUCKET=broken-shop-signups``),
    which is not a claim about where the data lives, so it raises nothing here.

    What this deliberately does not read is ``implication``, the sentence the model writes about the
    line. Matching words against prose is what this replaced: it looked for "outside the Kingdom"
    while interpret.py's prompt tells the model to write "outside Saudi Arabia", so it never fired,
    and four of broken_shop's findings were treated as ordinary storage. Nor does it re-resolve the
    signal itself: read alone, a line loses the provider Agent 1 found in its Terraform block or
    elsewhere in the file, and an Alibaba Cloud region in Riyadh comes back unknown.
    """
    facts = evidence.get("regions")
    if not isinstance(facts, list) or not facts:
        return []
    statuses = {str(fact.get("status", "")) for fact in facts if isinstance(fact, dict)}
    return [] if statuses <= {IN_KINGDOM} else [TOPIC_CROSS_BORDER]


def stays_in_kingdom(finding) -> bool:
    """True when Agent 1 placed every region this finding names inside the Kingdom.

    It answers one narrow question: may this finding's search return the Transfer Regulation at
    all? Only Agent 1's own Python region facts can rule the instrument out, and only when they
    positively place the data in the Kingdom. A finding that names no region rules nothing out,
    nor does one whose regions nobody could place, nor one where anything else -- a founder's
    answer, a vendor guess -- raises a transfer the region facts know nothing about.

    A vendor carries no region of its own, so the hint that placed its provider speaks for it: that
    is what ``settled`` records. Without it the topic would be settled while the search was not, and
    a rewriter reading ``data_leaves_country`` would pull the instrument back in.
    """
    if TOPIC_CROSS_BORDER in finding.topics:
        return False
    if TOPIC_CROSS_BORDER in finding.settled:
        return True          # a storage hint placed this vendor's provider inside the Kingdom
    facts = [fact for evidence in finding.code_evidence
             for fact in (evidence.get("regions") or []) if isinstance(fact, dict)]
    return bool(facts) and all(str(fact.get("status", "")) == IN_KINGDOM for fact in facts)


def provider_placement(storage_hints: list[dict] | None) -> dict[str, bool]:
    """Each provider a hint names, and whether every region resolved for it is in the Kingdom.

    EXPECTED.md's hierarchy, which Agent 2 already applies in triggers._placed_providers: a storage
    hint's region was resolved in Python from a real line, while ``data_leaves_country`` is the
    model's knowledge of a vendor, marked as its judgment by ``label_basis``. When the two disagree
    the hint wins. One region for that provider outside the Kingdom, announced but not live, or
    unplaceable is enough to leave the question open.
    """
    placed: dict[str, bool] = {}
    for hint in storage_hints or []:
        for fact in (hint.get("regions") or []):
            provider = fact.get("provider") if isinstance(fact, dict) else None
            if not provider:
                continue
            placed[provider] = placed.get(provider, True) and str(fact.get("status", "")) == IN_KINGDOM
    return placed


def shown_evidence(finding: Finding, evidence: dict) -> dict:
    """The evidence a query writer may see: without a guess this finding's own facts have overruled.

    ``data_leaves_country`` is the model's knowledge of a vendor, and a storage hint that places the
    vendor's provider inside the Kingdom outranks it. Leaving the overruled value in the prompt is
    what produced "Cloud storage where data is likely transferred outside the Kingdom" for data in
    Dammam. Telling a model to ignore a value is the kind of instruction it does not reliably
    follow; not showing it the value is not an instruction at all.
    """
    if TOPIC_CROSS_BORDER in finding.settled:
        return {key: value for key, value in evidence.items() if key != "data_leaves_country"}
    return dict(evidence)


def evidence_topics(evidence: dict) -> list[str]:
    """The topics a piece of evidence raises on its own, before any answer is read."""
    topics = []
    if evidence.get("category"):
        topics.append(str(evidence["category"]))
    if evidence.get("purpose_guess"):
        topics.append(str(evidence["purpose_guess"]))
    if str(evidence.get("data_leaves_country", "")).lower() in ("likely", "yes", "true"):
        topics.append(TOPIC_CROSS_BORDER)
    topics += region_topics(evidence)
    return topics


def answer_topics(answer: dict) -> list[str]:
    """The topics an answer raises. A founder's answer overrides what the scan guessed."""
    topic, value = answer.get("topic", ""), answer.get("value", "")
    decided = ANSWER_TOPICS.get(topic)
    if decided is not None and value in decided:
        return [topic, *decided[value]] if value in UNSETTLED else list(decided[value])
    return [topic] if topic else []


def suppressed_topics(answers: Iterable[dict]) -> set[str]:
    """Topics the scan proposed that an answer has settled, e.g. a vendor that stays in the Kingdom."""
    gone: set[str] = set()
    for answer in answers:
        decided = ANSWER_TOPICS.get(answer.get("topic", ""))
        if decided is None or answer.get("value", "") not in decided:
            continue
        for other in decided.values():
            gone.update(other)
        gone.difference_update(decided[answer["value"]])
    return gone


# --------------------------------------------------------------------------
# Questions and answers, in either shape
# --------------------------------------------------------------------------

def _answer_text(part: dict, options: list[dict]) -> tuple[str, str]:
    """(what the founder said in words, the raw choice value) for one answered part."""
    value = str(part.get("choice") or "").strip()
    written = str(part.get("text") or "").strip()
    label = next((o.get("label", value) for o in options if o.get("value") == value), value)
    # A choice can carry a follow-up ("How soon after that is it deleted?" -> "immediately").
    said = f"{label} ({written})" if label and written else (label or written)
    return said, value


def _topic_of(question_id: str, part_id: str) -> str:
    """The topic of an answered part: its own id when it has one, else the question's."""
    return part_id if part_id and part_id != "item_1" else question_id


def read_answers(document: dict) -> list[dict]:
    """Every answered question as {"id", "question", "answer", "value", "topic", "points_at"}.

    points_at holds the evidence pointers the question or the part carries:
    [{"key", "index", "source", "line"}] in the approved output, or the source:line strings
    found in a why_asked sentence in the simpler shape.
    """
    questions = {q.get("id"): q for q in document.get("questions", []) if isinstance(q, dict)}
    given = document.get("answers", [])
    records: list[dict] = []

    if isinstance(given, dict):         # {question id: "the answer"}
        for question_id, answer in given.items():
            question = questions.get(question_id)
            if question is None:
                warnings.warn(f"answer {question_id!r} has no question; skipped", stacklevel=2)
                continue
            if not str(answer).strip():
                continue
            records.append({
                "id": question_id, "question": question.get("question") or question.get("text", ""),
                "answer": str(answer).strip(), "value": "",
                "topic": question.get("topic") or question_id,
                "points_at": pointers(question.get("why_asked"), question),
            })
        return records

    for index, entry in enumerate(given):                 # [{"question_id", "parts": [...]}]
        question = questions.get(entry.get("question_id"))
        if question is None:
            warnings.warn(f"answer {entry.get('question_id')!r} has no question; skipped", stacklevel=2)
            continue
        parts = {p.get("id"): p for p in question.get("parts", []) if isinstance(p, dict)}
        for answered in entry.get("parts", []):
            part = parts.get(answered.get("part_id"), {})
            if answered.get("status") != "answered":
                continue
            said, value = _answer_text(answered, part.get("options", []))
            if not said:
                continue
            part_id = answered.get("part_id", "")
            records.append({
                "id": f"{entry['question_id']}.{part_id}" if part_id else entry["question_id"],
                "question": part.get("prompt") or question.get("text") or question.get("question", ""),
                "answer": said, "value": value,
                "topic": _topic_of(entry["question_id"], part_id),
                "points_at": pointers(part.get("about"), question),
                "pointer": refs.to_answer(index, part_id),
            })
    return records


def legal_basis_of(state: dict) -> tuple[str, dict] | tuple[None, None]:
    """The founder's legal_basis choice and a pointer to it, or (None, None) if it was not answered.

    Unanswered is its own case everywhere it is read: it leaves the public-entity scope in place
    and writes no curated point, rather than guessing a ground nobody claimed.
    """
    question_id, part_id = LEGAL_BASIS_PART
    for index, entry in enumerate(state.get("answers") or []):
        if entry.get("question_id") != question_id:
            continue
        for part in entry.get("parts", []):
            if part.get("part_id") != part_id or part.get("status") != "answered":
                continue
            choice = (part.get("choice") or "").strip()
            if choice:
                return choice, refs.to_answer(index, part_id)
    return None, None


def pointers(about: Any, question: dict) -> list:
    """What a question or one of its parts points at: evidence pointers, or location strings."""
    if isinstance(about, dict):                     # a part's "about": one pointer
        return [about]
    why = question.get("why_asked")
    if isinstance(why, dict):                       # the approved shape: {"reason", "evidence": [...]}
        return [e for e in why.get("evidence", []) if isinstance(e, dict)]
    if isinstance(why, str):                        # a sentence: take the source:line it names
        return LOCATION.findall(why)
    return []


# --------------------------------------------------------------------------
# Building the findings
# --------------------------------------------------------------------------

def build_findings(agent1: dict, agent2: dict | None = None) -> list[Finding]:
    """The findings in agent 1's evidence, with agent 2's answers attached to what they are about.

    agent2 may be left out when the questions and answers are inside agent1, as they are in the
    approved agent output.
    """
    scan = dict(agent1 or {})
    questions_and_answers = dict(agent2) if agent2 else scan

    findings: dict[str, Finding] = {}
    at_key: dict[tuple[str, int], Finding] = {}      # ("personal_data_fields", 0) -> finding
    at_location: dict[str, Finding] = {}             # "models/user.py:14" -> finding

    def add(finding: Finding, key: str, position: int) -> None:
        existing = findings.get(finding.finding_ref)
        if existing is None:
            findings[finding.finding_ref] = existing = finding
        else:
            existing.code_evidence += finding.code_evidence
        # One pointer per piece of evidence, in the same order, so a point cites what it rests on
        # instead of carrying a copy of it (rag/pointers.py).
        existing.evidence_pointers.append(refs.to_item(key, position, finding.code_evidence[0]))
        at_key[(key, position)] = existing
        place = location_of(finding.code_evidence[0]) if finding.code_evidence else ""
        if place:
            at_location.setdefault(place, existing)

    for key, kind, name_field, topic_field in EVIDENCE_LISTS:
        for position, evidence in enumerate(scan.get(key) or []):
            if not isinstance(evidence, dict):
                continue
            topic = str(evidence.get(topic_field) or "") if topic_field else ""
            if not topic:
                topic = {"collection_endpoints": TOPIC_COLLECTION,
                         "storage_hints": TOPIC_CROSS_BORDER if TOPIC_CROSS_BORDER in
                         evidence_topics(evidence) else "storage",
                         "personal_data_fields": TOPIC_PERSONAL_DATA}.get(key, kind)
            add(Finding(ref_of(evidence, name_field), kind, topic, [dict(evidence)]), key, position)

    placed = provider_placement(scan.get("storage_hints"))
    for finding in findings.values():
        if finding.kind != "third_party_sdk":
            continue
        package = str(finding.code_evidence[0].get("package", "")).strip().lower()
        if placed.get(PACKAGE_PROVIDERS.get(package, "")):
            finding.settled.append(TOPIC_CROSS_BORDER)

    consent = scan.get("consent_signals") or {}
    if consent and consent.get("found") is False:
        # It rests on consent_signals saying found is false, not on any line inside it.
        findings[NO_CONSENT_REF] = Finding(NO_CONSENT_REF, "consent_signal", TOPIC_CONSENT,
                                           [{"searched_for": consent.get("searched_for", [])}],
                                           evidence_pointers=[refs.to_key("consent_signals")])

    # An endpoint is also evidence about the fields it accepts, so a query for it can use what
    # Agent 1 knows about them (a national_id accepted by a signup route is sensitive data).
    by_field = {e.get("field"): (position, e)
                for position, e in enumerate(scan.get("personal_data_fields") or [])
                if isinstance(e, dict)}
    for finding in findings.values():
        if finding.kind != "collection_endpoint":
            continue
        for name in finding.code_evidence[0].get("fields_accepted", []):
            if name in by_field:
                position, item = by_field[name]
                finding.code_evidence.append(dict(item))
                finding.evidence_pointers.append(
                    refs.to_item("personal_data_fields", position, item))

    for answer in read_answers(questions_and_answers):
        if agent2 is not None:
            # The answers are a document of their own, not part of the state being appended to,
            # so there is nothing in it for a pointer to land on.
            answer.pop("pointer", None)
        points_at = answer.pop("points_at")
        if answer["id"] in CONSENT_ANSWER_IDS and NO_CONSENT_REF in findings:
            # The consent question's parts carry no "about", so their answers point at the data
            # anchor -- the fields -- and landed only there. The point that exists because consent
            # was not found is the one that most needs "not asked, not checked, not stored" beside
            # it; without this a reader of that point alone saw an absence with nothing to weigh it
            # against. The field points keep the answers too.
            findings[NO_CONSENT_REF].answers.append(dict(answer))
        targets = _targets(points_at, at_key, at_location)
        if targets:
            for target in targets:
                target.answers.append(dict(answer))
            continue
        ref = f"founder answer {answer['id']} ({answer['topic']})"
        own = findings.setdefault(ref, Finding(ref, "founder_answer", answer["topic"]))
        own.answers.append(dict(answer))

    return list(findings.values())


def _targets(points_at: list, at_key: dict, at_location: dict) -> list[Finding]:
    """The findings a question points at, by evidence pointer first, then by source:line."""
    targets: list[Finding] = []
    for pointer in points_at:
        found = None
        if isinstance(pointer, dict):
            found = at_key.get((pointer.get("key"), pointer.get("index")))
            if found is None:
                found = at_location.get(location_of(pointer))
        elif isinstance(pointer, str):
            found = at_location.get(pointer)
        if found is not None and found not in targets:
            targets.append(found)
    return targets


def findings_from_files(agent1_path: str | Path, agent2_path: str | Path | None = None) -> list[Finding]:
    """build_findings() straight from the JSON files the agents wrote."""
    return build_findings(load_json(agent1_path), load_json(agent2_path) if agent2_path else None)
