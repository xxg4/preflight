"""Agent 3: a scan and its answers in, the articles that apply out.

    run_agent3(agent1, agent2=None) -> dict

It puts the earlier steps together and adds nothing of its own judgement:

    rag/findings.py       the scan's evidence and the founder's answers become findings
    rag/query_builder.py  each finding becomes 1 to 3 search queries
    rag/retrieve.py       each query is searched by vector and by keyword, fused and reranked
    rag/cross_refs.py     the map adds the articles that belong with what was found
    rag/glossary.py       the defined terms appearing in the matched text are looked up

The result is one entry per finding and paragraph, validated against schemas/agent3_output.json
before it is returned, so Agent 4 never receives a shape it did not agree to. A finding whose
best paragraph scores below MIN_RELEVANCE is named in unmatched_findings instead of being
answered with a weak guess.

Nothing here decides whether the system complies: it says what the scan saw, what the founder
said, which paragraphs the search found, and what the documents define. Agent 4 judges.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from rag.config import (
    AGENT3_BM25_TOP_K,
    AGENT3_RERANKER,
    AGENT3_VECTOR_TOP_K,
    CHAT_PROVIDERS,
    QUERY_BUILDER_LLM,
    QUERY_BUILDER_PROVIDER,
    RRF_K,
    AGENT3_SCHEMA,
    AGENT3_TOP_PARAGRAPHS,
    DEFAULT_EMBEDDING_MODEL,
    DOCUMENT_TEXT,
    MIN_RELEVANCE,
    EmbeddingModel,
)
from rag import pointers
from rag.corpus import articles_by_key
from rag.cross_refs import get_related_with_text
from rag.embeddings import get_model
from rag.findings import (LEGAL_BASIS_ARTICLES, Finding, build_findings, legal_basis_of,
                          load_json)
from rag.glossary import find_terms, lookup_term
from rag.query_builder import QueryBuilder, get_builder, queries_and_source
from rag.retrieve import (
    CROSS_BORDER_ARTICLES,
    CROSS_BORDER_DOCS,
    Match,
    is_cross_border,
    out_of_scope,
    paragraphs_for,
    scope_record,
    searchable_docs,
)
from rag.store import INDEX_DIR, get_article, get_paragraph, index_name, index_paths


# Agent 3's own keys. Every other key in the state belongs to an earlier agent and is never touched.
# "findings" is deliberately not among them: that name is Agent 4's, for its verdicts.
LEGAL_KEYS = ("legal_points", "legal_matches", "legal_unmatched", "legal_definitions",
              "legal_retrieval")
# What Agent 3 actually reads out of the state, and so what must be there. Not all nine of Agent 1's
# keys: repo, scan_status, label_basis and unknowns are for other readers, and demanding them would
# refuse a state that has everything Agent 3 needs.
REQUIRED_KEYS = ("personal_data_fields", "third_party_sdks", "collection_endpoints",
                 "consent_signals", "storage_hints")


def match_id(finding_ref: str, chunk_id: str) -> str:
    """A stable id for one point and one paragraph: the same run twice gives the same id.

    It is a hash rather than a position so that it does not move when a point is added ahead of it:
    a report that cites these ids must keep citing the same paragraphs.
    """
    return "m" + hashlib.sha256(f"{finding_ref}\n{chunk_id}".encode("utf-8")).hexdigest()[:12]


def evidence_of(finding: Finding) -> dict:
    """The finding's own evidence, in the shape Agent 4 reads: code lines and answers."""
    code = []
    for evidence in finding.code_evidence:
        where = (f"{evidence['source']}:{evidence['line']}"
                 if evidence.get("source") and evidence.get("line") is not None else "")
        what = (evidence.get("snippet") or evidence.get("signal") or evidence.get("route")
                or evidence.get("package") or evidence.get("field") or "")
        line = " ".join(part for part in (where, str(what)) if part)
        if line and line not in code:
            code.append(line)
    if not finding.code_evidence and finding.kind == "consent_signal":
        code.append(finding.finding_ref)
    if finding.kind == "consent_signal" and finding.finding_ref not in code:
        code.append(finding.finding_ref)
    return {
        "code": code,
        "answers": [{"id": answer["id"], "question": answer.get("question", ""),
                     "answer": answer["answer"]} for answer in finding.answers],
    }


