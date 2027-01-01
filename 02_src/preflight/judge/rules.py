"""What Agent 4 decides in Python: severity, the deterministic rules, and the fact that would settle an unclear.

None of this is the model's. The model judges whether an article applies to a point and writes the sentences a founder
reads; every decision here is made from the state alone and, where the two disagree, this wins (C8).

    severity(point, state, verdict)         high | medium | none, from the point's own facts alone
    resolve_by(point, state, kept)          the one fact that would settle an unclear finding
    deterministic(state)                    the two rules that decide the legal-basis point, and what they cite
    point_rule(point, state)                the four rules that decide one point from the founder's own answers
    cross_border_finding(state)             the finding Agent 3 can never deliver, when the region facts earn it

Evidence is resolved with ``rag.pointers``, the one resolver, rather than by reading the state a second way.
"""

import logging

from rag.corpus import display_name, get_article
from rag.pointers import DanglingPointer, resolve, to_item

from clarify.wording import PACKAGE_PROVIDERS
from judge import wording as w
from scanner import keywords, redact, storage

logger = logging.getLogger(__name__)

IN_KINGDOM = "in_kingdom"
OK = "ok"

# The founder's answers Agent 4 reads, by question and part.
BASIS_QUESTION, BASIS_PART = "processing_basics", "legal_basis"
VENDOR_QUESTION = "vendor_data_location"
ENDPOINT_QUESTION, CONSENT_QUESTION = "endpoint_auth", "consent_mechanism"
OUTSIDE, NOT_KNOWN, NO_PERSONAL_DATA = "outside_saudi_arabia", "not_known", "no_personal_data"
NOT_CHECKED_YET = "not_checked_yet"
CONSENT, LEGITIMATE_INTEREST, CONTRACT_OR_LAW = "consent", "legitimate_interest", "contract_or_law"
NO_BASIS_CHOICES = ("none_apply", "not_sure")

ANALYTICS = "analytics"

# The articles the two overriding rules cite, from Agent 3's hand-verified curated mapping for that same answer
# (rag/findings.LEGAL_BASIS_ARTICLES). Both are looked up rather than searched, so both carry no relevance score.
RULE_ARTICLES = {
    w.RULE_LEGITIMATE_INTEREST: (("LAW", 6, 4), ("IR", 16, 1)),
    w.RULE_PURPOSE_BEYOND_BASIS: (("LAW", 6, 2),),
}


# ---------------------------------------------------------------------------
# Reading the state
# ---------------------------------------------------------------------------

def evidence_items(point: dict, state: dict) -> list[tuple[dict, object]]:
    """Every pointer of a point with what it resolves to, skipping any that no longer lands.

    A dangling pointer means an earlier key was edited, which the pipeline forbids; it is logged and left out rather
    than raised, so one broken pointer costs its own line and not the whole judgment.
    """
    found = []
    for pointer in point.get("evidence", []):
        try:
            found.append((pointer, resolve(state, pointer)))
        except DanglingPointer as error:
            logger.error("a pointer on %r no longer resolves (%s), so it was left out of the judgment",
                         point.get("finding_ref"), error)
    return found


def answered(state: dict, question_id: str, part_id: str) -> dict | None:
    """One answered part, or None when it was not asked, was skipped, or the question was never reached."""
    for answer in state.get("answers", []):
        if answer.get("question_id") != question_id:
            continue
        for part in answer.get("parts", []):
            if part.get("part_id") == part_id and part.get("status") == "answered":
                return part
    return None


def legal_basis(state: dict) -> str:
    """The founder's legal_basis choice, or "" when they were not asked or skipped it."""
    part = answered(state, BASIS_QUESTION, BASIS_PART)
    return part["choice"] if part else ""


