"""What the page shows: the questions, the founder's answers and the report, read from the state. Presentation only.

Like clarify/display.py and run_report.report, nothing here decides anything. Every question, verdict, severity, order,
title and sentence is an agent's, read from the state, and the state is never changed. What this adds is the shape the
page reads: the fixes first and then the things to confirm, numbered in the order a founder reads them, as run_report.py
numbers them (the state keeps Agent 5's own rank); each item's "Confirm ..." lines apart from the sentence above them;
and the law text of the articles the Judge kept for each item, in Agent 5's order, so the page can show the first and
fold the rest.

The duties Agent 4 found evidence for are listed too, as met. Agent 5 leaves them out of the plan, because there is
nothing to do about them, and the verdict line only counts them; the design lists them so a founder can see what each
rests on.

The two things to confirm that Agent 5 makes by rule from what the scan skipped, the binary files and the bundled
libraries, never carry an article: they are about what the scan could read, not a duty under the Law. Their law box
says so in one plain line.
"""

import posixpath
import re

import run_report  # imports run_scan first, so LangSmith tracing is off before LangChain loads (C3)
from advise import wording as advice
from advise.agent import UNJUDGED, _fix_name, binary_files, bundled_libraries
from clarify import display
from judge import rules
from judge import wording as judged
from scanner.redact import redact

from web import wording as w

# How a "Confirm ..." line of an action is told from the sentence above it: Agent 5's own template, not a copy of it.
CONFIRM_OPENS = advice.CONFIRM_LINE.split("{fact}")[0]

FIX, CONFIRM, MET = advice.FIX, advice.CONFIRM, "met"

# The two things to confirm no finding is behind, by the titles Agent 5 gives them.
FROM_THE_SCAN = (advice.TITLES[advice.UNREAD_FILES], advice.TITLES[advice.BUNDLED_LIBRARIES])


# ---------------------------------------------------------------------------
# The questions
# ---------------------------------------------------------------------------

def questions(state: dict) -> list[dict]:
    """Each asked question as the founder should see it, in asking order, through clarify/display.py as the terminal
    shows it: a question resting on exactly the places an earlier one showed points back to them."""
    return [_question(number, item) for number, item in enumerate(display.shown(state), start=1)]


def _question(number: int, item: dict) -> dict:
    question = item["question"]
    return {
        "number": number,
        "id": question["id"],
        "title": w.QUESTION_TITLES.get(question["id"], ""),
        "text": item["text"],
        "why": question["why_asked"]["reason"],
        "places": item["places"],
        "same_places_as": item["places_shown_in"],
        "places_line": display.places_line(item),
        "parts": [{"id": part["id"], "prompt": part["prompt"], "type": part["type"],
                   "options": [{"value": option["value"], "label": option["label"], "detail": option["detail"]}
                               for option in part["options"]]}
                  for part in question["parts"]],
    }


def answers(state: dict) -> list[dict]:
    """Every part the founder was asked, and what they said, in asking order. A skipped part says so."""
    given = {answer["question_id"]: {part["part_id"]: part for part in answer["parts"]}
             for answer in state.get("answers", [])}
    rows = []
    for number, question in enumerate(state.get("questions", []), start=1):
        for part in question["parts"]:
            rows.append({"question": number, "title": w.QUESTION_TITLES.get(question["id"], ""),
                         "prompt": part["prompt"], "answer": _said(part, given.get(question["id"], {}).get(part["id"]))})
    return rows


def _said(part: dict, said: dict | None) -> str:
    if not said or said.get("status") != "answered":
        return w.NOT_ANSWERED
    if part["type"] == "text":
        return w.QUOTED.format(text=said["text"])
    label = next((option["label"] for option in part["options"] if option["value"] == said["choice"]), said["choice"])
    return w.YOU_SAID.format(label=label, text=said["text"]) if said["text"] else label


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def report(state: dict, spent: str | None = None) -> dict:
    """The founder's report from a finished state: the verdict, the fixes, the things to confirm, what was found met,
    the points that could not be judged, the answers and the disclaimer.

    ``spent`` is why the OpenAI calls stopped being paid for, when the job that ran the Judge saw it in the agents'
    own log lines: no credit, or the spend limit. The state doesn't record it, so only the live page can name it.
    """
    fixes = [action for action in state["action_plan"] if action["kind"] == FIX]
    confirms = [action for action in state["action_plan"] if action["kind"] == CONFIRM]
    items = [_action(action, number, state) for number, action in enumerate(fixes + confirms, start=1)]
    met = [_met(finding, state) for finding in state["findings"] if finding["verdict"] == judged.SATISFIED]
    unjudged = [ref for ref, status in state["judge_status"]["points"].items() if status in UNJUDGED]
    return {
        "repo": {"name": _folder(state["repo"]["path"]), "commit": state["repo"]["commit_sha"]},
        "verdict": state["verdict"],
        "tone": w.TONES.get(state["verdict"], w.TONES[advice.REVIEW]),
        "verdict_reason": state["verdict_reason"],
        "counts": {FIX: len(fixes), CONFIRM: len(confirms), MET: len(met)},
        "items": items + met,
        "not_judged": {"points": unjudged, "sentence": _not_judged(len(unjudged), spent)} if unjudged else None,
        "answers": answers(state),
        "disclaimer": state["disclaimer"],
    }


