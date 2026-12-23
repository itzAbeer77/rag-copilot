"""
eval.py

Phase 5: evaluation suite.

Modes:
    --mode retrieval  Cheap: only checks retrieval/fusion quality (embeddings
                      only, no generate_content calls). Safe to run often.
                      Supports --strategy to compare chunking strategies
                      (requires the index to contain both — see below).
    --mode full        Expensive: runs the entire pipeline (retrieve, rerank,
                       generate, verify, confidence) per question. Use
                       --limit to test a handful of questions first.

Chunking strategy comparison (--mode retrieval --strategy heading_based|fixed_size):
    Filters retrieved chunks down to only the given chunking_strategy before
    scoring, and measures recall at the SOURCE DOCUMENT level rather than
    exact chunk_id — heading-based and fixed-size chunkers produce different
    chunk_ids for the same content, so exact-ID matching would unfairly
    always favor whichever strategy the golden set's expected_chunk_ids
    happen to reference (heading-based, in this project). Source-document
    match is the fair, strategy-agnostic ground truth.
    REQUIRES the index to actually contain both strategies — run
    `python ingest.py --strategy both --rebuild` first, or this will show
    zero results for whichever strategy wasn't indexed.

Crash safety: results are written to a checkpoint file after EVERY question,
not just at the end. If the process crashes or hits a quota limit mid-run
(confirmed to happen in practice), a partial report is still written from
whatever completed, instead of losing everything.

Usage:
    python eval.py --mode retrieval
    python eval.py --mode retrieval --strategy heading_based
    python eval.py --mode retrieval --strategy fixed_size
    python eval.py --mode full --limit 5
"""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

GOLDEN_QA_PATH = "evals/golden_qa.jsonl"
REPORTS_DIR = "evals/reports"


def load_golden_qa(path: str = GOLDEN_QA_PATH) -> list[dict]:
    questions = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                questions.append(json.loads(line))
    return questions


def _load_chunks_by_id() -> dict:
    from app.indexing import BM25_INDEX_PATH
    import pickle

    with open(BM25_INDEX_PATH, "rb") as f:
        return pickle.load(f)["chunks_by_id"]


def _expected_sources(expected_chunk_ids: list[str], chunks_by_id: dict) -> set[str]:
    """Maps expected chunk_ids to their source document, for strategy-agnostic comparison."""
    return {chunks_by_id[cid].metadata.source for cid in expected_chunk_ids if cid in chunks_by_id}


def eval_retrieval(questions: list[dict], top_k: int = 10, strategy: str | None = None) -> list[dict]:
    """
    For each question, runs hybrid retrieval and checks whether the expected
    chunk_ids show up anywhere in the top_k fused results. No generation,
    no verification, no LLM judge calls — only embeddings + BM25, so this
    is safe to run repeatedly without hitting a generate_content quota.

    If `strategy` is given ("heading_based" or "fixed_size"), retrieved
    chunks are filtered to only that strategy first, and recall is measured
    at the SOURCE DOCUMENT level (see module docstring for why).
    """
    from app.retrieval import hybrid_retrieve

    chunks_by_id = _load_chunks_by_id()
    results = []

    for q in questions:
        fused = hybrid_retrieve(q["question"], top_k=top_k if not strategy else top_k * 3)
        retrieved_ids = [chunk_id for chunk_id, _score in fused]

        if strategy:
            retrieved_ids = [
                cid for cid in retrieved_ids
                if cid in chunks_by_id and chunks_by_id[cid].metadata.chunking_strategy == strategy
            ][:top_k]

        if q["expected_answerable"]:
            if strategy:
                expected = _expected_sources(q["expected_chunk_ids"], chunks_by_id)
                retrieved_sources = {chunks_by_id[cid].metadata.source for cid in retrieved_ids if cid in chunks_by_id}
                found = expected & retrieved_sources
                recall = len(found) / len(expected) if expected else None
            else:
                expected_ids = set(q["expected_chunk_ids"])
                found = expected_ids & set(retrieved_ids)
                recall = len(found) / len(expected_ids) if expected_ids else None
        else:
            recall = None

        results.append(
            {
                "id": q["id"],
                "question": q["question"],
                "category": q["category"],
                "expected_answerable": q["expected_answerable"],
                "expected_chunk_ids": q["expected_chunk_ids"],
                "retrieved_chunk_ids": retrieved_ids,
                "recall": recall,
            }
        )
    return results


def eval_full(questions: list[dict], limit: int | None = None, checkpoint_path: str | None = None) -> list[dict]:
    """
    Runs the ENTIRE pipeline per question — retrieve, rerank, generate,
    verify citations, compute confidence. Makes ~3 generate_content calls
    per question. Expensive against the free tier's daily cap — use
    --limit while testing, or switch to a higher-quota model.

    Writes each result to `checkpoint_path` (JSONL) immediately after it
    completes — if the process crashes or hits a quota limit partway
    through (both confirmed to happen in real testing), everything up to
    that point is already safely on disk, not lost.
    """
    from app.pipeline import answer_question

    subset = questions[:limit] if limit else questions
    results = []

    checkpoint_file = open(checkpoint_path, "w") if checkpoint_path else None

    try:
        for i, q in enumerate(subset, start=1):
            print(f"  [{i}/{len(subset)}] {q['id']}: {q['question'][:60]}...")
            result = answer_question(q["question"])

            actual_no_answer = result["confidence"]["no_answer"]
            expected_no_answer = not q["expected_answerable"]
            correct_refusal_behavior = actual_no_answer == expected_no_answer

            record = {
                "id": q["id"],
                "question": q["question"],
                "category": q["category"],
                "expected_answerable": q["expected_answerable"],
                "answer": result["answer"],
                "confidence": result["confidence"],
                "citation_verdicts": result["citation_verdicts"],
                "timing_ms": result.get("timing_ms"),
                "correct_refusal_behavior": correct_refusal_behavior,
            }
            results.append(record)

            if checkpoint_file:
                checkpoint_file.write(json.dumps(record) + "\n")
                checkpoint_file.flush()  # write to disk NOW, don't wait for buffering

            time.sleep(2)  # small pause between questions to ease rate-limit pressure

    except Exception as e:
        print(f"\n  [EVAL INTERRUPTED] {type(e).__name__}: {e}")
        print(f"  {len(results)}/{len(subset)} questions completed before the failure — "
              f"writing a partial report from what succeeded.")
    finally:
        if checkpoint_file:
            checkpoint_file.close()

    return results


