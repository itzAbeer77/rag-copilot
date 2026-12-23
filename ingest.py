"""
ingest.py

CLI entrypoint that runs the full Phase 2 pipeline in one command:
load docs -> chunk them -> build the BM25 + vector indexes.

Usage:
    python ingest.py --source docs/ --rebuild
    python ingest.py --source docs/ --strategy fixed_size
    python ingest.py --source docs/ --strategy both --rebuild

--rebuild wipes any existing indexes first, so re-running ingestion never
leaves stale chunks behind from a previous run (e.g. a doc you deleted).
Without --rebuild, it upserts — existing chunk_ids get overwritten, new
ones get added, but nothing is deleted, which is faster for small edits.

Order matters (see P14 in known-limitations.md): docs are loaded,
validated and chunked BEFORE anything is deleted. If loading fails (e.g. a
file with bad front matter), the old indexes are left untouched instead of
being wiped by a run that then crashes.

The retrieval eval's 92.5% figure was measured on a heading_based-only
index. Use `--strategy both` only for the chunking comparison, then rebuild
with the default strategy before running other evals or the dashboard.
"""

import argparse
import shutil
import sys
import time
from pathlib import Path

from app.chunking import fixed_size_chunks, heading_based_chunks
from app.indexing import BM25_INDEX_PATH, CHROMA_PATH, build_bm25_index, build_vector_index
from app.loaders import load_docs


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest the support doc corpus into BM25 + vector indexes.")
    parser.add_argument(
        "--source", default="docs", help="Path to the folder of markdown docs (default: docs)"
    )
    parser.add_argument(
        "--strategy",
        choices=["heading_based", "fixed_size", "both"],
        default="heading_based",
        help="Which chunking strategy to index (default: heading_based)",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Wipe existing indexes before ingesting, instead of upserting on top of them",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    start = time.time()

    if not Path(args.source).exists():
        print(f"ERROR: source folder '{args.source}' does not exist.")
        sys.exit(1)

    # 1. Load + validate + chunk first. Any failure here exits before the
    #    existing indexes are touched.
    print(f"Loading docs from '{args.source}'...")
    try:
        docs = load_docs(args.source)
    except Exception as e:
        print(f"ERROR: failed to load docs ({type(e).__name__}: {e}). Existing indexes were NOT modified.")
        sys.exit(1)
    print(f"  loaded {len(docs)} documents")

    chunks = []
    if args.strategy in ("heading_based", "both"):
        for doc in docs:
            chunks.extend(heading_based_chunks(doc))
    if args.strategy in ("fixed_size", "both"):
        for doc in docs:
            chunks.extend(fixed_size_chunks(doc))

    if not chunks:
        print("ERROR: produced 0 chunks. Existing indexes were NOT modified.")
        sys.exit(1)

    print(f"  produced {len(chunks)} chunks using strategy='{args.strategy}'\n")

    # 2. Only now is it safe to wipe the old indexes.
    if args.rebuild:
        print("--rebuild set: clearing existing indexes...")
        shutil.rmtree(CHROMA_PATH, ignore_errors=True)
        Path(BM25_INDEX_PATH).unlink(missing_ok=True)

    print("Building BM25 index...")
    build_bm25_index(chunks)

    print("Building vector index (calls the embedding API — this is the slow step)...")
    build_vector_index(chunks)

    elapsed = time.time() - start
    print(f"\nDone in {elapsed:.1f}s — {len(docs)} docs -> {len(chunks)} chunks -> 2 indexes.")


if __name__ == "__main__":
    main()