def definitions_for(texts: list[str]) -> list[dict]:
    """The defined terms appearing in the given texts, each with one definition, word for word.

    A regulation whose entry only points back to the Law's Article 1 is skipped in favour of the
    definition that has the wording, so Agent 4 always receives real text.
    """
    found: dict[str, dict] = {}
    for text in texts:
        for key in find_terms(text):
            if key in found:
                continue
            entry = lookup_term(key)
            if not entry:
                continue
            definition = next((d for d in entry["definitions"] if not d.get("refers_to")),
                              entry["definitions"][0])
            found[key] = {"term": entry["term"], "doc": definition["doc"],
                          "definition": definition["text"]}
    return [found[key] for key in sorted(found)]


def lead_in_for(match: Match) -> str:
    """The article's opening sentence when the citation is a numbered paragraph under one, else "".

    LAW Article 13(1) is "The legal basis for collecting their Personal Data." and nothing more: a
    list item that states no duty on its own. What makes it one -- "When collecting Personal Data
    directly from the Data Subject, the Controller shall take appropriate measures to inform the
    Data Subject of the following upon Collection:" -- is a sibling chunk, and a citation Agent 4
    cannot read is worse than no citation. Twenty per cent of the corpus is a paragraph of this
    kind, so it travels with the paragraph rather than being left to be looked up.
    """
    if match.paragraph is None:
        return ""
    return get_paragraph(match.doc, match.article, None) or ""


def entry_for(finding: Finding, match: Match, seen_related: set, rank: int = 1,
              excluded: frozenset = frozenset()) -> dict:
    """One matched paragraph, with the related articles the map cites the first time they appear.

    The finding's evidence is not repeated here: it is sent once, under the top-level "findings",
    and every entry carries the finding_ref that resolves it.

    A cross-border partner is left out when the finding's own facts rule that instrument out. LAW
    Article 29 is linked to three Transfer Regulation articles, so without this a finding whose
    regions place the data in the Kingdom would have the instrument walked back in through the map
    after the search had ruled it out. The same holds for the two paragraph-level scopes, which the
    map would otherwise walk back in a paragraph at a time: an out-of-scope paragraph is dropped
    from its partner, and a partner all of whose paragraphs are out of scope is dropped whole.
    """
    in_kingdom = searchable_docs(finding) is not None
    related = []
    for partner in get_related_with_text(match.doc, match.article):
        if in_kingdom and is_cross_border(partner["doc"], partner["article"]):
            continue
        if (partner["doc"], partner["article"]) in seen_related:
            continue
        paragraphs = [paragraph for paragraph in partner["paragraphs"]
                      if (partner["doc"], partner["article"],
                          paragraph["paragraph"]) not in excluded]
        if not paragraphs:
            continue
        seen_related.add((partner["doc"], partner["article"]))
        related.append({**partner, "paragraphs": paragraphs})
    return {
        "id": match_id(finding.finding_ref, match.chunk_id),
        "finding_ref": finding.finding_ref,
        "rank": rank,
        "citation": match.citation,
        "display": match.display,
        "title": match.title,
        # The stored paragraph, read back by its citation so the text and the citation cannot drift.
        "text": get_paragraph(match.doc, match.article, match.paragraph) or match.text,
        "lead_in": lead_in_for(match),
        "relevance_score": match.relevance_score,
        "found_by": match.found_by,
        "related": related,
    }


