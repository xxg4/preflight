# Embedding benchmark (2026-09-20)

- Chunks: 241 (LAW 108, IR 117, TRANSFER 16); Article 1 is never embedded.
- Embedded text: `{title}\n{text}`, identical for every model (LAW articles have no title, so LAW chunks are the text alone).
- Eval items: 48 (34 dev, 14 test) from `tests/eval_set.json`.
- Scored at article level: paragraphs of the same article count once, at their best rank. recall@k = expected articles in the top k / expected articles; precision@k = expected articles in the top k / k; found@5 = expected articles in the top 5, summed over the queries; MRR = 1 / rank of the first expected article over the whole ranking (no cutoff).
- Token counts of API models are estimated at about 4 characters per token until the API reports its own count (marked est.); the check for chunks longer than a model's limit uses the same estimate.
- Precision is capped by the number of expected articles: a query with one expected article reaches at most precision@5 = 0.2. The best possible precision@5 here is 0.543 on test and 0.600 on dev, so compare precision between models, not against 1.0.
- The model comparison uses dense retrieval alone; later sections add query rewriting, the document text, BM25 / hybrid search and rerankers for the default model.

## Test split (14 queries), sorted by recall@5

| model | recall@3 | recall@5 | recall@10 | precision@3 | precision@5 | precision@10 | hit@1 | hit@3 | hit@5 | MRR | found@5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| kanon-2-embedder | 0.607 | 0.643 | 0.786 | 0.524 | 0.343 | 0.214 | 0.786 | 0.786 | 0.786 | 0.805 | 24/38 |

## Dev split (34 queries), sorted by recall@5

| model | recall@3 | recall@5 | recall@10 | precision@3 | precision@5 | precision@10 | hit@1 | hit@3 | hit@5 | MRR | found@5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| kanon-2-embedder | 0.508 | 0.624 | 0.804 | 0.461 | 0.359 | 0.241 | 0.618 | 0.824 | 0.912 | 0.728 | 61/103 |

## Scores per document (all queries): recall@5 / hit@5 / MRR

Only the expected articles of that document count, so a model that finds one document well and misses another shows up here. Each column covers the queries that expect at least one article of that document.

| model | LAW (46 queries) | IR (41 queries) | TRANSFER (7 queries) |
|---|---:|---:|---:|
| kanon-2-embedder | 0.52 / 0.59 / 0.41 | 0.68 / 0.76 / 0.60 | 0.55 / 0.86 / 0.61 |

## Cost and speed

| model | provider | dimension | corpus embedding | query latency | index size | corpus tokens | est. cost per corpus | chunks cut off |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| kanon-2-embedder | isaacus | 1792 | 18.5s (cached) | 1376 ms | 1687 KB | 18,370 | $0.0064 | 0 |

## Recommendation

Best on test recall@5: **kanon-2-embedder** (recall@5 0.643, found 24 of 38 expected articles in the top 5 over 14 queries).
Only this model could be scored, so there is nothing to compare it with yet.

## Cross-reference expansion

Each of the top k search results is followed by its CROSS_REFS partners (one hop, rag/cross_refs.py), the way rag/retrieval.py returns them. Recall and hit count the partners; precision divides by the articles actually returned (returned@5 is their average number).

| model | split | recall@5 | + cross_refs | found@5 | + cross_refs | precision@5 | + cross_refs | returned@5 | MRR | + cross_refs |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| kanon-2-embedder | test | 0.643 | **0.696** | 24/38 | **27/38** | 0.343 | 0.255 | 8.3 | 0.805 | 0.797 |
| kanon-2-embedder | dev | 0.624 | **0.742** | 61/103 | **73/103** | 0.359 | 0.259 | 8.9 | 0.728 | 0.725 |

## Confidence scores

Every retrieved article gets a confidence: the estimated chance that it is relevant, from its best paragraph's cosine similarity and its gap to the query's best article (rag/confidence.py). It is fitted on the dev split and checked here on the test split (top 20 articles per query). A lower Brier score is better; 'no skill' is the score of always guessing the average.

| model | Brier (test) | no skill | better than no skill by |
|---|---:|---:|---:|
| kanon-2-embedder | 0.0745 | 0.1067 | 30% |

How well the confidence of kanon-2-embedder [finding+rewrite] (the model and query mode retrieval uses) matches reality on test (Brier 0.0695): in each band, the share of articles that were really expected should be close to the mean confidence.

| confidence band | articles | mean confidence | share really expected |
|---|---:|---:|---:|
| 0.0-0.1 | 196 | 0.03 | 0.04 |
| 0.1-0.3 | 44 | 0.17 | 0.16 |
| 0.3-0.5 | 18 | 0.38 | 0.28 |
| 0.5-0.7 | 12 | 0.59 | 0.67 |
| 0.7-1.0 | 10 | 0.87 | 0.90 |

## Query rewriting (kanon-2-embedder, rewrites by openai/gpt-5.4-mini)

