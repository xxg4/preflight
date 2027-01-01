"""Turn a finding into the search queries that look for the articles it raises.

    build_queries(finding) -> [str]     1 to 3 queries, best first

Two builders sit behind that one call, chosen by USE_LLM_QUERY_REWRITE in rag/config.py, which is
True, or by the environment variable of the same name, which wins whenever it is not empty
(use_llm, below):

- OpenAIQueryBuilder is the default. It asks a model
  (QUERY_BUILDER_LLM in rag/config.py) to describe the evidence and the founder's answers in legal
  language. It must answer with {"queries": [...]}, it may not guess article numbers, and its
  answers are cached in embeddings/finding_queries.json. On any API error, a malformed reply, or a
  reply with no usable query, it falls back to the templates for that point alone, which the point
  records as query_builder "rules".
- RuleBasedQueryBuilder writes each query from a template for the finding's topics, with no API
  call and no network. It is that per-point fallback, and the whole of the switched-off mode.

Retrieval never imports an API client: it calls build_queries() and searches with what comes back.
No query names an article: which article applies is what the search decides.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

from rag.config import (
    CHAT_PROVIDERS,
    EMBEDDINGS_DIR,
    MAX_QUERIES_PER_FINDING,
    QUERY_BUILDER_LLM,
    QUERY_BUILDER_MAX_TOKENS,
    QUERY_BUILDER_PRICE_PER_MILLION,
    QUERY_BUILDER_PROVIDER,
    USE_LLM_QUERY_REWRITE,
)
from rag.embeddings import EmbeddingError, ModelUnavailable, load_env, post_json
from rag.findings import Finding, shown_evidence

CACHE_PATH = EMBEDDINGS_DIR / "finding_queries.json"


def endpoint(provider: str = QUERY_BUILDER_PROVIDER) -> tuple[str, str]:
    """(chat url, name of the .env variable holding the key) for a provider in CHAT_PROVIDERS.

    OpenAI and OpenRouter take the same request and return the same shape, so one client serves
    both; only the address, the key, the model id and the name of the reply cap differ.
    """
    if provider not in CHAT_PROVIDERS:
        raise ValueError(f"unknown chat provider {provider!r}; registered: {sorted(CHAT_PROVIDERS)}")
    return CHAT_PROVIDERS[provider]["url"], CHAT_PROVIDERS[provider]["key_env"]


def check_model(model: str, provider: str) -> None:
    """Refuse a model id that belongs to a different provider, instead of calling and getting 400.

    OpenAI's own ids never contain a slash; OpenRouter's always name the vendor first.
    """
    if provider == "openai" and "/" in model:
        raise ValueError(f"{model!r} is an OpenRouter id; with provider 'openai' use "
                         f"{model.split('/')[-1]!r}, or set the provider to 'openrouter'")
    if provider == "openrouter" and "/" not in model:
        raise ValueError(f"{model!r} has no vendor prefix; OpenRouter needs one, such as "
                         f"'openai/{model}'")


def cap_field(provider: str) -> str:
    """The request field that limits the reply's length for this provider."""
    return CHAT_PROVIDERS[provider].get("cap", "max_tokens")


