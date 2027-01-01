# Query builders (2026-09-20)

- Embedding model: `kanon-2-embedder`, document text `title`, the same for every way, so only the query text differs.
- 48 verified eval findings (34 dev, 14 test), scored at article level by rag/evaluation.py.
- Several queries are searched one by one and merged the way rag/retrieval.py merges them (best article per query in turn, up to k=5).
- `+refs` adds the CROSS_REFS partners of the top k, as the deployed pipeline returns them.

| way | split | queries per finding | recall@5 | found@5 | recall@5 +refs | found@5 +refs | precision@5 | mrr | seconds | cost_usd | fell back |
|---|---|---|---|---|---|---|---|---|---|---|---|
| finding | dev | 1.000 | 0.624 | 61/103 | 0.742 | 73/103 | 0.359 | 0.728 | 0.000 | 0.000 | 0 |
| finding | test | 1.000 | 0.643 | 24/38 | 0.696 | 27/38 | 0.343 | 0.805 | 0.000 | 0.000 | 0 |
| finding+rewrite | dev | 1.000 | 0.776 | 76/103 | 0.942 | 94/103 | 0.447 | 0.861 | 0.000 | 0.000 | 0 |
| finding+rewrite | test | 1.000 | 0.744 | 28/38 | 0.857 | 33/38 | 0.400 | 0.821 | 0.000 | 0.000 | 0 |
| llm:deepseek/deepseek-v4-flash | dev | 2.620 | 0.756 | 74/103 | 0.871 | 87/103 | 0.435 | 0.846 | 0.100 | 0.000 | 0 |
| llm:deepseek/deepseek-v4-flash | test | 2.140 | 0.679 | 26/38 | 0.750 | 30/38 | 0.371 | 0.768 | 0.100 | 0.000 | 0 |
| llm:openai/gpt-5.4-mini | dev | 2.880 | 0.744 | 70/103 | 0.890 | 86/103 | 0.412 | 0.883 | 0.100 | 0.000 | 0 |
| llm:openai/gpt-5.4-mini | test | 2.860 | 0.839 | 32/38 | 0.893 | 35/38 | 0.457 | 0.862 | 0.100 | 0.000 | 0 |
| llm:openai/gpt-5-nano | dev | 1.760 | 0.689 | 66/103 | 0.838 | 83/103 | 0.388 | 0.761 | 401.100 | 0.028 | 0 |
| llm:openai/gpt-5-nano | test | 1.790 | 0.750 | 28/38 | 0.786 | 30/38 | 0.400 | 0.802 | 401.100 | 0.028 | 0 |
| llm:mistralai/mistral-nemo | dev | 2.210 | 0.626 | 59/103 | 0.765 | 75/103 | 0.347 | 0.656 | 0.100 | 0.000 | 0 |
| llm:mistralai/mistral-nemo | test | 2.360 | 0.536 | 21/38 | 0.696 | 28/38 | 0.300 | 0.595 | 0.100 | 0.000 | 0 |
