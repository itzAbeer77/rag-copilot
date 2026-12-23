# CloudSync Support Knowledge Copilot

A support knowledge assistant that answers questions using internal documentation, retrieves evidence from multiple sources, generates grounded answers with citations, and verifies whether every citation actually supports the claim it's attached to.

**→ [Read the full case study](CASE_STUDY.md)** for architecture details, measured results (92.5% retrieval recall, real bugs found and fixed with evidence), and what I'd improve next.

## Assistant Contract

Given a support question, the assistant returns an answer grounded in the CloudSync docs, cites which chunks it used to generate that answer, provides a confidence score, and explicitly states when it cannot find a relevant answer in the docs rather than guessing.

## Tech Stack

| Component | Tool |
|---|---|
| Language | Python 3.11+ |
| Embeddings | Gemini `gemini-embedding-001` (free tier via Google AI Studio) |
| Vector Store | ChromaDB |
| Sparse Search | BM25 (`rank_bm25`) |
| LLM (generation, reranking, verification) | Gemini `gemini-2.5-flash` |
| Evals | Custom eval harness (`eval.py`): retrieval recall, refusal behavior, citation support |
| UI | Streamlit |
| Containerization | Dockerfile + Compose written, not yet built or tested |

## Project Structure

```
├── docs/                 # support document corpus (see docs/README.md for design notes)
├── app/
│   ├── models.py          # Pydantic metadata schema (DocMetadata, ChunkMetadata, Chunk)
│   ├── loaders.py         # YAML front-matter loader, validated against DocMetadata
│   ├── chunking.py        # heading_based_chunks() and fixed_size_chunks()
│   ├── indexing.py        # Gemini embeddings -> ChromaDB, plus BM25 index
│   ├── retrieval.py       # dense + sparse retrieval, RRF fusion (Phase 3)
│   ├── reranking.py       # LLM-based reranking pass (Phase 3)
│   ├── generation.py      # grounded answer generation with inline citations (Phase 4)
│   ├── verification.py    # citation verification against cited chunk text (Phase 4)
│   ├── confidence.py      # confidence scoring, explicit weighted formula (Phase 4)
│   ├── pipeline.py        # answer_question() — full retrieve->rerank->generate->verify->confidence (Phase 4)
│   └── llm_utils.py       # retry handling for transient API errors (Phase 4)
├── evals/
│   ├── golden_qa.jsonl    # hand-written eval question set (Phase 5)
│   └── reports/           # generated eval reports + crash-safe checkpoints (gitignored except final report)
├── ingest.py              # CLI: python ingest.py --source docs --rebuild
├── eval.py                # CLI: python eval.py --mode retrieval | full (Phase 5)
├── dashboard.py           # Streamlit dashboard (Phase 5)
├── known-limitations.md   # ongoing log of tradeoffs, real bugs found and fixed, open questions
├── CASE_STUDY.md          # Phase 6: architecture, measured results, bugs found and fixed
├── DEMO_SCRIPT.md         # Phase 6: shot list for a recorded walkthrough (not yet recorded)
├── requirements.txt
├── Dockerfile
└── docker-compose.yml
```

## Build Progress

- [x] **Phase 1** — Corpus, assistant contract, metadata schema
- [x] **Phase 2** — Ingestion & chunking: YAML loader, heading-based + fixed-size chunkers, Gemini embeddings into ChromaDB, BM25 sparse index, `ingest.py` CLI tying it all together
- [x] **Phase 3** — Hybrid retrieval: dense (Gemini embeddings + ChromaDB) + sparse (BM25) retrieval, fused with Reciprocal Rank Fusion, then reranked with an LLM-based reranker. Verified on real queries: reranking correctly dropped an irrelevant SYNC-409 result that RRF had ranked #3 for a login-related query.
- [x] **Phase 4** — Grounded generation, citation verification, and confidence scoring, tied together in `pipeline.py`. Verified on real queries: correctly surfaced a genuine contradiction between two docs (manual vs auto-resolve for SYNC-409) instead of silently picking one, and correctly refused to answer a deliberate no-answer gap ("SSO with Okta") with `confidence: null` rather than guessing.
- [x] **Phase 5** — 25-question golden eval set (simple lookups, multi-doc, deliberate contradictions, no-answer gaps), separate cheap retrieval-only eval and expensive full-pipeline eval modes, and a Streamlit dashboard with a dense-vs-hybrid toggle. Verified: 92.5% mean retrieval recall on the golden set, with a fully isolated real failure case (a chunk ranked #2 by dense alone got demoted to #13 by RRF fusion) and a real precision counterexample (dense-only beat hybrid on a query hybrid added BM25 noise to).
- [x] **Phase 6** — Written case study (`CASE_STUDY.md`) covering architecture, measured results, and real bugs found and fixed with evidence. A recorded walkthrough (`DEMO_SCRIPT.md` has the shot list ready) is optional polish, not yet recorded.

## Corpus

13 documents across 6 categories (troubleshooting, faq, api, release-notes, onboarding, policy) for a fictional product, CloudSync. The corpus includes deliberate overlaps and contradictions between documents to stress-test retrieval and citation verification. See `docs/README.md` for the full design rationale.

## Running the pipeline

**Ingest the corpus:**
```bash
python ingest.py --source docs --rebuild
```
Loads all docs, chunks them (heading-based by default; pass `--strategy fixed_size` or `--strategy both`), embeds them via Gemini, and builds both a ChromaDB vector index and a BM25 sparse index, keyed on identical `chunk_id`s so Phase 3's fusion step can join them directly.

**Ask a question:**
```python
from app.pipeline import answer_question
result = answer_question("How do I resolve a SYNC-409 conflict?")
print(result["answer"])
print(result["confidence"])
```
Or run `python -m app.pipeline` for a built-in example against two test queries.

Requires a `GEMINI_API_KEY` in a `.env` file at the project root (free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey)). Without it, the pipeline falls back to non-semantic placeholder embeddings and answers for pipeline testing only, real retrieval and answer quality require a real key. Note: Gemini's free tier has both per-minute and per-day request limits, see `known-limitations.md` for details and workarounds.

## Known Limitations

See ([known-limitations.md](https://github.com/Abhigyanv23/rag-copilot/blob/main/known-limitations.md)) for an ongoing, honest list of tradeoffs, bugs found and fixed, and open questions across every phase, kept updated as the build progresses.