# One query per topic, in the documents' own vocabulary. A topic with no template here falls back
# to DEFAULT_QUERY, so an unknown category from a future agent still searches for something.
TEMPLATES: dict[str, str] = {
    # Agent 1's sensitive_identifier is a national ID or Iqama number, not the Law's Sensitive Data:
    # Article 1's list has never contained identifiers, before or after Royal Decree M/148.
    # Asking for "sensitive personal data" reached LAW 26,
    # marketing, which only excepts Sensitive Data, and IR 26, health.
    # Measured over the index, this wording's top five are IR 31 and LAW 28 on copying
    # official documents that identify a person, and LAW 11(3), LAW 10(6) and LAW 10(5) on keeping
    # identifying content to the minimum necessary. Health first appears sixth, below what is kept.
    "sensitive_identifier": "official identity documents and identity numbers that identify a person, "
                            "collected and kept only as far as necessary",
    "cross_border": "transfer of personal data outside the Kingdom risk assessment",
    "retention_period": "retention period and destruction of personal data no longer necessary",
    # "no consent mechanism found" means consent was never asked for, which is LAW 5 and IR 11, not
    # IR 12. Ending the query with "and withdrawal" made four of the top five about withdrawing
    # consent, so the articles that require it never surfaced. Measured over the index, this
    # wording's top three are IR 11(2), IR 11(1) and LAW 5(1).
    "consent": "the controller shall obtain the data subject's consent to process their personal "
               "data, how it is given and when it must be explicit",
    # LAW 6(2), "pursuant to another law or in implementation of a previous agreement to which the
    # Data Subject is a party", is the contract_or_law ground Agent 2 offers and broken_shop's
    # founder chose. A query that doesn't name the grounds reaches Article 6's lead-in at best;
    # naming the grounds themselves puts 6(2) second.
    "legal_basis": "processing personal data without consent because another law requires it or to "
                   "perform an agreement the data subject is party to",
    "legitimate_interest": "processing personal data for the legitimate interest of the controller",
    "purpose_of_processing": "purpose of collecting personal data specified and not further processed",
    "security": "organisational and technical measures to protect personal data and prevent breaches",
    "analytics": "disclosure of personal data to a third party for analytics purposes",
    "cloud_storage": "processor storing personal data on behalf of the controller contract",
    "third_party": "processor acting on behalf of the controller obligations and contract",
    "collection_endpoint": "collecting personal data directly from the data subject privacy notice",
    "identifier": "collecting and processing personal data of data subjects lawful basis",
    "personal_data": "collecting and processing personal data of data subjects lawful basis",
    "storage": "storing personal data and the controller's obligations",
}
DEFAULT_QUERY = "obligations of the controller when processing personal data"

# Which topics matter most when a finding raises more than MAX_QUERIES_PER_FINDING of them.
# Topics that name a specific legal duty come before the ones that only say data is being handled.
TOPIC_PRIORITY = (
    "cross_border", "sensitive_identifier", "consent", "legal_basis", "retention_period",
    "purpose_of_processing", "legitimate_interest", "security", "analytics", "cloud_storage",
    "third_party", "collection_endpoint", "identifier", "personal_data", "storage",
)

# An article number in a query would decide the answer before the search runs.
ARTICLE = re.compile(r"\barticles?\s*\(?\s*\d", re.IGNORECASE)


def as_finding(finding: Finding | dict) -> Finding:
    return finding if isinstance(finding, Finding) else Finding.from_dict(finding)


def order_topics(topics: list[str]) -> list[str]:
    """The finding's topics, most specific legal duty first, unknown topics last in their order."""
    known = [t for t in TOPIC_PRIORITY if t in topics]
    return known + [t for t in topics if t not in TOPIC_PRIORITY]


def trim(queries: list[str], limit: int = MAX_QUERIES_PER_FINDING) -> list[str]:
    """At most limit queries, in order, without repeats or blanks."""
    seen: list[str] = []
    for query in queries:
        text = " ".join(str(query).split())
        if text and text not in seen:
            seen.append(text)
    return seen[:limit]


class QueryBuilder:
    """One finding in, its search queries out."""

    name = "builder"
    reports_as = "builder"          # what the saved record calls this builder

    def build(self, finding: Finding | dict) -> list[str]:
        raise NotImplementedError

    def build_reporting(self, finding: Finding | dict) -> tuple[list[str], str]:
        """The queries, and which builder actually wrote them for THIS point.

        A run-wide answer is a lie the moment one point falls back: the LLM builder drops to the
        templates per finding, on any API error, empty answer or malformed reply, and a template
        query reaches different articles from a written one. The saved record says which was used
        for each point, so a citation can be read against the query that found it.
        """
        return self.build(finding), self.reports_as


class RuleBasedQueryBuilder(QueryBuilder):
    """Templates, one per topic. No API key, no network, same answer every time."""

    name = "rules"
    reports_as = "rules"

    def build(self, finding: Finding | dict) -> list[str]:
        finding = as_finding(finding)
        queries = [TEMPLATES[topic] for topic in order_topics(finding.topics) if topic in TEMPLATES]
        return trim(queries or [DEFAULT_QUERY])


