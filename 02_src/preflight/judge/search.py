"""The re-search loop: when the gate drops every article for a point, ask Agent 3 to look again.

9 of the 21 points on the test repos received no *right* article, so a point whose gate comes back empty is a real
and regular outcome rather than an edge case. The loop writes a new query from **the gate's own reasons for
dropping** each article -- what was wrong with them, and what the point actually needs -- and searches again.

    research(finding, point, state, client)  ->  [judge_searches entries], the rescued articles

**It is Agent 3's own search path, not a second one.** Five public functions do the work: ``build_findings`` and
``legal_basis_of`` to rebuild the Finding and the founder's basis, ``out_of_scope`` for the authority and
public-entity scopes, ``paragraphs_for`` for the search itself, and ``entry_for`` to render a hit into the shape
``legal_matches`` uses. The cross-border scope needs no argument at all: ``paragraphs_for`` calls
``searchable_docs(finding)`` internally. So all three scopes apply in all three places a scope must -- the vector
half, the keyword half and the cross-reference map -- **because it is the same code, not because this module
remembered to**.

Four things bound it:

- **At most two attempts, and only for a point whose status is no_articles.** A point that already has an article
  that applies is not searched again.
- **The query may not name a document or an article number.** A query that does is refused and recorded, and the
  attempt ends. The scopes would block an excluded article anyway; steering retrieval by citation rather than by
  meaning is how a search stops measuring relevance at all.
- **The index must be the one the state was built against.** If ``index_chunks_hash`` differs from
  ``legal_retrieval``'s, nothing is searched: a retry against a different corpus would put two corpora in one state.
- **A rescue changes the articles and the fact to confirm, never the verdict or the severity** (the key's rule). The
  verdict the gate offers on a re-search is recorded and logged, and it is not applied.

Agent 3's retrieval is imported inside the functions rather than at the top. It pulls numpy, faiss and the embedding
stack, which C4' admits for ``preflight/judge/`` and for nothing else, and importing it lazily means a run that
never re-searches never loads it -- and that a test which stubs the search needs none of it installed.
"""

import json
import logging

import openai
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from judge import gate
from judge import wording as w
from judge.rules import evidence_items, leaves_kingdom
from scanner import redact
from scanner.interpret import MAX_ATTEMPTS, MODEL, RETRY_WAIT, TRANSIENT_ERRORS, ReplyRefused, retried

logger = logging.getLogger(__name__)

MAX_SEARCHES = 2

REFUSED_NAMES_AN_ARTICLE = "refused: the query named a document or an article number"
REFUSED_WRONG_INDEX = "refused: the index is not the one this state was built against"

SYSTEM_PROMPT = """\
You write one search query for a legal corpus: Saudi Arabia's Personal Data Protection Law, its Implementing \
Regulation and its Transfer Regulation.

A search has already run for this finding, and every article it returned was judged not to apply. You are given the \
finding, the evidence behind it, and each rejected article with the reason it was rejected. Read the reasons: they \
say what the last search reached instead of what this finding needs.

Write a query that describes **the duty this finding turns on**, in the vocabulary those documents use -- \
Controller, Data Subject, Processing, Disclosure, Transfer outside the Kingdom, Consent, and so on. Describe the \
obligation, not the code.

Rules for the query:
- Never name a document, an article or a paragraph number. Not "Article 19", not "the Transfer Regulation", not \
"LAW 13". A query that names one is thrown away. Describe the duty in words instead.
- Do not repeat the rejected articles' subjects. They were wrong for this finding.
- One or two sentences. No quotation marks.

Also give "needs": one plain sentence on what this finding actually needs an article about. It is kept for the \
record and is not searched.
"""

# What a query may not name. Article numbers in any of the shapes a model writes them, and the documents' own names
# and the short codes the state uses for them.
FORBIDDEN_WORDS = ("article", "paragraph", "transfer regulation", "implementing regulation", "pdpl law",
                   "law 1", "law 2", "law 3", "law 4", "law 5", "law 6", "law 7", "law 8", "law 9",
                   "ir 1", "ir 2", "ir 3", "ir 4", "ir 5", "ir 6", "ir 7", "ir 8", "ir 9",
                   "art.", "art ")


class QueryNamesAnArticle(ValueError):
    """The model named a document or an article number, so the query was thrown away (not retried)."""


class WrongIndex(RuntimeError):
    """The index on disk is not the one this state's evidence was retrieved from."""