def vendor_answers(state: dict) -> dict[int, dict]:
    """{third_party_sdks index: the answered part about it}, from the vendor question's own pointers."""
    found = {}
    for question in state.get("questions", []):
        if question.get("id") != VENDOR_QUESTION:
            continue
        for part in question.get("parts", []):
            about = part.get("about") or {}
            if about.get("key") != "third_party_sdks":
                continue
            given = answered(state, VENDOR_QUESTION, part["id"])
            if given:
                found[about["index"]] = given
    return found


def is_sensitive_data(field: dict) -> bool:
    """The Law's Article 1 Sensitive Data, which a national ID is not (wording.py).

    The category alone is not enough while step 2's ethnic_origin, belief and criminal_record values do not exist: a
    religion or criminal_record column can only come back ``other``, so the field's name is read too, against
    keywords.SENSITIVE_TERMS. EXPECTED.md, Known limits, marks that INTERIM and says to revisit it with step 2.

    The name is also read against keywords.HEALTH_TERMS, the Law's Health Data: the
    rules that turn on Sensitive Data must not depend on the model labelling the field. Agent 1 reports a health word
    only on a person's record, so a reported field that carries one is Health Data whatever its label says.
    """
    if field.get("category") in w.SENSITIVE_CATEGORIES:
        return True
    name = str(field.get("field", "")).lower()
    return any(term.lower() in name for term in keywords.SENSITIVE_TERMS + keywords.HEALTH_TERMS)


def sensitive_fields(state: dict) -> list[dict]:
    return [field for field in state.get("personal_data_fields", []) if is_sensitive_data(field)]


# ---------------------------------------------------------------------------
# Does this point's data leave the Kingdom?
# ---------------------------------------------------------------------------

def region_statuses(hint: dict) -> set[str]:
    return {str(fact.get("status", "")) for fact in hint.get("regions") or []}


def in_kingdom_city(point: dict, state: dict) -> str:
    """The city a point's storage evidence resolves to when every region it names is inside the Kingdom, else "".

    It reads ``evidence`` alone, so it answers the same question for a legal point and for the finding made from it.
    That is what lets the gate open such a summary with the city and Agent 5 open such an action with it, from one
    implementation rather than two that could disagree.
    """
    cities, statuses = [], set()
    for pointer, item in evidence_items(point, state):
        if pointer.get("key") != "storage_hints" or not isinstance(item, dict):
            continue
        for fact in item.get("regions") or []:
            statuses.add(fact.get("status"))
            if fact.get("status") == IN_KINGDOM and fact.get("detail"):
                cities.append(fact["detail"])
    return cities[0] if cities and statuses == {IN_KINGDOM} else ""


def placed_outside(state: dict, provider: str) -> bool | None:
    """True when a storage hint places this provider outside the Kingdom, False inside, None when none places it.

    Only a region Agent 1 resolved in Python counts, never ``data_leaves_country``, which is the model's judgment of a
    vendor and settles nothing either way (EXPECTED.md, Known limits). Where the two disagree the hint wins, which is
    what this returning False for clean_shop's google-cloud-storage means.
    """
    statuses = set()
    for hint in state.get("storage_hints", []):
        for fact in hint.get("regions") or []:
            if fact.get("provider") == provider and fact.get("status"):
                statuses.add(fact["status"])
    if not statuses:
        return None
    return statuses != {IN_KINGDOM}


def leaves_kingdom(point: dict, state: dict) -> bool:
    """True when this point's own facts, or the founder's own answer, put its data outside the Kingdom.

    Three ways, in the order they are trusted: a region Agent 1 resolved from a line of the point's own evidence; the
    founder's answer about the vendor; and a storage hint that places the vendor's provider. A point that names no
    region and has no answer is not this: it is unknown, which is medium and a fact to confirm, not high.
    """
    for pointer, item in evidence_items(point, state):
        if pointer.get("key") == "storage_hints" and isinstance(item, dict):
            statuses = region_statuses(item)
            if statuses and statuses != {IN_KINGDOM}:
                return True
        if pointer.get("key") == "answers" and isinstance(item, dict):
            if pointer.get("index") is not None and item.get("choice") in (OUTSIDE, NOT_KNOWN):
                if _is_vendor_part(state, pointer):
                    return True
    for index, given in vendor_answers(state).items():
        if given.get("choice") in (OUTSIDE, NOT_KNOWN) and _points_at_sdk(point, index):
            return True
    for pointer, item in evidence_items(point, state):
        if pointer.get("key") != "third_party_sdks" or not isinstance(item, dict):
            continue
        provider = PACKAGE_PROVIDERS.get(item.get("package", ""))
        if provider and placed_outside(state, provider):
            return True
    return False


