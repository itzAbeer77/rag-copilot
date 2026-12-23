"""
debug_q008.py

Isolates whether dense retrieval, sparse retrieval, or both failed to
surface data-retention-h002 for the query in eval question q008.
"""

import pickle

from app.indexing import BM25_INDEX_PATH
from app.retrieval import dense_retrieve, sparse_retrieve, hybrid_retrieve

query = "What happens to my files if I close my CloudSync account?"
target = "data-retention-h002"

with open(BM25_INDEX_PATH, "rb") as f:
    chunks_by_id = pickle.load(f)["chunks_by_id"]


def show(label, results, top_n=10):
    print(f"\n--- {label} ---")
    found_at = None
    for rank, (chunk_id, score) in enumerate(results[:top_n], start=1):
        marker = "  <-- TARGET" if chunk_id == target else ""
        heading = chunks_by_id[chunk_id].metadata.section_heading
        print(f"  #{rank:2}  {score:.4f}  {chunk_id:25} {heading}{marker}")
        if chunk_id == target:
            found_at = rank
    if found_at is None:
        print(f"  [{target} NOT in top {top_n}]")
    return found_at


print(f"QUERY: {query!r}")
print(f"TARGET CHUNK: {target} (heading: {chunks_by_id[target].metadata.section_heading!r})")

dense_rank = show("DENSE (top 15)", dense_retrieve(query, top_k=15), top_n=15)
sparse_rank = show("SPARSE / BM25 (top 15)", sparse_retrieve(query, top_k=15), top_n=15)
hybrid_rank = show("HYBRID / RRF fused (top 15)", hybrid_retrieve(query, top_k=15), top_n=15)

print(f"\nSUMMARY: target found at rank {dense_rank} (dense), {sparse_rank} (sparse), {hybrid_rank} (hybrid)")