Before embedding, an LLM restates each finding in the documents' defined terms (rag/query_rewrite.py). Modes: `finding` = as written; `rewrite` = the restatement only; `finding+rewrite` = both in one text; `fused` = both embedded, vectors averaged. The mode is chosen on dev inside the deployed pipeline (+ cross_refs): the best one, unless a mode that adds less (no LLM call, fewer embeddings) is within 2 correct answers of it. Test is the check.
Rewriting costs about $0.0006 and 1.0s per finding (median).

| query mode | split | recall@5 | + cross_refs | found@5 | + cross_refs | precision@5 | MRR | confidence Brier (test) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `finding` | test | 0.643 | 0.696 | 24/38 | 27/38 | 0.343 | 0.805 | 0.0745 |
| `finding` | dev | 0.624 | 0.742 | 61/103 | 73/103 | 0.359 | 0.728 |  |
| `rewrite` | test | 0.851 | 0.929 | 30/38 | 34/38 | 0.429 | 0.851 | 0.0689 |
| `rewrite` | dev | 0.773 | 0.907 | 76/103 | 91/103 | 0.447 | 0.849 |  |
| `finding+rewrite` | test | 0.744 | 0.857 | 28/38 | 33/38 | 0.400 | 0.821 | 0.0695 |
| `finding+rewrite` **(chosen on dev)** (current QUERY_MODE) | dev | 0.776 | 0.942 | 76/103 | 94/103 | 0.447 | 0.861 |  |
| `fused` | test | 0.839 | 0.929 | 30/38 | 34/38 | 0.429 | 0.824 | 0.0682 |
| `fused` | dev | 0.762 | 0.894 | 75/103 | 89/103 | 0.441 | 0.815 |  |

Examples (dev):

- **Q01** finding: The registration endpoint POST /api/v1/users requires the user's national ID number and stores it in the users.national_id column. No consent is requested or recorded before the ID is collected.
  - rewrite: Collection and Processing of Personal Data, including the National ID number, through the registration endpoint are carried out without obtaining or recording Explicit Consent from the Data Subject before Collection.  
The Personal Data is stored in the users.national_id column, constituting Processing and retention of Personal Data by the Controller.
- **Q02** finding: KYC onboarding asks customers to upload a photo of their national ID card or Iqama. The images are stored in an S3 bucket and kept indefinitely after the identity check is finished.
  - rewrite: The organisation collects Personal Data from Data Subjects by requiring them to upload images of their national ID card or Iqama for KYC onboarding.  
The images are stored in an S3 bucket and retained indefinitely after the identity check is completed, which is Retention and Processing of Personal Data beyond the purpose of the Collection.  
If the ID card or Iqama contains Sensitive Data, the Collection and Processing of that Sensitive Data are also implicated.
- **Q04** finding: The mobile app embeds a third-party analytics SDK that sends device IDs, user IDs and in-app events to the vendor's servers in the United States.
  - rewrite: The mobile app discloses and transfers Personal Data, including device IDs, user IDs, and in-app events, to a Processor outside the Kingdom, namely the vendor’s servers in the United States.  
The disclosed Personal Data is processed by a third party on the Controller’s behalf through an embedded analytics SDK.

## Document text (kanon-2-embedder, query mode `finding+rewrite`)

What is embedded for each chunk (the stored text never changes): `title` = title + text (LAW has no titles); `header` = document and article number, then the title; `header+paragraph` = also the paragraph number; `header+related` = for untitled articles (LAW), the titles of their CROSS_REFS partners. Chosen on dev inside the deployed pipeline (+ cross_refs): the best one, unless a simpler text is within 2 correct answers of it. Test is the check.

| document text | split | recall@5 | + cross_refs | found@5 | + cross_refs | precision@5 | MRR | LAW recall@5 | confidence Brier (test) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `title` | test | 0.744 | 0.857 | 28/38 | 33/38 | 0.400 | 0.821 | 0.692 | 0.0695 |
| `title` (current DOCUMENT_TEXT) | dev | 0.776 | 0.942 | 76/103 | 94/103 | 0.447 | 0.861 | 0.621 |  |
| `header` | test | 0.762 | 0.857 | 29/38 | 33/38 | 0.414 | 0.821 | 0.615 | 0.0666 |
| `header` **(chosen on dev)** | dev | 0.805 | 0.967 | 79/103 | 97/103 | 0.465 | 0.903 | 0.606 |  |
| `header+paragraph` | test | 0.762 | 0.857 | 29/38 | 33/38 | 0.414 | 0.836 | 0.615 | 0.0676 |
| `header+paragraph` | dev | 0.805 | 0.957 | 79/103 | 96/103 | 0.465 | 0.900 | 0.606 |  |
| `header+related` | test | 0.839 | 0.857 | 32/38 | 33/38 | 0.457 | 0.821 | 0.808 | 0.0684 |
| `header+related` | dev | 0.846 | 0.967 | 84/103 | 97/103 | 0.494 | 0.919 | 0.758 |  |

## Where the models disagree most

Needs at least two models with results.