def _is_vendor_part(state: dict, pointer: dict) -> bool:
    answers = state.get("answers", [])
    index = pointer.get("index")
    return isinstance(index, int) and 0 <= index < len(answers) and \
        answers[index].get("question_id") == VENDOR_QUESTION


def _points_at_sdk(point: dict, index: int) -> bool:
    return any(pointer.get("key") == "third_party_sdks" and pointer.get("index") == index
               for pointer in point.get("evidence", []))


# ---------------------------------------------------------------------------
# Severity
# ---------------------------------------------------------------------------

def severity(point: dict, state: dict, verdict: str) -> str:
    """How much this point matters, from its own facts alone. Never the model's, and never from which article survived.

    A high-severity unclear keeps its high: retrieval failing a point must not sink it down Agent 5's list. Every other
    point that is not satisfied is medium.

    Nothing here reads the resolve_by kind: that kind is chosen from the articles that survived the gate, so a severity
    read from it would change from run to run. ``low`` stays a valid value, and nothing produces it until a documentation gap can be read from a point's
    own facts.
    """
    if verdict == w.SATISFIED:
        return w.NONE
    if _touches(point, state, is_sensitive_data):
        return w.HIGH
    if _touches(point, state, lambda field: field.get("category") in w.IDENTIFIER_CATEGORIES):
        return w.HIGH
    if leaves_kingdom(point, state):
        return w.HIGH
    if _no_legal_basis(point, state):
        return w.HIGH
    return w.MEDIUM


def _touches(point: dict, state: dict, matches) -> bool:
    return any(pointer.get("key") == "personal_data_fields" and isinstance(item, dict) and matches(item)
               for pointer, item in evidence_items(point, state))


def _no_legal_basis(point: dict, state: dict) -> bool:
    """No ground covers this point: the founder named none, or a rule found a use the named ground does not cover."""
    if point.get("kind") != "legal_basis":
        return False
    if legal_basis(state) in NO_BASIS_CHOICES:
        return True
    return bool(deterministic(state))


# ---------------------------------------------------------------------------
# resolve_by: the fact that would settle an unclear finding
# ---------------------------------------------------------------------------

def resolve_by(point: dict, state: dict, kept: list[dict]) -> dict:
    """The one fact that would settle this point, as a statement Agent 5 prints after "Confirm ".

    Two rows about what the point is read first, because they beat what its articles happen to say: an admin route
    whose surviving article is IR 23 needs an access-control answer, not a security-controls one. Then the kinds the
    surviving articles point to, taken in KIND_PRIORITY order rather than in the order the articles ranked. A point
    whose gate came back empty still reaches the two rows and the kind default, so it is never left with nothing to
    confirm for want of an article.
    """
    kind = _resolve_kind(point, state, kept)
    fact = _fact(kind, point, state)
    pointers = point.get("evidence") or []
    return {"kind": kind, "fact": redact.redact(fact), "about": pointers[0] if pointers else None}