def research(finding: dict, point: dict, state: dict, client: openai.OpenAI) -> tuple[list[dict], list[dict]]:
    """Search again for one point whose gate came back empty. Returns (what to record, the articles rescued).

    Never raises: a failed attempt is recorded with its reason and the point keeps the verdict and severity it
    already had. That is the fallback rule this project applies everywhere -- a failure costs what it is about, and
    nothing more.
    """
    ref = finding["finding_ref"]
    records: list[dict] = []

    try:
        index = _index_record(state)
    except Exception as error:                            # noqa: BLE001 - a missing index costs the loop, not the run
        logger.error("could not read the index record (%s: %s), so %r was not searched again",
                     type(error).__name__, error, ref)
        return [_refused(ref, 1, REFUSED_WRONG_INDEX, "", "")], []

    wanted = state.get("legal_retrieval", {}).get("index_chunks_hash", "")
    if index.get("index_chunks_hash") != wanted:
        logger.error("the index on disk holds %s and this state's evidence came from %s, so %r was not searched "
                     "again: a retry against a different corpus would put two corpora in one state",
                     (index.get("index_chunks_hash") or "nothing")[:12], (wanted or "nothing")[:12], ref)
        return [_refused(ref, 1, REFUSED_WRONG_INDEX, "", index.get("index_chunks_hash", ""))], []

    seen = {article["match_id"] for article in finding["articles_dropped"]}
    seen |= {match["id"] for match in state["legal_matches"] if match["finding_ref"] == ref}
    dropped = list(finding["articles_dropped"])

    for attempt in range(1, MAX_SEARCHES + 1):
        record, kept = _attempt(finding, point, state, client, attempt, dropped, seen, index)
        records.append(record)
        if kept:
            logger.info("%r was rescued on attempt %d, with %d article(s) that apply", ref, attempt, len(kept))
            return records, kept
        dropped = record["dropped"] or dropped
        seen |= {match["id"] for match in record["matches"]}
        if record["query"] == "":                         # refused or failed: a second attempt would fail the same
            break

    logger.info("%r found nothing that applies after %d attempt(s), so it stays unclear with its severity intact",
                ref, len(records))
    return records, []


def _attempt(finding: dict, point: dict, state: dict, client: openai.OpenAI, attempt: int,
             dropped: list[dict], seen: set, index: dict) -> tuple[dict, list[dict]]:
    """One search: write a query, run Agent 3's own retrieval with it, and gate what comes back."""
    ref = finding["finding_ref"]
    try:
        written = _write_query(point, state, dropped, client)
    except QueryNamesAnArticle as error:
        logger.error("the query written for %r named a document or an article (%s), so it was thrown away: a query "
                     "that steers by citation has stopped measuring relevance", ref, error)
        return _refused(ref, attempt, REFUSED_NAMES_AN_ARTICLE, "", index.get("index_chunks_hash", "")), []
    except Exception as error:                            # noqa: BLE001 - one attempt's failure, recorded as one
        logger.error("writing a query for %r failed (%s: %s)", ref, type(error).__name__, error)
        return _refused(ref, attempt, f"failed: {type(error).__name__}", "", index.get("index_chunks_hash", "")), []

    try:
        found, scopes = _retrieve(point, state, written["query"])
    except Exception as error:                            # noqa: BLE001
        logger.error("searching again for %r failed (%s: %s)", ref, type(error).__name__, error)
        return _refused(ref, attempt, f"failed: {type(error).__name__}", written["query"],
                        index.get("index_chunks_hash", "")), []

    repeated = [entry["id"] for entry in found if entry["id"] in seen]
    fresh = [entry for entry in found if entry["id"] not in seen]
    record = {
        "finding_ref": ref, "attempt": attempt,
        "query": written["query"], "needs": written["needs"],
        "because": [article["why"] for article in dropped],
        "query_model": written["model"], "scopes_applied": scopes,
        "index_chunks_hash": index.get("index_chunks_hash", ""),
        "matches": fresh, "repeated": repeated, "kept": [], "dropped": [], "refused": "",
    }
    if not fresh:
        logger.info("attempt %d for %r returned %d paragraph(s), all of them already judged for this point",
                    attempt, ref, len(repeated))
        return record, []

    try:
        answer = gate.judge(point, fresh, state, client)
    except Exception as error:                            # noqa: BLE001
        logger.error("judging attempt %d for %r failed (%s: %s)", attempt, ref, type(error).__name__, error)
        record["refused"] = f"failed: {type(error).__name__}"
        return record, []

    record["kept"] = [article["match_id"] for article in answer["kept"]]
    record["dropped"] = answer["dropped"]
    # The key's rule: a rescue changes the articles and the fact to confirm, never the verdict or the severity.
    # What the gate offered is recorded so a disagreement is visible rather than silently applied.
    record["verdict_offered"] = answer["verdict"]
    if answer["verdict"] != w.UNCLEAR:
        logger.warning("attempt %d for %r came back %r, which a re-search may not apply: the verdict and severity "
                       "this point already has are kept", attempt, ref, answer["verdict"])
    return record, answer["kept"]


