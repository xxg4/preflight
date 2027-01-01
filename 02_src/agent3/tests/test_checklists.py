"""Fixed checklists: what each repo's output must and must never contain.

These are not labels and they are not scored. They are invariants the user set, and they run
offline against `tests/fixtures/scored/<repo>.agent3.json` -- states produced by `run_agent3` from
the cached queries, so the suite never calls a model. Regenerate them deliberately:

    ../preflight/.venv/Scripts/python.exe ../evaluation/agent3/scripts/score.py --warm-cache <repo>
    python -c "..."                     # see evaluation/agent3/README.md

A must-never is the cheaper half to break and the more expensive half to miss: a wrong article is
Agent 4's to filter, but an article about a Public Entity or the regulator's own licensing powers
can never be right for a startup, so its presence is a fault in the system rather than in a ranking.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag.findings import LEGAL_BASIS_ARTICLES                                 # noqa: E402
from rag.retrieve import AUTHORITY_CHUNKS, PUBLIC_ENTITY_CHUNKS               # noqa: E402

SCORED = ROOT / "tests" / "fixtures" / "scored"
REPOS = ("broken_shop", "clean_shop", "flask_o_shop")
GLOSSARY = 1                    # LAW Article 1 is the definitions; it is never an answer


def load(repo: str) -> dict:
    path = SCORED / f"{repo}.agent3.json"
    if not path.is_file():
        pytest.skip(f"{path.name} not built yet")
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module", params=REPOS)
def scored(request) -> dict:
    return load(request.param)


def articles_of(state: dict) -> set[tuple[str, int, int | None]]:
    """Every paragraph delivered as a match."""
    return {(m["citation"]["doc"], m["citation"]["article"], m["citation"]["paragraph"])
            for m in state["legal_matches"]}


def partner_articles_of(state: dict) -> set[tuple[str, int, int | None]]:
    """Every paragraph delivered as a cross-reference."""
    return {(r["doc"], r["article"], p["paragraph"])
            for m in state["legal_matches"] for r in m["related"] for p in r["paragraphs"]}


def everything(state: dict) -> set[tuple[str, int, int | None]]:
    return articles_of(state) | partner_articles_of(state)


def for_point(state: dict, finding_ref: str) -> set[tuple[str, int]]:
    """The articles delivered for one point, matched or cross-referenced."""
    found = set()
    for match in state["legal_matches"]:
        if match["finding_ref"] != finding_ref:
            continue
        found.add((match["citation"]["doc"], match["citation"]["article"]))
        found |= {(r["doc"], r["article"]) for r in match["related"]}
    return found


def basis_of(state: dict) -> str | None:
    for answer in state.get("answers", []):
        for part in answer["parts"]:
            if part["part_id"] == "legal_basis" and part["status"] == "answered":
                return part["choice"] or None
    return None


# --------------------------------------------------------------------------
# must never, every repo
# --------------------------------------------------------------------------

def test_the_regulators_own_powers_never_appear(scored):
    """No founder answer can make the Competent Authority's licensing or complaints apply."""
    assert not everything(scored) & set(AUTHORITY_CHUNKS)


def test_a_public_entity_article_appears_only_if_the_founder_is_one(scored):
    found = everything(scored) & set(PUBLIC_ENTITY_CHUNKS)
    if basis_of(scored) == "public_entity":
        return                                     # then they are in scope, and may appear
    assert not found, f"{scored['repo']['path']}: {sorted(found)}"


def test_the_glossary_is_never_an_answer(scored):
    assert not [key for key in everything(scored) if key[:2] == ("LAW", GLOSSARY)]


def test_every_match_resolves_to_a_point_and_every_pointer_lands(scored):
    from rag.pointers import unresolved

    refs = {point["finding_ref"] for point in scored["legal_points"]}
    assert {m["finding_ref"] for m in scored["legal_matches"]} <= refs
    for point in scored["legal_points"]:
        assert not unresolved(scored, point["evidence"]), point["finding_ref"]


# --------------------------------------------------------------------------
# must never, clean_shop: the false-alarm fixture
# --------------------------------------------------------------------------