def _fact(kind: str, point: dict, state: dict) -> str:
    """The sentence for this kind, in the form that fits what the point is about, with the point's own name in it.

    Three forms are chosen by what the state says rather than by the point's kind:
    after "none of these apply" or "we're not sure" the legal-basis fact never speaks of "the legal basis you gave"; a
    storage line that sets an API's region says the data is sent there, never kept there; and a field's sentence
    agrees in number with the field's name.
    """
    if not kind:
        return w.NO_FACT
    if kind == w.LEGAL_BASIS_EVIDENCE and legal_basis(state) in NO_BASIS_CHOICES:
        return w.NO_BASIS_FACT
    unnamed = w.UNNAMED_FACTS.get(kind, w.NO_FACT)
    key = (kind, point.get("kind", ""))
    if kind in w.API_REGION_FACTS and _sets_api_region(point, state):
        template = w.API_REGION_FACTS[kind]
    else:
        template = w.FACTS_BY_POINT_KIND[key] if key in w.FACTS_BY_POINT_KIND else w.RESOLVE_FACTS.get(kind)
    if not template:
        return unnamed
    if "{name}" not in template:
        return template
    name = point_name(point, state)
    if not name:
        return unnamed
    plural = _name_is_plural(point, state)
    return template.format(name=name, where=_where(point, state), are="are" if plural else "is",
                           them="them" if plural else "it")


def _sets_api_region(point: dict, state: dict) -> bool:
    """A storage line of this point sets the region an API call is processed in (storage.is_api_region_header)."""
    return any(pointer.get("key") == "storage_hints" and isinstance(item, dict)
               and storage.is_api_region_header(str(item.get("signal", "")))
               for pointer, item in evidence_items(point, state))


def _name_is_plural(point: dict, state: dict) -> bool:
    """Whether the name point_name gives this point is plural. Only a field's can be singular."""
    for pointer, item in evidence_items(point, state):
        if not isinstance(item, dict):
            continue
        if item.get("route") or item.get("package"):
            return True
        if item.get("field"):
            return field_is_plural(str(item["field"]))
        if pointer.get("key") == "storage_hints":
            return True
    return True


def _resolve_kind(point: dict, state: dict, kept: list[dict]) -> str:
    if _unanswered_open_route(point, state):
        return w.ROUTE_ACCESS
    if _unplaced_storage_hint(point, state) and not stays_in_kingdom(state):
        return w.STORAGE_LOCATION
    offered = set()
    for article in kept:
        citation = article.get("citation") or {}
        if citation.get("doc") == w.TRANSFER_DOC:
            offered.add(w.TRANSFER_SAFEGUARDS)
            continue
        kind = w.ARTICLE_KINDS.get((citation.get("doc"), citation.get("article")))
        if kind == w.CONSENT_EVIDENCE and not _consent_partly_found(state):
            continue
        if kind:
            offered.add(kind)
    for kind in w.KIND_PRIORITY:
        if kind in offered:
            return kind
    return w.KIND_DEFAULTS.get(point.get("kind", ""), "")


def _unanswered_open_route(point: dict, state: dict) -> bool:
    """A route with no auth check Agent 1 recognised and no founder answer about it.

    Agent 2's endpoint_auth covers at most five routes, so a repo with more leaves some never asked about; on
    Flask-O-shop those were the webhook and both admin routes. auth_required false means no decorator the scanner
    recognised, never that the route is open (EXPECTED.md), which is exactly why this is a fact to confirm.
    """
    asked = {part["about"]["index"] for question in state.get("questions", []) if question.get("id") == "endpoint_auth"
             for part in question.get("parts", []) if (part.get("about") or {}).get("key") == "collection_endpoints"}
    for pointer, item in evidence_items(point, state):
        if pointer.get("key") != "collection_endpoints" or not isinstance(item, dict):
            continue
        if item.get("auth_required") is False and pointer.get("index") not in asked:
            return True
    return False


def _unplaced_storage_hint(point: dict, state: dict) -> bool:
    """A storage hint whose line names no region at all, so where its data sits is simply not known."""
    return any(pointer.get("key") == "storage_hints" and isinstance(item, dict) and not (item.get("regions") or [])
               for pointer, item in evidence_items(point, state))