def _action(action: dict, number: int, state: dict) -> dict:
    """One item of Agent 5's plan. Every word of it is Agent 5's, and the law is the Judge's kept articles. An item the
    scan made has none, because no finding is behind it, and one plain line of ours stands in their place."""
    lines = action["what_to_change"].split("\n")
    findings = {finding["finding_ref"]: finding for finding in state["findings"]}
    return {
        "number": number,
        "status": action["kind"],
        "title": action["title"],
        "severity": action["severity"],
        "effort": action["effort"],
        "explanation": [line for line in lines if not line.startswith(CONFIRM_OPENS)],
        "confirm": [line for line in lines if line.startswith(CONFIRM_OPENS)],
        "where": _places(action, state),
        "where_note": "" if action["where"] else _rests_on(action, state),
        "findings": len(action["finding_refs"]),
        "law": _law(action["articles"], [findings[ref] for ref in action["finding_refs"] if ref in findings], state),
        "law_note": w.NO_ARTICLE_FROM_THE_SCAN if from_the_scan(action) else "",
    }


def from_the_scan(action: dict) -> bool:
    """Whether Agent 5 made this item by rule from what the scan skipped, with no finding behind it: the binary files
    or the bundled libraries."""
    return not action["finding_refs"] and action["title"] in FROM_THE_SCAN


def _met(finding: dict, state: dict) -> dict:
    """A duty Agent 4 found evidence for, under a plain title, with Agent 4's summary as its words."""
    return {
        "number": None,
        "status": MET,
        "title": met_title(finding, state),
        "severity": None,
        "effort": None,
        "explanation": [finding["summary"]] if finding["summary"] else [],
        "confirm": [],
        "where": _unique(redact(f"{pointer['source']}:{pointer['line']}") for pointer in finding.get("evidence") or []
                         if pointer.get("source") and pointer.get("line")),
        "where_note": "",
        "findings": 1,
        "law": _law(_unique(article["display"] for article in finding["articles"]), [finding], state),
        "law_note": "",
    }


def met_title(finding: dict, state: dict) -> str:
    """What a founder can read as done, never our name for the point.

    Named as Agent 5 names what a finding is about, through its own _fix_name: the rule that decided it, else the duty
    most of its articles state, else its point's default. Only two rules can issue a satisfied finding, the cross-border
    one and the vendor one; any other met duty is the model's, and is titled by its duty. The cross-border title names
    each city the regions resolved to; the vendor title names the company; the legal-basis title names the ground.
    """
    name = _fix_name(finding, state)
    if name == judged.RULE_REGIONS_IN_KINGDOM:
        cities = _cities(finding, state)
        return w.MET_IN_KINGDOM_CITIES.format(cities=_listed(cities)) if cities else w.MET_TITLES[name]
    if name == judged.RULE_VENDOR_NO_PERSONAL_DATA:
        company = rules.point_name(finding, state)
        return w.MET_TITLES[name].format(company=company) if company else w.MET_NO_DATA_TO_A_SERVICE
    if name == judged.LEGAL_BASIS_EVIDENCE and (basis := _basis_words(state)):
        return w.MET_BASIS_NAMED.format(basis=basis)
    return w.MET_TITLES.get(name, w.MET_TITLES[""])


def _cities(finding: dict, state: dict) -> list[str]:
    """The cities the regions this finding rests on resolved to, each once, as the cross-border summary lists them."""
    return sorted({fact["detail"] for pointer, item in rules.evidence_items(finding, state)
                   if pointer.get("key") == "storage_hints" and isinstance(item, dict)
                   for fact in item.get("regions") or [] if fact.get("status") == rules.IN_KINGDOM and fact.get("detail")})