def curated_basis(state: dict, excluded: frozenset) -> tuple[dict, list[dict]] | tuple[None, list]:
    """The article behind the legal basis the founder claimed, attached without searching.

    On clean_shop the founder answered contract_or_law and LAW 6(2) appeared nowhere in the
    output, so Agent 4 could not check the ground they claimed against the ground itself. A search
    will not reliably find it: the queries are written from the scan's evidence, not from the
    answer. So this is a lookup, and it says so -- query_builder "curated", found_by ["curated"]
    and no relevance_score, because nothing ranked it.
    """
    choice, pointer = legal_basis_of(state)
    if choice is None or choice not in LEGAL_BASIS_ARTICLES:
        return None, []

    finding = Finding(f"legal basis answered: {choice}", "legal_basis", "legal_basis")
    evidence = [pointer] + purpose_pointers(state)
    if choice == CONSENT_BASIS:
        # A founder who claims consent is judged on whether consent can be shown, and the lines
        # that show it -- the checkbox, the server check, the stored record -- sit on other
        # points. Shown the answer alone, the Judge said, correctly, "the evidence contains only
        # the founder's answer" in every one of five evaluation runs. So the point cites them too.
        evidence += consent_evidence_pointers(state)
    point = {"finding_ref": finding.finding_ref, "kind": finding.kind, "topic": finding.topic,
             "evidence": evidence, "queries": [], "query_builder": "curated"}
    entries, seen_related = [], set()
    for rank, (doc, article, paragraph) in enumerate(LEGAL_BASIS_ARTICLES[choice], start=1):
        text = get_paragraph(doc, article, paragraph) or get_article(doc, article)
        match = Match(chunk_id=f"{doc}_{article}_{paragraph}", doc=doc, article=article,
                      paragraph=paragraph, title=title_of(doc, article), text=text,
                      relevance_score=None, found_by=["curated"])
        entries.append(entry_for(finding, match, seen_related, rank, excluded))
    return point, entries


CONSENT_BASIS = "consent"
CONSENT_EVIDENCE_KINDS = ("ui_prompt", "server_check", "storage")
PURPOSE_PART = ("processing_basics", "purpose_of_processing")


def purpose_pointers(state: dict) -> list[dict]:
    """The founder's own statement of what the data is used for, when they gave one, as a pointer.

    A basis is weighed against the uses it is claimed for: legitimate interest is not available for Health Data,
    and a contract does not cover product analytics. Without the purpose, a clinic's legal basis would be judged
    without the health data its purpose names. So the point cites it.
    """
    question_id, part_id = PURPOSE_PART
    for index, entry in enumerate(state.get("answers") or []):
        if entry.get("question_id") != question_id:
            continue
        for part in entry.get("parts", []):
            if part.get("part_id") == part_id and part.get("status") == "answered" and (part.get("text") or "").strip():
                return [pointers.to_answer(index, part_id)]
    return []


def consent_evidence_pointers(state: dict) -> list[dict]:
    """A pointer to each consent line that shows the mechanism: asked, checked, or recorded."""
    lines = (state.get("consent_signals") or {}).get("evidence") or []
    return [pointers.to_item("consent_signals.evidence", index, item)
            for index, item in enumerate(lines)
            if isinstance(item, dict) and item.get("kind") in CONSENT_EVIDENCE_KINDS]


def title_of(doc: str, article: int) -> str:
    """An article's title as the corpus stores it; the Law's own articles have none."""
    chunks = articles_by_key().get((doc, article)) or [{}]
    return chunks[0].get("title", "")


def point_for(finding: Finding, queries: list[str], source: str) -> dict:
    """One thing to check: what it rests on, and how its articles were looked for.

    The evidence is cited, not copied: pointers into the keys Agents 1 and 2 already wrote
    (rag/pointers.py). The state says each fact once, and Agent 4 resolves a pointer with the same
    module Agent 3 wrote it with.
    """
    return {
        "finding_ref": finding.finding_ref,
        "kind": finding.kind,
        "topic": finding.topic,
        "evidence": list(finding.evidence_pointers)
                    + [answer["pointer"] for answer in finding.answers if answer.get("pointer")],
        "queries": list(queries),
        "query_builder": source,
    }


def index_record(model: str | EmbeddingModel | None, template: str, index_dir: Path) -> dict:
    """What the search actually ran over, read from the index's own record."""
    _, _, info_path = index_paths(index_name(model, template), Path(index_dir))
    if not info_path.is_file():
        return {}
    info = json.loads(info_path.read_text(encoding="utf-8"))
    return {"embedding_model_id": info.get("model_id"), "dimension": info.get("dimension"),
            "index_chunks_hash": info.get("chunks_hash"), "index_built": info.get("date")}