def _consent_partly_found(state: dict) -> bool:
    """Consent evidence exists but a kind is missing, which can be Agent 1's blind spot rather than the founder's gap.

    When nothing was found at all the founder was asked instead, so there is nothing left to confirm about the
    mechanism and the consent articles point at the notice duty rather than at this.
    """
    signals = state.get("consent_signals") or {}
    if not signals.get("found"):
        return False
    kinds = {item.get("kind") for item in signals.get("evidence", [])}
    return not {"ui_prompt", "server_check", "storage"} <= kinds


def point_name(point: dict, state: dict) -> str:
    """What to call this point in a sentence a founder reads, or "" when nothing in it names a thing.

    Nothing here is our word for a thing. A route names itself. A package does not: ``boto3`` is a library, and the
    agreement is with Amazon Web Services, so the company behind it is named instead -- and where no company is
    confirmed, the package is named *as a package* rather than guessed at. A column does not either: ``national_id``
    is a code name, so it reads as the data it holds with the code name in brackets. And a storage hint least of
    all: its signal is a whole line of configuration, and dropping that in gives "an agreement with
    DATABASE_URL=postgresql://[REDACTED]@...", so it is named by the place it resolves to.
    """
    for pointer, item in evidence_items(point, state):
        if not isinstance(item, dict):
            continue
        if item.get("route"):
            return str(item["route"])
        if item.get("package"):
            return company_of(str(item["package"]))
        if item.get("field"):
            return field_words(str(item["field"]))
        if pointer.get("key") == "storage_hints":
            return _hint_name(item)
    return ""


def company_of(package: str) -> str:
    """The company behind a package, which is who a data processing agreement is with.

    A package with no confirmed company is named as a package. Guessing one from the name is how a founder ends up
    signing, or being told to sign, with the wrong party.
    """
    return w.PACKAGE_COMPANIES.get(package) or w.UNKNOWN_COMPANY.format(package=package)


def field_words(field: str) -> str:
    """"the national ID numbers you store (national_id)": what the data is, with the code name to find it by."""
    words = w.FIELD_WORDS.get(field.lower())
    if not words:
        words = _generated_words(field)
    return w.FIELD_NAMED.format(words=words, field=field)


def field_is_plural(field: str) -> bool:
    """Whether field_words names a field in the plural, so its sentence says "are" and "them" rather than "is" and "it".

    FIELD_WORDS is plural throughout ("the email addresses"). A name made from the column is singular ("the first
    name") unless its last word already ends in a plural s: "the comments" is plural, "the status" and "the address"
    are not.
    """
    if field.lower() in w.FIELD_WORDS:
        return True
    last = _generated_words(field).split()[-1]
    return last.endswith("s") and not last.endswith(("ss", "us", "is"))


def _generated_words(field: str) -> str:
    return "the " + field.replace("_", " ").replace("-", " ").strip().lower()


def _hint_name(hint: dict) -> str:
    """"AWS eu-west-1", or the setting's own name, or where the line is. Never the whole line."""
    for fact in hint.get("regions") or []:
        if fact.get("region"):
            provider = w.PROVIDER_COMPANIES.get(str(fact.get("provider") or ""), "")
            return f"{provider} {fact['region']}".strip()
    signal = str(hint.get("signal", ""))
    name = signal.split("=")[0].strip()
    if name and " " not in name and name != signal:
        return name
    return f"the line at {hint.get('source')}:{hint.get('line')}"


