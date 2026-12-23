# CloudSync Support Knowledge Copilot: A Case Study in Building (and Breaking, and Fixing) a Production-Style RAG System

## The one-line result

Hybrid retrieval (dense embeddings + BM25, fused with Reciprocal Rank Fusion) achieved **92.5% mean recall** across a 25-question evaluation set spanning simple lookups, multi-document synthesis, deliberate source contradictions, and out-of-corpus questions, with the one isolated failure case fully root-caused down to a specific fusion-arithmetic mechanism, not just a shrug of "sometimes retrieval misses things."

## What this is

A support knowledge assistant for a fictional product (CloudSync, a file-sync app) that answers user questions using only a 13-document internal knowledge base, cites the specific passages it used, scores its own confidence, and explicitly refuses to answer when the knowledge base doesn't cover the question.

**The contract**, written before any code, and held to throughout: *given a support question, return an answer grounded in the docs, cite which chunks were used, provide a confidence score, and explicitly state when no answer can be found rather than guessing.*

## Architecture

```
Query
  │
  ├─► Dense retrieval (Gemini embeddings → ChromaDB, cosine distance set explicitly)
  ├─► Sparse retrieval (BM25, keyword/exact-match)
  │
  ▼
Reciprocal Rank Fusion (combines both ranked lists by position, not raw score)
  │
  ▼
LLM-based reranking (scores query+chunk pairs jointly, narrows to top 5)
  │
  ▼
Grounded generation (strict prompt: cite every claim, disclose contradictions,
                     refuse explicitly if the answer isn't in the provided context)
  │
  ├─► Citation verification (LLM-as-judge checks every citation against its
  │                          actual source text, batched into one call)
  │
  ▼
Confidence scoring (explicit weighted formula: 0.4 × retrieval strength +
                     0.6 × citation support rate)
  │
  ▼
Answer + citations + confidence + retrieved/reranked chunk lists
```

Every stage's output is preserved and surfaced, nothing is a black box between "question" and "answer."

## Why the corpus was built the way it was

Rather than pulling a large public dataset, the 13-document corpus was hand-written specifically to contain **deliberate stress tests**:

- **Two genuine contradictions**: one doc says SYNC-409 conflicts require manual resolution; a later release-notes doc says v4.2 added auto-resolve. Separately, one doc says storage warnings fire at 90%, another says 95%, a real data inconsistency, not just a staleness issue.
- **Two topics deliberately split across a human-facing FAQ and a technical API doc**, testing whether retrieval could synthesize both angles for one question.
- **Five questions with no answer anywhere in the corpus**, some adjacent to real content (e.g. a refund-policy question near a downgrade-refund doc that answers something subtly different), testing whether the system could tell the difference between "related" and "actually answers this."

This design choice paid off directly: it's what let later testing prove the system correctly disclosed both contradictions instead of picking one silently, and correctly refused the no-answer questions instead of hallucinating.

## Key measured results

**Retrieval (`--mode retrieval`, real Gemini embeddings):**
- 92.5% mean recall across 20 answerable questions, 18 with perfect recall.
- The one real failure (question q008, "what happens if I close my account") was fully isolated: dense retrieval alone ranked the correct chunk **#2**; sparse (BM25) didn't rank it in the top 15 at all, confused by a keyword collision ("close my account" vs. "close to my storage limit"); hybrid fusion demoted the correct chunk to **#13**, below the eval's top-10 cutoff, because BM25's two *wrong* chunks scored well in both lists simultaneously while the correct chunk only scored well in one. This is a precise, mechanistic explanation, not a vague "sometimes retrieval is imperfect."

**Hybrid vs. either retriever alone, both directions confirmed with real evidence:**
- On one query, hybrid fusion **cancelled out** BM25's top false positive (a keyword collision) while keeping dense's correct match, both intentionally-overlapping source documents landed in the fused top 2.
- On a different query, dense-only retrieval was actually **more precise** than hybrid, hybrid's BM25 component introduced noise dense didn't have. Documented honestly as a real, query-dependent tradeoff rather than a blanket "hybrid always wins."

**Chunking strategy comparison: an honest null result.** Heading-based and fixed-size chunking scored identically (1.0/1.0 source-level recall) on this 13-document corpus. Rather than overclaiming a winner, the finding was documented as evidence that source-level recall is too coarse a metric to discriminate between strategies at this corpus scale, a specific, defensible methodological limitation, not a hidden gap.

**Full pipeline (generation + citation verification + confidence):** confidence scores in the 0.86–0.99 range on tested questions, with citation support rates improving from 0.778 to 1.0 across the session as real bugs in citation extraction were found and fixed (see below).

## Bugs found, root-caused, and fixed (with evidence, not just fixed silently)

- **Citation regex truncated claims containing version numbers** (e.g. "v4.2" split mid-decimal-point), silently deflating citation support rates. Fixed with a lookahead exception; verified against the exact failing text.
- **Citation regex also let markdown artifacts leak between citations** (stray bullet markers, parenthetical remnants), confirmed twice in real dashboard testing, directly causing one measured confidence drop to 0.594. Fixed with a claim-cleaning step; verified against both exact failing texts.
- **Batched citation judge occasionally returned the wrong verdict count** (11 verdicts for 12 citations). Fixed with a one-retry-then-graceful-degradation strategy rather than crashing the whole answer; verified with a simulated persistent-mismatch test.
- **Free-tier rate limits: per-minute vs. per-day quotas require different handling.** A naive retry-on-429 wastes time retrying a daily cap that won't reset for hours. Fixed by inspecting the error's quota-type field and failing fast with a clear message for daily exhaustion, while still retrying per-minute limits.
- **A non-corpus file placed in the docs folder crashed the entire ingestion pipeline.** Fixed by moving the file out, and hardening the loader to skip any file with empty front matter with a clear warning instead of crashing, defense against recurrence, not just a one-off patch.
- **`ingest.py` silently used non-semantic fallback embeddings despite a valid API key being set**, root-caused to one specific module missing a `load_dotenv()` call that four sibling modules already had. A textbook "works over here, not over there" bug traced to its simplest possible explanation.

## What I'd improve next

- Confidence formula weights (0.4 retrieval / 0.6 citation) are a reasoned starting point, not yet empirically calibrated, a full-scale eval run checking whether a "0.8" case is actually right ~80% of the time is the natural next step.
- Embedding calls during ingestion are not batched (one API call per chunk), fine at 74 chunks, would need batching at real scale.
- The citation judge's own accuracy hasn't been independently validated against hand-labeled ground truth.
- RRF's tendency to let a confidently-wrong retriever outvote a correctly-ranked one (the q008 mechanism) suggests a query-adaptive fusion weighting could help, not yet implemented.

## Tech stack

Python, Google Gemini API (`gemini-embedding-001` for embeddings, `gemini-2.5-flash` for generation/reranking/verification), ChromaDB, BM25 (`rank_bm25`), Pydantic, Streamlit. A Dockerfile and Compose file are included but have not been built or tested.