def _refused(ref: str, attempt: int, reason: str, query: str, index_hash: str) -> dict:
    return {"finding_ref": ref, "attempt": attempt, "query": query, "needs": "", "because": [],
            "query_model": "", "scopes_applied": [], "index_chunks_hash": index_hash,
            "matches": [], "repeated": [], "kept": [], "dropped": [], "refused": reason}


# ---------------------------------------------------------------------------
# Writing the query
# ---------------------------------------------------------------------------

def _write_query(point: dict, state: dict, dropped: list[dict], client: openai.OpenAI) -> dict:
    payload = {
        "finding": {"finding_ref": point["finding_ref"], "kind": point.get("kind", ""),
                    "topic": point.get("topic", "")},
        "evidence": gate.evidence_lines(point, state),
        "articles_that_did_not_apply": [{"citation": article["display"], "why_it_was_rejected": article["why"]}
                                        for article in dropped],
    }
    places = redact.unredacted({"system": SYSTEM_PROMPT, "user": payload})
    if places:
        raise gate.SecretInPayload(f"secret-shaped text in {', '.join(places)}")

    # Its retries are logged the way the gate's are.
    retrying = Retrying(stop=stop_after_attempt(MAX_ATTEMPTS), wait=RETRY_WAIT, reraise=True,
                        retry=retry_if_exception_type(TRANSIENT_ERRORS), before_sleep=gate._log_retry)
    reply, model = retried(retrying, _request, client, payload)
    query = str(reply.get("query", "")).strip()
    needs = redact.redact(str(reply.get("needs", "")).strip())
    if not query:
        raise ReplyRefused("the query is empty")
    named = names_an_article(query)
    if named:
        raise QueryNamesAnArticle(f"it says {named!r}")
    return {"query": redact.redact(query), "needs": needs, "model": model}


def names_an_article(query: str) -> str:
    """The forbidden word a query names, or "". A query that steers by citation is not measuring relevance."""
    said = query.lower()
    for word in FORBIDDEN_WORDS:
        if word in said:
            return word
    return ""


def _request(client: openai.OpenAI, payload: dict) -> tuple[dict, str]:
    completion = client.chat.completions.create(
        model=MODEL, temperature=0, reasoning_effort="none", response_format=_reply_format(),
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
    )
    choice = completion.choices[0]
    if choice.finish_reason != "stop":
        raise ReplyRefused(f"the reply stopped before it finished (finish_reason {choice.finish_reason!r})")
    if choice.message.refusal:
        raise ReplyRefused(f"the model refused to write a query: {choice.message.refusal}")
    return json.loads(choice.message.content), completion.model or ""


def _reply_format() -> dict:
    return {"type": "json_schema", "json_schema": {"name": "query", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["query", "needs"],
        "properties": {"query": {"type": "string"}, "needs": {"type": "string"}}}}}


# ---------------------------------------------------------------------------
# Agent 3's own search path
# ---------------------------------------------------------------------------