def _basis_words(state: dict) -> str:
    """The ground the founder gave, in the words the Judge's own sentences use, or "" when they gave none."""
    basis = rules.legal_basis(state)
    return judged.BASIS_WORDS.get(basis, basis if basis == "consent" else "") if basis else ""


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def _places(action: dict, state: dict) -> list[str]:
    """Where an item points: its files and lines, or, for the two items no finding is behind, the files the scan skipped
    as binary and the bundled copies of published libraries, named through Agent 5's own functions."""
    if action["where"]:
        return _unique(redact(f"{place['source']}:{place['line']}") for place in action["where"])
    if action["finding_refs"]:
        return []
    if action["title"] == advice.TITLES[advice.UNREAD_FILES]:
        return [redact(file) for file in binary_files(state.get("scan_status"))]
    if action["title"] == advice.TITLES[advice.BUNDLED_LIBRARIES]:
        return [redact(_library_place(sources)) for sources in bundled_libraries(state.get("scan_status")).values()]
    return []


def _library_place(sources: list[str]) -> str:
    """Where one bundled library is: its one file, or the folder its files share, with how many there are."""
    if len(sources) == 1:
        return sources[0]
    return f"{posixpath.commonpath(sources)}/ ({len(sources)} files)"


def _rests_on(action: dict, state: dict) -> str:
    """For an item with no line of code: the questions it rests on, in the words run_report.py prints, through
    run_report's own function. "" when it rests on no answer either."""
    said = run_report._answers_rested_on(action, state)
    return said[:1].upper() + said[1:]


def _law(displays: list[str], findings: list[dict], state: dict) -> list[dict]:
    """The articles the Judge kept for these findings, in the order given, each with its words.

    A kept article carries its own text. A retrieved one holds its paragraph, and the sentence a numbered paragraph
    hangs from is its match's lead_in. One a rule cited by direct lookup holds the whole article, as
    rag.corpus.get_article joins it; when the rule cites one paragraph, that paragraph is shown, under the article's own
    opening sentence, so LAW 6(2) reads as the ground it is rather than as all four grounds. Nothing here is an article
    the Judge dropped.
    """
    matches = {match["id"]: match for match in state.get("legal_matches", [])}
    kept: dict[str, dict] = {}
    for finding in findings:
        for article in finding.get("articles") or []:
            kept.setdefault(article["display"], article)
    law = []
    for citation in displays:
        article = kept.get(citation)
        if article is None:
            continue
        match = matches.get(article.get("match_id")) or {}
        lead_in, text = match.get("lead_in", ""), article.get("text") or match.get("text", "")
        paragraph = (article.get("citation") or {}).get("paragraph")
        if not match and paragraph and (cut := _paragraph_of(text, paragraph)):
            lead_in, text = cut
        law.append({"citation": citation, "lead_in": lead_in, "text": text, "why": article.get("why", "")})
    return law


# A numbered paragraph's opening in an article as rag.corpus.get_article joins it: "2- If the Processing ...".
NUMBERED = re.compile(r"^(\d+)- ")


def _paragraph_of(text: str, paragraph: int) -> tuple[str, str] | None:
    """(the article's opening sentence, one of its paragraphs) from a whole article's text, or None if it has no such
    paragraph. A paragraph's lettered items are lines of their own, and belong to it."""
    opening, found, current = [], [], None
    for line in text.split("\n"):
        numbered = NUMBERED.match(line)
        if numbered:
            current, line = int(numbered.group(1)), line[numbered.end():]
        if current is None:
            opening.append(line)
        elif current == paragraph:
            found.append(line)
    return ("\n".join(opening), "\n".join(found)) if found else None


def _not_judged(count: int, spent: str | None = None) -> str:
    """Why some points were not judged: the OpenAI account unable to pay, when that is known, or else our failure."""
    one, many = w.POINT_NOUNS
    return w.NOT_JUDGED_SPENT.get(spent, w.NOT_JUDGED).format(count=one if count == 1 else many.format(count=count),
                                                              them="it" if count == 1 else "them")


def _folder(path: str) -> str:
    """The scanned folder's name, from a path saved on any system."""
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1]


def _unique(values) -> list:
    return list(dict.fromkeys(values))
