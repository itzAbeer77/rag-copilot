from app.retrieval import hybrid_retrieve, dense_retrieve, sparse_retrieve
from app.indexing import BM25_INDEX_PATH
import pickle

with open(BM25_INDEX_PATH, "rb") as f:
    chunks_by_id = pickle.load(f)["chunks_by_id"]

query = "how do I fix a sharing error"

def show(label, results):
    print(f"\n--- {label} ---")
    for chunk_id, score in results[:6]:
        source = chunks_by_id[chunk_id].metadata.source
        heading = chunks_by_id[chunk_id].metadata.section_heading
        print(f"  {score:.4f}  {chunk_id:25} [{source}] {heading}")

show("DENSE", dense_retrieve(query))
show("SPARSE (BM25)", sparse_retrieve(query))
show("HYBRID (RRF fused)", hybrid_retrieve(query))