def _where(point: dict, state: dict) -> str:
    """Where this point's data goes: the founder's own answer first, then a region Agent 1 resolved, then a phrase.

    Their answer wins because it is the only evidence there is for a vendor like Mixpanel, which leaves no storage
    hint to place it. **Their free text is quoted, never spliced**: the sentence is built from the option they chose,
    and their own words follow it in quotes, attributed. Founders type anything, and a sentence that reads as ours
    while carrying their words is one neither of us wrote.

    A vendor the code does anchor -- boto3 against an eu-west-1 hint -- is named by that region, because the region
    is a fact Python resolved and a phrase is a shrug.
    """
    for index, given in vendor_answers(state).items():
        if not _points_at_sdk(point, index):
            continue
        where = w.WHERE_BY_CHOICE.get(given.get("choice", ""))
        if not where:
            continue
        said = _quotable(given.get("text", ""))
        return w.QUOTED.format(where=where, said=said) if said else where
    for pointer, item in evidence_items(point, state):
        if pointer.get("key") == "third_party_sdks" and isinstance(item, dict):
            provider = PACKAGE_PROVIDERS.get(item.get("package", ""))
            region = _region_of(state, provider) if provider else ""
            if region:
                return f"to {region}"
    return w.DEFAULT_ELSEWHERE


def _quotable(said: str) -> str:
    """The founder's words, fit to sit inside quotation marks: theirs, with any quote of their own turned single."""
    return redact.redact(str(said).strip()).replace('"', "'")


def _region_of(state: dict, provider: str) -> str:
    """The first region a storage hint resolves for this provider outside the Kingdom, as written."""
    for hint in state.get("storage_hints", []):
        for fact in hint.get("regions") or []:
            if fact.get("provider") == provider and fact.get("status") not in (IN_KINGDOM, None) and fact.get("region"):
                return f"{w.PROVIDER_COMPANIES.get(provider, provider)} {fact['region']}"
    return ""


# ---------------------------------------------------------------------------
# The rules that override a verdict
# ---------------------------------------------------------------------------

def deterministic(state: dict) -> dict | None:
    """The rule that decides the legal-basis point, or None. At most one fires, and it beats whatever the model said.

    One breach is one violation: both rules land on the legal-basis point, which is
    the point about the basis, and never also on the consent point that is the same breach seen from the other side.
    """
    basis = legal_basis(state)
    if basis == LEGITIMATE_INTEREST and sensitive_fields(state):
        found = sensitive_fields(state)
        return _rule(w.RULE_LEGITIMATE_INTEREST, _pointers(state, "personal_data_fields", found),
                     fields=_listed(field["field"] for field in found))
    if basis == CONTRACT_OR_LAW:
        analytics = [sdk for sdk in state.get("third_party_sdks", []) if sdk.get("purpose_guess") == ANALYTICS]
        if analytics:
            return _rule(w.RULE_PURPOSE_BEYOND_BASIS, _pointers(state, "third_party_sdks", analytics),
                         packages=_listed(f"{sdk['package']} at {sdk['source']}:{sdk['line']}" for sdk in analytics))
    return None


def _rule(name: str, evidence: list[dict], **values) -> dict:
    """What a rule decided, and the lines it read to decide it.

    The evidence matters as much as the verdict: the legal-basis point's own pointer is the founder's answer, and a
    rule that fired because of a line in the code has to cite that line too, or Agent 5 has a fix it cannot tell the
    founder where to make.
    """
    return {"rule": name, "verdict": w.VIOLATED, "evidence": evidence,
            "summary": redact.redact(w.RULE_SUMMARIES[name].format(**values)),
            "articles": [_looked_up(doc, article, paragraph, w.RULE_WHYS[name])
                         for doc, article, paragraph in RULE_ARTICLES[name]]}


def _pointers(state: dict, key: str, items: list[dict]) -> list[dict]:
    """A pointer to each of these items of a key Agent 1 wrote, in the shape rag.pointers resolves."""
    return [to_item(key, state[key].index(item), item) for item in items]