def test_clean_shop_never_reaches_the_transfer_regulation_or_law_29():
    """Its regions are all me-central2, in the Kingdom. C5: a false alarm here is a failure."""
    state = load("clean_shop")
    found = {key for key in everything(state) if key[0] == "TRANSFER" or key[:2] == ("LAW", 29)}

    assert not found, sorted(found)


# --------------------------------------------------------------------------
# must have
# --------------------------------------------------------------------------

@pytest.mark.parametrize("repo, finding_ref, wanted", [
    ("broken_shop", "no consent mechanism found", ("LAW", 5)),
    ("broken_shop", "mixpanel at requirements.txt:4", ("TRANSFER", None)),
    ("broken_shop", "AWS_REGION=eu-west-1 at .env.example:5", ("TRANSFER", None)),
    ("broken_shop", "DATABASE_URL=postgresql://[REDACTED]@broken-shop-db.cx7kq2m9p4ab.eu-west-1."
                    "rds.amazonaws.com:5432/shop at .env.example:4", ("TRANSFER", None)),
    ("broken_shop", 's3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", '
                    '"eu-west-1"), aws_access_key_id="[REDACTED]", '
                    'aws_secret_access_key="[REDACTED]") at app/routes.py:15', ("TRANSFER", None)),
    ("flask_o_shop", "stripe at Pipfile:22", ("TRANSFER", None)),
    ("flask_o_shop", "stripe at requirements.txt:34", ("TRANSFER", None)),
])
def test_a_point_that_must_reach_an_instrument_does(repo, finding_ref, wanted):
    """A missing article cannot be recovered downstream, so these are asserted rather than scored."""
    delivered = for_point(load(repo), finding_ref)
    assert delivered, f"{finding_ref} delivered nothing"

    doc, article = wanted
    if article is None:
        assert any(key[0] == doc for key in delivered), f"{finding_ref}: no {doc} article"
    else:
        assert (doc, article) in delivered, f"{finding_ref}: no {doc} {article}"


# --------------------------------------------------------------------------
# must have: the curated legal-basis point
# --------------------------------------------------------------------------

def test_every_repo_carries_exactly_one_curated_point(scored):
    curated = [point for point in scored["legal_points"] if point["query_builder"] == "curated"]
    basis = basis_of(scored)

    if basis is None:
        assert not curated, "no answer, so no curated point: it guesses no ground"
        return
    assert len(curated) == 1
    assert curated[0]["finding_ref"] == f"legal basis answered: {basis}"
    assert curated[0]["queries"] == [], "it searched for nothing"


def test_the_curated_point_carries_the_mapped_articles_and_no_score(scored):
    basis = basis_of(scored)
    if basis is None:
        pytest.skip("no legal_basis answer in this repo")
    ref = f"legal basis answered: {basis}"
    matches = [m for m in scored["legal_matches"] if m["finding_ref"] == ref]

    delivered = [(m["citation"]["doc"], m["citation"]["article"], m["citation"]["paragraph"])
                 for m in matches]
    assert delivered == list(LEGAL_BASIS_ARTICLES[basis]), basis
    for match in matches:
        assert match["relevance_score"] is None, "nothing ranked it, so it has no score"
        assert match["found_by"] == ["curated"]
        assert match["text"], "the words, not just the citation"


def test_the_curated_point_cites_the_answer_it_rests_on(scored):
    basis = basis_of(scored)
    if basis is None:
        pytest.skip("no legal_basis answer in this repo")
    [point] = [p for p in scored["legal_points"] if p["query_builder"] == "curated"]

    [pointer] = point["evidence"]
    assert pointer["key"] == "answers" and pointer["part_id"] == "legal_basis"
    assert scored["answers"][pointer["index"]]["question_id"] == "processing_basics"


def test_the_mapping_covers_every_answer_a_founder_can_give():
    """A value Agent 2 offers with no article behind it would silently produce no curated point."""
    offered = {"consent", "contract_or_law", "users_interest", "legitimate_interest",
               "public_entity", "none_apply", "not_sure"}

    assert set(LEGAL_BASIS_ARTICLES) == offered