class OpenAIQueryBuilder(QueryBuilder):
    """A model reads the evidence and the answers and writes the queries. Falls back to the rules."""

    name = "llm"
    reports_as = "openai"

    def __init__(self, model: str = QUERY_BUILDER_LLM, cache_path: Path | None = None,
                 fallback: QueryBuilder | None = None, provider: str = QUERY_BUILDER_PROVIDER,
                 price: tuple[float, float] = QUERY_BUILDER_PRICE_PER_MILLION,
                 max_tokens: int = QUERY_BUILDER_MAX_TOKENS):
        self.model = model
        self.max_tokens = max_tokens
        self.provider = provider
        check_model(model, provider)
        self.url, self.key_env = endpoint(provider)
        self.price = price
        # Read CACHE_PATH now, not when this function was defined, so a test that points the
        # module's cache elsewhere cannot write its fake answers into the real one.
        self.cache_path = Path(cache_path if cache_path is not None else CACHE_PATH)
        self.fallback = fallback or RuleBasedQueryBuilder()

    # -- the prompt ---------------------------------------------------------
    def system_prompt(self) -> str:
        return (
            "You prepare search queries for three Saudi legal texts: the Personal Data Protection Law, "
            "its Implementing Regulation, and the Regulation on Personal Data Transfer outside the "
            "Kingdom.\n"
            "You are given one finding about a software system: what a code scan saw, and what the "
            "people who run the system answered when asked.\n"
            "Rules:\n"
            "- Describe the data practice in the language of those texts (Controller, Processor, Data "
            "Subject, Personal Data, Sensitive Data, Consent, Disclosure, Transfer outside the Kingdom, "
            "Destruction), so that a semantic search finds the articles that apply.\n"
            "- Write between 1 and 3 queries. Each is one line, a description of the practice and the "
            "duty it touches, not a question and not a sentence about code.\n"
            "- Use only what the finding says. Do not add facts and do not guess the ones it lacks.\n"
            "- Do not name a Transfer outside the Kingdom unless the finding says the data leaves it. "
            "A region placed inside the Kingdom is not a transfer, and neither is one nobody could "
            "place.\n"
            "- Never name or guess an article number.\n"
            "- Answer with JSON only, in the form {\"queries\": [\"...\"]}."
        )

    def user_prompt(self, finding: Finding) -> str:
        lines = [f"finding_ref: {finding.finding_ref}", f"kind: {finding.kind}",
                 f"topics: {', '.join(finding.topics) or 'none'}"]
        for evidence in finding.code_evidence:
            lines.append("code evidence: "
                         + json.dumps(shown_evidence(finding, evidence), ensure_ascii=False))
        for answer in finding.answers:
            lines.append(f"question: {answer.get('question', '')}")
            lines.append(f"answer: {answer.get('answer', '')}")
        return "\n".join(lines)

    # -- the cache ----------------------------------------------------------
    def key(self, finding: Finding) -> str:
        """The cache key is what was actually sent, so a change in either prompt regenerates."""
        return hashlib.sha256(json.dumps(
            [self.url, self.model, self.system_prompt(), self.user_prompt(finding),
             finding.canonical()]).encode("utf-8")).hexdigest()

    def _stored(self) -> dict:
        return json.loads(self.cache_path.read_text(encoding="utf-8")) if self.cache_path.is_file() else {}

    def cached(self, finding: Finding | dict) -> list[str] | None:
        entry = self._stored().get(self.key(as_finding(finding)))
        return list(entry["queries"]) if entry else None

    def _save(self, finding: Finding, queries: list[str], seconds: float, usage: dict) -> None:
        price_in, price_out = self.price
        stored = self._stored()
        stored[self.key(finding)] = {
            "finding_ref": finding.finding_ref, "queries": queries, "llm": self.model,
            "provider": self.provider,
            "seconds": round(seconds, 3),
            "cost_usd": round(usage["cost"], 6) if usage.get("cost") is not None else
                        round((usage.get("prompt_tokens", 0) * price_in
                               + usage.get("completion_tokens", 0) * price_out) / 1_000_000, 6),
            "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(stored, ensure_ascii=False, indent=2), encoding="utf-8")

    # -- the call -----------------------------------------------------------
    def build(self, finding: Finding | dict) -> list[str]:
        return self.build_reporting(finding)[0]

    def build_reporting(self, finding: Finding | dict) -> tuple[list[str], str]:
        finding = as_finding(finding)
        ready = self.cached(finding)
        if ready:
            return ready, self.reports_as
        try:
            queries, seconds, usage = self._ask(finding)
        except (ModelUnavailable, EmbeddingError, KeyError, IndexError, TypeError, ValueError) as error:
            warnings.warn(f"{self.model} could not write queries for {finding.finding_ref!r} "
                          f"({str(error).splitlines()[0][:120]}); using the rules instead", stacklevel=2)
            return self.fallback.build(finding), self.fallback.reports_as
        if not queries:
            warnings.warn(f"{self.model} returned no usable query for {finding.finding_ref!r} "
                          "(empty, or every query named an article); using the rules instead", stacklevel=2)
            return self.fallback.build(finding), self.fallback.reports_as
        self._save(finding, queries, seconds, usage)
        return queries, self.reports_as

    def _ask(self, finding: Finding) -> tuple[list[str], float, dict]:
        load_env()
        key = os.environ.get(self.key_env, "").strip()
        if not key:
            raise ModelUnavailable(f"{self.key_env} is not set in .env (needed by {self.provider})")
        start = time.perf_counter()
        body = {"model": self.model, cap_field(self.provider): self.max_tokens, "messages": [
            {"role": "system", "content": self.system_prompt()},
            {"role": "user", "content": self.user_prompt(finding)},
        ], **CHAT_PROVIDERS[self.provider].get("extra", {})}
        data = post_json(self.url, body, key)
        seconds = time.perf_counter() - start
        choice = data["choices"][0]
        text = (choice["message"].get("content") or "").strip()
        if not text:
            raise EmbeddingError(f"{self.model} answered with no text "
                                 f"(finish_reason {choice.get('finish_reason')}); the cap of "
                                 f"{self.max_tokens} tokens may have been spent on reasoning")
        return parse_queries(text), seconds, data.get("usage", {})


def parse_queries(text: str) -> list[str]:
    """The queries in a model's reply: JSON {"queries": [...]}, fenced or not. Article numbers drop out."""
    block = text.strip()
    if "{" in block:
        block = block[block.index("{"): block.rindex("}") + 1]
    data = json.loads(block)
    queries = data["queries"] if isinstance(data, dict) else data
    if isinstance(queries, str):
        queries = [queries]
    kept = [q for q in queries if isinstance(q, str) and not ARTICLE.search(q)]
    dropped = len(list(queries)) - len(kept)
    if dropped:
        warnings.warn(f"{dropped} query/queries named an article number and were dropped", stacklevel=2)
    return trim(kept)


# --------------------------------------------------------------------------
# Choosing a builder
# --------------------------------------------------------------------------

TRUE = {"1", "true", "yes", "on"}


def use_llm() -> bool:
    """Is the LLM builder switched on? The environment variable wins over rag/config.py."""
    load_env()
    setting = os.environ.get("USE_LLM_QUERY_REWRITE")
    if setting is not None and setting.strip():
        return setting.strip().lower() in TRUE
    return bool(USE_LLM_QUERY_REWRITE)


_BUILDERS: dict[bool, QueryBuilder] = {}


def get_builder(llm: bool | None = None) -> QueryBuilder:
    """The builder the settings ask for, made once per run."""
    llm = use_llm() if llm is None else llm
    if llm not in _BUILDERS:
        _BUILDERS[llm] = OpenAIQueryBuilder() if llm else RuleBasedQueryBuilder()
    return _BUILDERS[llm]


def build_queries(finding: Finding | dict, builder: QueryBuilder | None = None) -> list[str]:
    """The 1 to 3 search queries for one finding. The only entry point retrieval needs."""
    return (builder or get_builder()).build(finding)


def queries_and_source(finding: Finding | dict,
                       builder: QueryBuilder | None = None) -> tuple[list[str], str]:
    """The same queries, with the builder that actually wrote them for this point."""
    return (builder or get_builder()).build_reporting(finding)


# --------------------------------------------------------------------------
# Command line: the fixtures, in both modes
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    import argparse

    from rag.findings import findings_from_files

    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Print each finding_ref with the queries built for it.")
    parser.add_argument("agent1", nargs="?", default=root / "tests/fixtures/preflight_clean_repo.json",
                        help="the scanning agent's JSON (questions and answers may be inside it)")
    parser.add_argument("agent2", nargs="?", default=None, help="the questions JSON, when it is separate")
    parser.add_argument("--mode", choices=("rules", "llm", "both"), default="both")
    args = parser.parse_args(argv)

    findings = findings_from_files(args.agent1, args.agent2)
    builders = {"rules": RuleBasedQueryBuilder(), "llm": OpenAIQueryBuilder()}
    wanted = list(builders) if args.mode == "both" else [args.mode]
    print(f"{len(findings)} finding(s) from {Path(args.agent1).name}"
          + (f" + {Path(args.agent2).name}" if args.agent2 else ""))
    for finding in findings:
        print(f"\n{finding.finding_ref}")
        print(f"    topics: {', '.join(finding.topics) or 'none'}")
        for mode in wanted:
            for position, query in enumerate(build_queries(finding, builders[mode]), 1):
                print(f"    [{mode}] {position}. {query}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