def _listed(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


# ---------------------------------------------------------------------------
# The rules that decide one point from the founder's own answers
# ---------------------------------------------------------------------------

def point_rule(point: dict, state: dict) -> dict | None:
    """The rule that decides this one point from the founder's own answers, or None. It beats the model (C8).

    Two decide the point whatever the model said, and cite
    by direct lookup the articles the answer settles, as the basis rules do:
    - route_not_protected: the founder said a route should take only signed-in users and doesn't check yet. Their own
      answer establishes a missing security measure, under LAW 19 and IR 23. Agent 3's search never delivered either
      for such a route, so without this the Judge could only call it unclear: NauticalTours' /logout and /bookTrip, and
      the hospital-management key's point 12 in all five runs.
    - vendor_no_personal_data: the founder said a vendor gets no personal data, which settles the vendor point: no
      processing agreement and no transfer arises for it.
    Two only ever take a violation back to unclear (``only_when``), because the breach they would count is carried
    elsewhere:
    - consent_not_the_basis: consent is not the ground the founder gave, so a missing consent step is no breach. The
      signed keys go further, to satisfied (Flask-O-shop's point 14, realworld's 11, the hospital system's 19). The
      point stays unclear on purpose: nothing here can verify that the basis covers
      every stated use -- purpose_beyond_basis checks only for an analytics package -- and a use like promotional
      email, which LAW 25 allows only with prior consent, would go unnoticed. The keys record it as a known
      disagreement in the cautious direction; unclear at medium changes no launch verdict.
    - one_basis_breach: the founder named no ground (none_apply or not_sure). The legal-basis point carries that
      breach, and neither a consent point nor a point whose own evidence holds that answer is violated for it again
      (NauticalTours' email).
    """
    kind = point.get("kind", "")
    given = _answers_in(point, state)
    if kind == "collection_endpoint" and any(question == ENDPOINT_QUESTION and part.get("choice") == NOT_CHECKED_YET
                                             for question, part in given):
        route = next((item for pointer, item in evidence_items(point, state)
                      if pointer.get("key") == "collection_endpoints" and isinstance(item, dict)), {})
        return _decided(w.RULE_ROUTE_NOT_PROTECTED, w.VIOLATED, route=route.get("route", "this route"),
                        where=f"{route.get('source')}:{route.get('line')}")
    if kind == "third_party_sdk" and _gets_no_personal_data(point, state, given):
        return _decided(w.RULE_VENDOR_NO_PERSONAL_DATA, w.SATISFIED, company=point_name(point, state))
    basis = legal_basis(state)
    consent_point = kind == "consent_signal" or (kind == "founder_answer" and any(
        question == CONSENT_QUESTION for question, _ in given))
    if basis in NO_BASIS_CHOICES and kind != "legal_basis" and (consent_point or any(
            question == BASIS_QUESTION and part.get("part_id") == BASIS_PART for question, part in given)):
        return _capped(w.RULE_ONE_BASIS_BREACH)
    if basis and basis != CONSENT and consent_point:
        return _capped(w.RULE_CONSENT_NOT_THE_BASIS, basis=w.BASIS_WORDS.get(basis, basis))
    return None


def _answers_in(point: dict, state: dict) -> list[tuple[str, dict]]:
    """(question_id, answered part) for each answer this point's own evidence points at."""
    answers = state.get("answers") or []
    found = []
    for pointer in point.get("evidence") or []:
        index = pointer.get("index")
        if pointer.get("key") != "answers" or not isinstance(index, int) or not 0 <= index < len(answers):
            continue
        part = next((part for part in answers[index].get("parts", [])
                     if part.get("part_id") == pointer.get("part_id") and part.get("status") == "answered"), None)
        if part:
            found.append((answers[index].get("question_id", ""), part))
    return found


def _gets_no_personal_data(point: dict, state: dict, given: list[tuple[str, dict]]) -> bool:
    """The founder said this vendor gets no personal data, in the point's own evidence or the vendor question's."""
    if any(question == VENDOR_QUESTION and part.get("choice") == NO_PERSONAL_DATA for question, part in given):
        return True
    return any(answer.get("choice") == NO_PERSONAL_DATA and _points_at_sdk(point, index)
               for index, answer in vendor_answers(state).items())


def _decided(name: str, verdict: str, **values) -> dict:
    """A rule that decides the point, citing by direct lookup the articles its answer settles."""
    return {"rule": name, "verdict": verdict, "only_when": None, "because": [], "evidence": [],
            "summary": redact.redact(w.POINT_RULE_SUMMARIES[name].format(**values)),
            "articles": [_looked_up(doc, article, paragraph, why.format(**values))
                         for doc, article, paragraph, why in w.POINT_RULE_ARTICLES[name]]}


def _capped(name: str, **values) -> dict:
    """A rule that only ever takes a violation back to unclear, and says why; it cites nothing of its own."""
    return {"rule": name, "verdict": w.UNCLEAR, "only_when": w.VIOLATED, "evidence": [], "articles": [],
            "summary": redact.redact(w.POINT_RULE_SUMMARIES[name].format(**values)),
            "because": [redact.redact(w.POINT_RULE_BECAUSE[name].format(**values))]}


# ---------------------------------------------------------------------------
# The finding Agent 3 can never deliver
# ---------------------------------------------------------------------------

def stays_in_kingdom(state: dict) -> bool:
    """True when every region this repo names is inside the Kingdom, and nothing else raises a transfer.

    Three conditions, all required. storage_hints must have read ok, because a partial read could have missed the line
    that names a region abroad. At least one region must have been resolved, since a repo that names none has not
    shown anything. And no vendor answer may say the data goes outside or that the founder does not know, because a
    vendor like Mixpanel leaves no storage hint to place it and the founder's word is the only evidence there is.
    """
    if state.get("scan_status", {}).get("tools", {}).get("storage_hints") != OK:
        return False
    statuses = {status for hint in state.get("storage_hints", []) for status in region_statuses(hint)}
    if not statuses or statuses != {IN_KINGDOM}:
        return False
    return all(given.get("choice") not in (OUTSIDE, NOT_KNOWN) for given in vendor_answers(state).values())


def cross_border_finding(state: dict) -> dict | None:
    """The satisfied cross-border finding, or None when the region facts do not earn it.

    Agent 3's cross-border scope excludes LAW 29 and the whole Transfer Regulation when the region facts place
    everything inside the Kingdom, so such a repo arrives with no transfer article at all and silence in place of an
    answer reads as an unchecked gap. The facts are already decided in Python; the article is looked up directly
    (EXPECTED.md, For Agent 4's author). This is the only finding whose ref is not in legal_points.
    """
    if not stays_in_kingdom(state):
        return None
    cities = sorted({fact["detail"] for hint in state.get("storage_hints", [])
                     for fact in hint.get("regions") or []
                     if fact.get("status") == IN_KINGDOM and fact.get("detail")})
    doc, article = w.CROSS_BORDER_ARTICLE
    return {
        "finding_ref": w.CROSS_BORDER_REF, "verdict": w.SATISFIED, "severity": w.NONE,
        "status": "judged", "searched_again": 0, "basis": "rule", "rule": w.RULE_REGIONS_IN_KINGDOM,
        "summary": redact.redact(w.CROSS_BORDER_SUMMARY.format(cities=_listed(cities) if cities else "the Kingdom")),
        "articles": [_looked_up(doc, article, None, w.CROSS_BORDER_WHY)],
        "articles_dropped": [],
        "evidence": [{"key": "storage_hints", "index": index, "source": hint["source"], "line": hint["line"]}
                     for index, hint in enumerate(state.get("storage_hints", []))
                     if region_statuses(hint) == {IN_KINGDOM}],
        "unclear_because": [], "resolve_by": None,
    }


def _looked_up(doc: str, article: int, paragraph: int | None, why: str) -> dict:
    """An article cited by direct lookup rather than by retrieval: no match_id, because nothing ranked it."""
    return {"match_id": None,
            "citation": {"doc": doc, "article": article, "paragraph": paragraph},
            "display": display_name(doc, article) + (f", Paragraph {paragraph}" if paragraph else ""),
            "why": why,
            "text": get_article(doc, article) or ""}