def _retrieve(point: dict, state: dict, query: str) -> tuple[list[dict], list[str]]:
    """Run Agent 3's retrieval with one new query, and render what comes back as legal_matches entries.

    Every scope applies because this is Agent 3's code: ``out_of_scope`` carries the authority and public-entity
    sets, ``paragraphs_for`` applies the cross-border scope itself through ``searchable_docs``, and ``entry_for``
    refuses to walk an excluded paragraph back in through the cross-reference map.
    """
    from rag.agent3 import entry_for
    from rag.findings import build_findings, legal_basis_of
    from rag.retrieve import paragraphs_for, searchable_docs

    ref = point["finding_ref"]
    # One state, appended to: the second argument is the two-document mode and drops the answer pointers.
    finding = next((f for f in build_findings(state) if f.finding_ref == ref), None)
    if finding is None:
        raise LookupError(f"{ref!r} is not a finding this state builds, so it cannot be searched again")

    basis, _ = legal_basis_of(state)
    excluded = out_of_scope(basis)
    # "application" is in out_of_scope on this loop's own evidence: it brought LAW 2(1), the Law's scope article,
    # back for broken_shop's S3_BUCKET in every one of five runs.
    scopes = ["authority", "application"] + (["public_entity"] if basis and basis != "public_entity" else []) + \
             (["cross_border"] if searchable_docs(finding) is not None else [])
    if names_no_region(point, state):
        # Per point, and Agent 4's rule only: Agent 3's original search stays as designed. There, a line that
        # names no region rules nothing out, and on the original search that costs nothing. On a re-search it
        # handed the Judge nine Transfer Regulation articles for clean_shop's consent-receipts bucket. This does not
        # assert the bucket is in the Kingdom -- a bucket's location is
        # set at creation, which is the conflict recorded during labelling -- it only refuses to search for a
        # transfer that nothing has raised.
        excluded = frozenset(excluded | cross_border_chunks())
        scopes.append("no_region_cross_border")

    matches = paragraphs_for(finding, [query], excluded=excluded)
    seen_related: set = set()
    return [entry_for(finding, match, seen_related, rank, excluded)
            for rank, match in enumerate(matches, start=1)], scopes


UNMATCHED = "unmatched"


def unmatched_points(state: dict) -> tuple[list[dict], list[str]]:
    """(the points Agent 3 looked for and found nothing for, rebuilt as legal_points carries a point; any it can't).

    ``legal_unmatched`` names each point whose paragraphs all fell below MIN_RELEVANCE. run_judge judges each like a
    point that arrived with no article: unclear with the severity its own facts earn, searched again, and shown, so a
    point the system knew about never vanishes from the report or lets it read "No major issues found".

    It is rebuilt with Agent 3's own code, as ``_retrieve`` rebuilds a Finding: ``build_findings``, then ``point_for``
    with no queries, since none found anything. The rebuilt point is read, never written: ``legal_points`` is Agent 3's.
    A name this state no longer builds comes back in the second list, and run_judge records it as failed, never judged,
    which holds the all-clear back too. Agent 3 is imported only when there is a point to rebuild.
    """
    refs = list(state.get("legal_unmatched") or [])
    if not refs:
        return [], []
    from rag.agent3 import point_for
    from rag.findings import build_findings

    built = {finding.finding_ref: finding for finding in build_findings(state)}
    return ([point_for(built[ref], [], UNMATCHED) for ref in refs if ref in built],
            [ref for ref in refs if ref not in built])


def names_no_region(point: dict, state: dict) -> bool:
    """True when every storage line this point rests on names no region, and nothing places its data outside.

    "Nothing places it outside" is rules.leaves_kingdom, which reads a region Agent 1 resolved, the founder's own
    answer about the vendor, and a storage hint that places the vendor's provider. A point with no storage line at
    all is not this case, and neither is one whose line names a region anywhere.
    """
    hints = [item for pointer, item in evidence_items(point, state)
             if pointer.get("key") == "storage_hints" and isinstance(item, dict)]
    return bool(hints) and all(not (item.get("regions") or []) for item in hints) \
        and not leaves_kingdom(point, state)


def cross_border_chunks() -> frozenset:
    """Every paragraph of the instruments that only apply when data leaves the Kingdom, at chunk grain.

    Agent 3's own definition of the instruments (rag.retrieve.is_cross_border), applied to the corpus so it can go
    into the same ``excluded`` set the other scopes use -- which is what makes it hold in the vector half, the
    keyword half and the cross-reference map alike.
    """
    from rag.corpus import load_chunks
    from rag.retrieve import is_cross_border
    return frozenset((chunk["doc"], chunk["article"], chunk["paragraph"]) for chunk in load_chunks()
                     if is_cross_border(chunk["doc"], chunk["article"]))


def out_of_scope(basis: str | None):
    """Agent 3's own scope set, imported here so a test can stub this one name."""
    from rag.retrieve import out_of_scope as agent_3_scope
    return agent_3_scope(basis)


def _index_record(state: dict) -> dict:
    """What the index on disk was built from, read from its own record."""
    from rag.agent3 import index_record
    from rag.config import DOCUMENT_TEXT
    from rag.store import INDEX_DIR
    return index_record(None, DOCUMENT_TEXT, INDEX_DIR)