def retrieval_record(model, template: str, index_dir: Path, reranker: str | None, minimum: float,
                     top: int, builders: list[str], legal_basis: str | None = None) -> dict:
    """How this evidence was produced, saved with it.

    A saved state is the record a report is regenerated from, so it has to say what found the
    articles: a different embedding model, index or floor is a different set of citations.
    """
    settings = CHAT_PROVIDERS.get(QUERY_BUILDER_PROVIDER, {}).get("extra", {})
    return {
        "embedding_model": get_model(model).name,
        **index_record(model, template, index_dir),
        "document_text": template,
        "query_model": QUERY_BUILDER_LLM,
        "query_provider": QUERY_BUILDER_PROVIDER,
        "query_settings": dict(settings),
        "query_builders": sorted(set(builders)),
        "rrf_k": RRF_K,
        "vector_top_k": AGENT3_VECTOR_TOP_K,
        "bm25_top_k": AGENT3_BM25_TOP_K,
        "reranker": reranker,
        "min_relevance": minimum,
        "top_paragraphs": top,
        "cross_border_scope": {"docs": list(CROSS_BORDER_DOCS),
                               "articles": [list(pair) for pair in CROSS_BORDER_ARTICLES],
                               "rule": "excluded when Agent 1's region facts place every region "
                                       "the point names inside the Kingdom"},
        **scope_record(legal_basis),
        "run_date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def validate(state: dict, schema_path: Path = AGENT3_SCHEMA) -> dict:
    """Check Agent 3's own keys against the schema, and that every citation in them lands.

    Raises jsonschema.ValidationError for the shape, and ValueError for a citation that does not
    resolve: a matched paragraph whose finding_ref names no point, or a point whose evidence
    pointer does not land in the state it was written for. JSON Schema cannot express either join,
    and each one would reach Agent 4 silently.
    """
    import jsonschema

    written = {key: state[key] for key in LEGAL_KEYS if key in state}
    jsonschema.validate(written, json.loads(Path(schema_path).read_text(encoding="utf-8")))

    known = {point["finding_ref"] for point in state["legal_points"]}
    dangling = sorted({match["finding_ref"] for match in state["legal_matches"]} - known)
    if dangling:
        raise ValueError(f"legal_matches cites {len(dangling)} finding_ref(s) that legal_points does "
                         f"not carry, so their evidence would be lost: {', '.join(dangling)}")

    problems = [f"{point['finding_ref']}: {why}" for point in state["legal_points"]
                for why in pointers.unresolved(state, point["evidence"])]
    if problems:
        raise ValueError("legal_points cites evidence that is not in this state: "
                         + "; ".join(problems))

    return state


def run_agent3(state: dict, agent2: dict | None = None, model: str | EmbeddingModel | None = None,
               builder: QueryBuilder | None = None, reranker: str | None = AGENT3_RERANKER,
               document_text: str = DOCUMENT_TEXT, index_dir: Path = INDEX_DIR,
               top: int = AGENT3_TOP_PARAGRAPHS, minimum: float = MIN_RELEVANCE,
               schema_path: Path = AGENT3_SCHEMA) -> dict:
    """The state with Agent 3's five keys appended, and nothing an earlier agent wrote touched.

    Agent 3 is the third writer into one growing object: Agent 1's nine keys, Agent 2's three, then
    these five. It appends once, and the state it is handed is not changed -- a new one comes back.

    legal_matches is the complete record of what retrieval found, and Agent 4 reads all of it.
    Nothing is trimmed to a context budget: token limits are not a constraint on this project, and
    a saved state is what a report is regenerated from, so a paragraph dropped here would be gone
    for good -- recoverable only by re-running retrieval, whose queries a model writes and does not
    reproduce exactly.
    """
    present = [key for key in LEGAL_KEYS if key in state]
    if present:
        raise ValueError(f"the state already carries {', '.join(present)}: Agent 3 appends once, and "
                         f"never edits what it or an earlier agent wrote")
    missing = [key for key in REQUIRED_KEYS if key not in state]
    if missing:
        raise ValueError(f"the state is missing {', '.join(missing)}: Agent 3 reads what Agent 1 wrote")

    findings = build_findings(state, agent2)
    basis, _ = legal_basis_of(state)
    excluded = out_of_scope(basis)          # the same scope for every point in the run
    builder = builder or get_builder()
    points: list[dict] = []
    entries: list[dict] = []
    unmatched: list[str] = []
    answered: list[Finding] = []

    for finding in findings:
        queries, source = queries_and_source(finding, builder)
        matches = paragraphs_for(finding, queries, model=model, template=document_text,
                                 index_dir=index_dir, reranker=reranker, top=top, minimum=minimum,
                                 excluded=excluded)
        if not matches:
            unmatched.append(finding.finding_ref)
            continue
        points.append(point_for(finding, queries, source))
        answered.append(finding)
        seen_paragraphs: set = set()
        seen_related: set = set()
        for match in matches:
            if match.chunk_id in seen_paragraphs:      # the same paragraph found by two queries
                continue
            seen_paragraphs.add(match.chunk_id)
            entries.append(entry_for(finding, match, seen_related, len(seen_paragraphs), excluded))

    curated, curated_entries = curated_basis(state, excluded)
    if curated is not None:                 # last: it rests on the answer, not on the code
        points.append(curated)
        entries.extend(curated_entries)

    if agent2 is None:
        # Appending to one state, everything a point rests on is in it, so a point that cites
        # nothing is a point Agent 4 could not trace. Only the two-document example mode, where the
        # answers are a separate file, can honestly produce one.
        silent = [point["finding_ref"] for point in points if not point["evidence"]]
        if silent:
            raise ValueError(f"{len(silent)} point(s) cite nothing in this state: {', '.join(silent)}")

    read = [entry["text"] for entry in entries]
    for finding in answered:
        evidence = evidence_of(finding)
        read += evidence["code"] + [answer["answer"] for answer in evidence["answers"]]

    appended = copy.deepcopy(state)
    appended["legal_points"] = points
    appended["legal_matches"] = entries
    appended["legal_unmatched"] = unmatched
    appended["legal_definitions"] = definitions_for(read)
    appended["legal_retrieval"] = retrieval_record(
        model, document_text, index_dir, reranker, minimum, top,
        [point["query_builder"] for point in points], basis)
    return validate(appended, schema_path)


def run_agent3_files(state_path: str | Path, agent2_path: str | Path | None = None, **options) -> dict:
    """run_agent3() straight from the saved state file Agents 1 and 2 wrote."""
    return run_agent3(load_json(state_path),
                      load_json(agent2_path) if agent2_path else None, **options)


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    import argparse

    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Append Agent 3's keys to a saved state and print what it found.")
    parser.add_argument("state", nargs="?", default=root / "tests/fixtures/preflight_clean_repo.json",
                        help="the state file Agents 1 and 2 wrote")
    parser.add_argument("agent2", nargs="?", default=None,
                        help="a separate answers document, for the two-file example fixtures")
    parser.add_argument("--json", action="store_true", help="print the whole appended state")
    parser.add_argument("--out", type=Path,
                        help="write the appended state here instead of back to the state file")
    parser.add_argument("--dry-run", action="store_true", help="write nothing, just print")
    parser.add_argument("--no-rerank", action="store_true", help="skip reranking (fusion order only)")
    args = parser.parse_args(argv)

    state = run_agent3_files(args.state, args.agent2,
                             reranker=None if args.no_rerank else AGENT3_RERANKER)
    written = None
    if not args.dry_run:
        # Agent 3 appends to the saved state file: that file is the record a report is regenerated
        # from. Appending twice is refused above, so this cannot quietly overwrite its own work.
        written = Path(args.out) if args.out else Path(args.state)
        written.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return 0

    record, matches = state["legal_retrieval"], state["legal_matches"]
    print(f"{len(state['legal_points'])} point(s); {len(matches)} paragraph(s); "
          f"{len(state['legal_unmatched'])} unmatched\n")
    for finding_ref in dict.fromkeys(match["finding_ref"] for match in matches):
        print(finding_ref)
        for match in (m for m in matches if m["finding_ref"] == finding_ref):
            score = f"{match['relevance_score']:.3f}" if match["relevance_score"] is not None                 else "curated"
            print(f"   {score:>7}  {match['display']:<34} {match['title'][:40]}")
            print(f"          {match['text'][:96]}...")
            for partner in match["related"]:
                print(f"          related: {partner['display']} ({len(partner['paragraphs'])} paragraphs)")
    if state["legal_unmatched"]:
        print("\nunmatched: " + ", ".join(state["legal_unmatched"]))
    print("\ndefinitions used: " + ", ".join(d["term"] for d in state["legal_definitions"]))
    print(f"retrieval: {record['embedding_model']} | reranker {record['reranker']} | "
          f"queries {'+'.join(record['query_builders']) or 'none'}")
    if written:
        print(f"appended to {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