def summarize_retrieval(results: list[dict]) -> dict:
    answerable = [r for r in results if r["expected_answerable"]]
    recalls = [r["recall"] for r in answerable if r["recall"] is not None]
    return {
        "total_questions": len(results),
        "answerable_questions": len(answerable),
        "mean_recall": round(sum(recalls) / len(recalls), 3) if recalls else None,
        "perfect_recall_count": sum(1 for r in recalls if r == 1.0),
        "zero_recall_count": sum(1 for r in recalls if r == 0.0),
    }


def summarize_full(results: list[dict]) -> dict:
    if not results:
        return {"total_questions": 0, "note": "No questions completed before interruption."}

    refusal_correct = sum(1 for r in results if r["correct_refusal_behavior"])
    confidences = [r["confidence"]["confidence"] for r in results if r["confidence"]["confidence"] is not None]

    all_verdicts = [v for r in results for v in r["citation_verdicts"]]
    supported = sum(1 for v in all_verdicts if v["supported"])

    return {
        "total_questions": len(results),
        "correct_refusal_behavior_rate": round(refusal_correct / len(results), 3) if results else None,
        "mean_confidence": round(sum(confidences) / len(confidences), 3) if confidences else None,
        "overall_citation_support_rate": round(supported / len(all_verdicts), 3) if all_verdicts else None,
        "total_citations_checked": len(all_verdicts),
    }


def write_report(mode: str, results: list[dict], summary: dict, strategy_label: str = "") -> str:
    Path(REPORTS_DIR).mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    suffix = f"_{strategy_label}" if strategy_label else ""
    report_path = f"{REPORTS_DIR}/eval_{mode}{suffix}_{timestamp}.md"

    lines = [f"# Eval Report — mode: {mode}{suffix}", f"Generated: {timestamp} UTC", "", "## Summary", ""]
    for k, v in summary.items():
        lines.append(f"- **{k}**: {v}")
    lines.append("")
    lines.append("## Per-Question Results")
    lines.append("")

    for r in results:
        lines.append(f"### {r['id']}: {r['question']}")
        lines.append(f"- category: `{r['category']}`, expected_answerable: `{r['expected_answerable']}`")
        if mode == "retrieval":
            lines.append(f"- recall: `{r['recall']}`")
            lines.append(f"- expected: `{r['expected_chunk_ids']}`")
            lines.append(f"- retrieved: `{r['retrieved_chunk_ids']}`")
        else:
            lines.append(f"- correct_refusal_behavior: `{r['correct_refusal_behavior']}`")
            lines.append(f"- confidence: `{r['confidence']}`")
            lines.append(f"- timing_ms: `{r.get('timing_ms')}`")
            lines.append(f"- answer: {r['answer'][:200]}...")
        lines.append("")

    Path(report_path).write_text("\n".join(lines))
    return report_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate the RAG pipeline against the golden Q&A set.")
    parser.add_argument("--mode", choices=["retrieval", "full"], default="retrieval")
    parser.add_argument("--limit", type=int, default=None, help="Only evaluate the first N questions (full mode)")
    parser.add_argument(
        "--strategy",
        choices=["heading_based", "fixed_size"],
        default=None,
        help="Retrieval mode only: compare one chunking strategy in isolation. "
             "Requires the index to contain both strategies (ingest with --strategy both first).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    questions = load_golden_qa()
    print(f"Loaded {len(questions)} golden questions.\n")

    if args.mode == "retrieval":
        label = f"comparing chunking_strategy={args.strategy}" if args.strategy else "all chunks"
        print(f"Running RETRIEVAL-ONLY eval ({label}, embeddings + BM25 only, no generation calls)...")
        results = eval_retrieval(questions, strategy=args.strategy)
        summary = summarize_retrieval(results)
        report_path = write_report(args.mode, results, summary, strategy_label=args.strategy or "")
    else:
        print("Running FULL PIPELINE eval (makes ~3 API calls per question — watch your daily quota)...")
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        checkpoint_path = f"{REPORTS_DIR}/checkpoint_full_{timestamp}.jsonl"
        Path(REPORTS_DIR).mkdir(parents=True, exist_ok=True)
        results = eval_full(questions, limit=args.limit, checkpoint_path=checkpoint_path)
        summary = summarize_full(results)
        report_path = write_report(args.mode, results, summary)

    print("\nSummary:")
    for k, v in summary.items():
        print(f"  {k}: {v}")

    print(f"\nReport written to {report_path}")


if __name__ == "__main__":
    main()