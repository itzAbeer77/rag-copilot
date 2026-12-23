# Known Limitations & What I'd Improve

Honest, running list of tradeoffs and rough edges in this project, kept up to date as the build progresses. Mostly tradeoffs I noticed and made a deliberate call not to fix yet, plus a log of real bugs found and how they were fixed.

---

## Retrieval (Phase 3)

**BM25 returns low/zero-relevance results padded up to `top_k`.**
`sparse_retrieve()` always returns exactly `top_k` results regardless of score. Tested with the query "SYNC-409": 3 of the top 5 BM25 results had a score of exactly 0.0 (no keyword overlap at all), yet they still got passed into RRF and contributed rank-based fusion score, as if they were meaningfully relevant. Fix: filter out results below a minimum score threshold before fusion, rather than trusting `top_k` alone.

**RRF combines rank positions but doesn't judge actual relevance.**
Real example from testing: for the query "why can't I log in," hybrid fusion ranked a chunk about SYNC-409 file conflicts at position 3, a completely unrelated topic that happened to get partial keyword credit from BM25. RRF is good at merging two retrievers' opinions about ranking, but neither retriever, nor RRF itself, actually reads and evaluates whether a chunk answers the question.

**Update, mitigated by reranking (built and verified):** after adding the LLM-based reranking pass, the SYNC-409 chunk was correctly dropped from the top 5 entirely for that same query, and `AUTH-401: Invalid Credentials` (actually relevant, previously ranked #10) jumped to #2. Confirmed with real output, not just theory. Reranking isn't perfect though, see the new entry below on borderline relevance judgments.

**Reranker keeps some borderline-relevant chunks that arguably shouldn't rank highly.**
Same "why can't I log in" test: after reranking, `first-time-setup-h002` (Signing In and Choosing Folders) and `data-retention-h002` (Account Closure) both stayed in the top 5, neither is really about login *failure*, just login-adjacent topics that happen to mention signing in. Not yet clear whether this is a one-off or a real pattern, worth testing across more queries before trusting the reranker's judgment broadly, and worth including in Phase 5's eval as a specific failure mode to measure.

## Embeddings & Indexing (Phase 2)

**One API call per chunk instead of batching.**
`embed_chunks()` loops and embeds one chunk at a time, 43 separate network round trips for the full corpus, which is why a full `--rebuild` took 192 seconds. Gemini's embedding endpoint may support batched input in a single call; worth checking and switching to cut this down to a handful of requests.

**No caching, every `--rebuild` re-embeds everything from scratch.**
Even chunks whose content hasn't changed since the last run get re-sent to the embedding API. A smarter ingest would hash each chunk's text, skip re-embedding if the hash matches what's already indexed, and only pay the API cost for genuinely new or changed content.

**No raw (pre-parse) text stored alongside cleaned content.**
`LoadedDoc` currently only keeps `post.content` (front matter stripped). If a chunk ever looks wrong, there's no way to check "did the parser mangle this" versus "the source doc is just written that way" without re-opening and re-parsing the original file. Cheap fix: store the raw file text alongside cleaned content in `LoadedDoc`, even if unused most of the time.

## Confidence & Verification (Phase 4)

**Confidence scoring formula needs to be explicit and documented, not just "combine four signals."**
The plan calls for combining retrieval score, citation support rate, answer completeness, and no-answer detection into one number. Whatever weighting is chosen needs to be written down and defensible, a confidence score is only useful if a "0.9" case is actually right roughly 90% of the time, which Phase 5's eval should specifically test rather than just trusting the formula on faith.

**LLM-as-judge for citation verification needs its own accuracy check.**
The judge model itself can be wrong, plan is to hand-label ~15 examples and check the judge's agreement with human judgment before trusting its verdicts in the dashboard. Not yet built.

**No latency or cost tracking — resolved.**
`pipeline.py` now times each stage separately (`retrieval_ms`, `rerank_ms`, `generation_ms`, `verification_ms`, `total_ms`) using `time.perf_counter()`, returned in every result and shown in the dashboard's "Timing breakdown" expander. Cost tracking (dollars per 1,000 queries) is still not implemented, worth adding if the case study needs a cost figure, straightforward given per-stage call counts are already known.

## Data Consistency (Phase 1, by design)

**The corpus has a genuine, unresolved content contradiction (90% vs 95% storage warning threshold) that nothing currently catches.**
This isn't a bug, it's intentional, built to test whether the eventual citation verifier can detect "sources disagree" rather than confidently picking one number and presenting it as fact. As of Phase 3, nothing in the pipeline flags this yet, worth confirming Phase 4's verification step actually catches it once built.

---

## Generation & Verification (Phase 4)

**Citation regex incorrectly truncated claims containing version numbers — fixed.**
`extract_citations()` originally excluded ALL periods from claim text, treating any period as a sentence boundary. This broke on any claim mentioning a version like "v4.2", the regex split mid-number, producing a fragment like "2 adds automatic conflict resolution..." instead of the full claim. Confirmed across three separate real test runs, this silently deflated citation support rate every time, one run showed 0.778 support rate that should have been higher, since the "unsupported" verdicts were judging broken claim fragments, not real problems with the answer. Fixed with a lookahead so periods followed by a digit (like the "." in "4.2") aren't treated as boundaries, verified against the exact failing text after the fix.

**Citation regex also let markdown artifacts (bullet markers, stray closing parentheses) leak from one citation's trailing text into the next claim — fixed.**
Confirmed twice in real dashboard testing on markdown-formatted answers with bullet lists: one run produced a claim literally starting with `")\n* **Automatically:**..."`, a stray `)` and bullet marker leaked in from the end of the previous list item's parenthetical aside. A second run produced `"* Auto-resolve: According to..."`, just the bullet marker leaking in from a new list item. Both were confirmed root causes of confidence drops (0.594 in one case, down from the usual 0.86-0.99 range) purely from claims that were truncated/prefixed with junk being judged as unsupported, not from any real problem with the underlying answer. Fixed by adding `_clean_claim()`, which strips leading stray punctuation (`)`, `*`, `-`, `•`) and collapses embedded newlines, applied to every extracted claim before it reaches the judge. Verified against both exact failing texts after the fix; the earlier version-number fix continues to work correctly alongside this change.

**Gemini free tier has both a per-minute AND a per-day request quota, easy to conflate.**
Hit both limits during testing: `gemini-2.5-flash` free tier allows 5 requests/minute and only 20 requests/day. A naive retry-on-429 treats both errors identically, but retrying a few seconds later only helps for the per-minute limit, retrying against a daily cap wastes time for no benefit. Fixed `llm_utils.py` to inspect the error's `quotaId` field and fail fast with a clear message when the limit is daily, rather than blindly retrying. Practical implication for testing: heavy pipeline testing burns through the daily quota fast (3 calls per query: rerank + generate + verify), worth switching to `gemini-2.5-flash-lite` (higher free daily limit) during active development and saving `gemini-2.5-flash` for final eval runs.

**Confidence score doesn't currently have a way to reward "correctly surfaced a genuine contradiction."**
The SYNC-409 query legitimately cites two contradicting sources (manual-only vs auto-resolve in v4.2) and explicitly flags the disagreement, exactly what the generation prompt asks for. Confidence still lands high (0.86–0.94 across three runs) purely from strong retrieval and citation support, there's no separate signal in the formula that specifically credits "detected and disclosed a contradiction" versus "cited a single clean source." Not clear yet whether this matters in practice, worth checking in Phase 5's eval whether contradiction-surfacing answers get appropriately (not artificially low, not artificially high) scored.

## Retrieval & Fusion (Phase 5 eval findings)

**RRF fusion can lose a correct result even when one retriever ranked it well, confirmed with a fully isolated real test.**
Eval question q008 ("What happens to my files if I close my CloudSync account?", target: `data-retention-h002`) scored 0.0 recall in the retrieval eval (`top_k=10`). Isolating dense vs. sparse vs. hybrid separately showed exactly why, with precise ranks:
- Dense alone ranked the correct chunk **#2 out of 15** (score 0.8335), correctly understanding "close my account" relates to account closure.
- Sparse (BM25) **did not rank it at all in the top 15**, instead ranking two unrelated chunks about storage limits at #1 and #2 (`billing-h003`, `billing-h002`), a keyword collision on "close" used in two different senses ("close my account" vs. "close to my storage limit").
- Hybrid fusion (RRF) dropped the correct chunk to **#13**, below the `top_k=10` cutoff used in the eval. The two wrong storage-limit chunks BM25 confidently ranked also appeared reasonably in dense's list, so their combined RRF score across both lists outweighed the correct chunk's single strong dense-only ranking.

This is a genuine limitation of RRF, not a bug: it trusts both retrievers equally by rank position, so a retriever being confidently wrong on both lists' overlap can mathematically outweigh the other retriever being correctly right on only one list. A chunk that dense got almost exactly right (rank 2) ended up completely excluded from the top 10 purely due to fusion arithmetic. Not yet fixed, candidate approaches: weight dense more heavily when a query has low lexical overlap with likely BM25 matches, or dampen BM25's influence when its top score is driven by common/ambiguous words rather than exact codes or rare terms.

**Overall retrieval eval result (25-question golden set, `--mode retrieval`): mean recall 0.925, 18/20 answerable questions perfect recall, 1 zero-recall (q008, analyzed above), 1 partial (q010, 0.5 recall on "why can't I log in", the correct AUTH-401 chunk didn't make the top 10 — same underlying pattern as q008, worth testing in isolation the same way if optimizing retrieval further).**

## Infrastructure (Phase 4/5)

**A dropped network connection can crash the pipeline mid-eval, and Gemini's own error types don't cover this.**
Hit a `WinError 10053` (connection aborted) mid-script on Windows, most likely caused by antivirus or VPN software closing an idle socket, not a code or quota problem. The original retry wrapper only caught Gemini's own `ClientError`/`ServerError` types, so a raw `httpx.ConnectError` crashed straight through. Fixed by extending `call_with_retry()` to also catch `httpx.ConnectError`, `httpx.ReadError`, and `httpx.RemoteProtocolError`, and by wrapping `embed_content` calls (previously unprotected) in both `indexing.py` and `retrieval.py`, not just the `generate_content` calls.

**Batched citation judge occasionally drops or merges an item, returning the wrong verdict count — now handled gracefully instead of crashing.**
Confirmed live in dashboard testing: a 12-citation answer got back only 11 verdicts from the batched judge call, likely a dropped or merged JSON array item on the model's side. The original code raised immediately on any count mismatch, which meant one malformed judge response crashed the entire answer, discarding a perfectly good generated answer just because verification choked on it. Fixed with two layers: (1) retry once with an explicit "must return exactly N items" instruction, which resolves most cases, and (2) if the count still doesn't match after the retry, degrade gracefully — keep whatever verdicts did come back (matched positionally), and mark any citation beyond that as "could not be individually checked" rather than crashing. The user still gets their answer and a mostly-complete verification pass, instead of nothing at all. Confirmed via a simulated persistent mismatch that the retry fires exactly once (not an infinite loop) and degraded verdicts are clearly labeled, not silently treated as pass/fail.

## What's confirmed working well (Phase 5 additions)

**Dense-only retrieval outperformed hybrid on precision for the SYNC-409 query, a real counterexample to "hybrid always wins."**
Direct dashboard comparison on "How do I resolve a SYNC-409 conflict?":
- **Dense mode retrieved**: `sync-errors-h001, data-retention-h003, sync-endpoints-h002, v4-2-h001, sync-errors-h003, sync-errors-h002, v4-2-h002, storage-quota-h002, login-issues-h003, first-time-setup-h004`, 6 of the top 7 are directly sync/conflict-related, a tight, clean cluster.
- **Hybrid mode retrieved** (same query, earlier session): included `billing-h003, billing-h001, sharing-h004, billing-h004`, noise pulled in purely from BM25 keyword scoring on generic words, not present in dense's result at all.
- Both ultimately produced correct, high-confidence answers (dense showed confidence 1.00 with 5/5 citations supported, but that 1.00 was inflated: see "Dense-mode confidence saturated" below), since reranking cleaned up whichever candidate set it received. But dense's retrieved-chunk list alone was visibly more precise before reranking even ran.

This nuances the earlier "hybrid cancels out noise" finding (see the sharing-error example above): hybrid helps most when a query has genuine multi-doc ambiguity BM25 can meaningfully contribute to (exact codes, rare terms). For a query dense already handles well on its own, adding BM25's ranked list can introduce noise dense didn't have, rather than removing noise BM25 alone would have caused. Not a bug, a real tradeoff: which retrieval mode is "better" is query-dependent, not universal, exactly why the dashboard's mode toggle exists as a comparison tool rather than the app just defaulting silently to one mode.

**A non-corpus file placed inside `docs/` crashed the entire ingest — fixed with a graceful skip.**
Following earlier advice to keep `known-limitations.md` at `docs/known-limitations.md`, it ended up inside the exact folder `loaders.py` globs for corpus documents. Since it has no YAML front matter, `DocMetadata(**post.metadata)` raised a `ValidationError` on an empty dict, killing the whole ingest before a single chunk was produced. Fixed two ways: (1) moved the file out of `docs/` to the project root, since it's project documentation, not corpus content; (2) hardened `load_docs()` to skip any `.md` file with empty front matter with a clear warning instead of crashing, so any future stray non-corpus file in `docs/` fails safe rather than taking down the whole pipeline.

**`ingest.py` silently used fake embeddings even with a real `GEMINI_API_KEY` set — root cause: one missing `load_dotenv()` call.**
`retrieval.py`, `generation.py`, `reranking.py`, and `verification.py` each call `load_dotenv()` at import time, but `indexing.py` never got that same line added during earlier edits. `ingest.py` only imports from `app.chunking`, `app.indexing`, and `app.loaders`, none of which loaded `.env`, so `GEMINI_API_KEY` was never populated into `os.environ` when running ingest specifically, even though it worked correctly via `python -m app.pipeline` (which imports the other four modules that do call it). Confirmed root cause with a targeted debug print showing `None` at the exact runtime check, then confirmed the fix by importing `app.indexing` in total isolation and verifying the key loaded correctly on its own. This is a good example of why "it works over here but not over there" bugs are often a missing/inconsistent setup call in one specific module, not something more exotic — worth checking the simple explanation first.

**Chunking strategy comparison (heading-based vs. fixed-size) came back inconclusive — and that inconclusiveness is itself the honest finding.**
Ran `eval.py --mode retrieval --strategy heading_based` and `--strategy fixed_size` with real Gemini embeddings, measuring recall at the source-document level (the only fair comparison across two chunkers that produce different chunk_ids for the same content). Result: both scored a perfect 1.0 mean recall, 20/20 answerable questions, zero zero-recall cases, identically.

This does NOT mean the two chunking strategies are equally good. With only 13 documents in the corpus, each split into a handful of chunks either way, a topically-relevant query is likely to surface *some* chunk from the right document within the top 10 out of roughly 30 candidates, almost regardless of which chunker produced it. Source-level recall at this corpus scale is too coarse a metric to have room to show a real difference, even if one strategy is genuinely better at surfacing the single best chunk (not just any chunk from the right document).

A test that would actually discriminate between the strategies needs one of: (1) a substantially larger corpus, where "does the right document show up at all" becomes a real challenge rather than a near-guarantee, or (2) a stricter per-chunk correctness check (e.g. "does the retrieved chunk contain the specific sentence needed to answer the question"), which requires more manual annotation effort than this eval set currently has. Documenting this as an honest null result, not overclaiming "both strategies are equally good" (unproven) and not hiding a result that came back less interesting than hoped, is itself the right scientific posture for a portfolio project.

## Format for adding new entries

```
**One-line summary of the limitation.**
What happened / concrete example from testing. Why it's not fixed yet (deliberate scope choice, or genuinely still open) and what the fix would look like.
```

---

## What's confirmed working well (not just limitations)

**Hybrid fusion cancels out each retriever's individual weaknesses, verified on a real ambiguous query.**
Query: "how do I fix a sharing error", designed to test the deliberate `faq/sharing.md` vs `api/sharing-endpoints.md` overlap from Phase 1.

- BM25 alone: top result was `billing-h001` (score 8.59), completely irrelevant, noise from generic word overlap ("plan"-type phrasing). The actually-correct chunk (`sharing-h002`) scored lower, at 5.83.
- Dense alone: correctly ranked `sharing-h002` first (0.838) and, notably, ranked `sharing-endpoints-h001` (the API doc, `POST /v1/folders/{id}/share`) at #2 (0.776), despite that chunk sharing almost no literal words with the query, pure semantic matching.
- Hybrid (RRF fused): `billing-h001` noise was pushed completely out of the top 6, and both `sharing-h002` and `sharing-endpoints-h001` (the two intentionally-overlapping docs from Phase 1) landed at #1 and #2 together.

This is real evidence, not just the standard justification, that combining dense and sparse retrieval measurably outperforms either alone: each retriever's individual mistake (BM25's noise, whatever gaps dense might have) got corrected by the other during fusion.

---

## Fixed after the Phase 6 review

**Dense-mode confidence saturated at the retrieval term.** `compute_confidence` divided every top retrieval score by 0.033, a constant sized for RRF scores. In dense mode the top score is a similarity around 0.8, so the retrieval term always clipped to 1.0 and dense confidence was effectively `0.4 + 0.6 × citation_support_rate`. Fix: normalize per retrieval mode (RRF score / 0.033 for hybrid, similarity used directly for dense). The two are still not calibrated against each other, so confidence is only comparable within one mode.

**Vector distance was not actually cosine.** The Chroma collection was created without `hnsw:space`, so it used Chroma's default (squared L2), and gemini-embedding-001 vectors at 768 dims are not unit-normalized. `1 - distance` was therefore not a cosine similarity, despite the code comments. Fix: create the collection with `{"hnsw:space": "cosine"}`; retrieval now refuses to run against a collection built with any other metric. Requires a `--rebuild`. Re-ran the retrieval eval on the rebuilt cosine index (heading-based only, 43 chunks, 2026-10-15): the result reproduced exactly, 0.925 mean recall, 18 of 20 answerable questions perfect, 1 zero.

**Committed index was mixed and unusable from a clean clone.** The tracked `bm25_index.pkl` held 74 chunks (heading + fixed, from the chunking comparison), not the 43-chunk heading-only index the 92.5% figure was measured on. The tracked `chroma_storage/` had HNSW segment files but not its `chroma.sqlite3` catalog (excluded by `*.sqlite3`). Fix: both are now gitignored and untracked; rebuild locally with `ingest.py`.

**Prompt example taught a citation format the regex can't parse.** The generation prompt's example cited `[release-notes/v4-2-h001]`; real ids look like `v4-2-h001`, and the citation regex rejects `/`. A citation copied in that format was silently dropped from verification rather than counted as unsupported. Fix: example now uses a real id.

**Reranker crashed on a malformed response.** A wrong score count or non-JSON output raised and killed the whole answer, the same failure mode fixed in verification (P11). Fix: retry once with an explicit count, then fall back to retrieval order with a warning.

**`--rebuild` deleted indexes before validating docs (P14).** Fix: docs are loaded and chunked first; indexes are only deleted once that succeeds.

**Confidence edge cases.** An answer that contained the refusal phrase while also answering part of the question with citations was scored as a full refusal (`None`); it is now scored and flagged `partial_refusal`. An answer with no citations is now flagged `uncited_answer`.