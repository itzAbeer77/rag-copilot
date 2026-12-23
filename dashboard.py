"""
dashboard.py

Phase 5: Streamlit dashboard.

Shows, for any question: the answer, retrieved chunks, citation verdicts,
and confidence breakdown — plus a toggle to compare dense-only vs. hybrid
retrieval on the same query, the same comparison used throughout Phase 3
testing, now available interactively instead of via one-off scripts.

Run with: streamlit run dashboard.py
"""

import json

import streamlit as st

from app.pipeline import answer_question

st.set_page_config(page_title="CloudSync Support Copilot", layout="wide")

st.title("CloudSync Support Knowledge Copilot")
st.caption(
    "Given a support question, returns an answer grounded in the docs, "
    "cites which chunks it used, gives a confidence score, and explicitly "
    "says when it can't find an answer rather than guessing."
)

with st.sidebar:
    st.header("Settings")
    retrieval_mode = st.radio(
        "Retrieval mode",
        options=["hybrid", "dense"],
        index=0,
        help=(
            "hybrid: dense + sparse (BM25) retrieval, fused with RRF, then reranked. "
            "dense: dense retrieval only, skipping BM25 and fusion entirely — "
            "useful for comparing against hybrid on the same query."
        ),
    )
    st.markdown("---")
    st.caption(
        "Note: each question makes ~3 API calls (rerank, generate, verify). "
        "Gemini's free tier caps at 20 requests/day — use sparingly."
    )

question = st.text_input(
    "Ask a support question",
    placeholder="e.g. How do I resolve a SYNC-409 conflict?",
)

if st.button("Ask", type="primary") and question:
    try:
        with st.spinner("Retrieving, reranking, generating, and verifying..."):
            result = answer_question(question, retrieval_mode=retrieval_mode)
    except RuntimeError as e:
        st.error(f"⚠️ {e}")
        st.stop()
    except Exception as e:
        st.error(f"⚠️ Something went wrong: {type(e).__name__}: {e}")
        st.stop()

    st.subheader("Answer")
    st.markdown(result["answer"])

    conf = result["confidence"]
    col1, col2, col3 = st.columns(3)

    if conf["no_answer"]:
        col1.metric("Confidence", "N/A")
        col2.metric("Refused to answer", "Yes")
        col3.metric("Citations checked", "0")
    else:
        col1.metric("Confidence", f"{conf['confidence']:.2f}")
        col2.metric("Refused to answer", "No")
        col3.metric("Citations checked", len(result["citation_verdicts"]))

    if not conf["no_answer"]:
        with st.expander("Confidence breakdown"):
            st.json(conf["breakdown"])

    with st.expander(f"Timing breakdown (total: {result['timing_ms']['total_ms']}ms)"):
        st.json(result["timing_ms"])

    st.subheader("Citation Verdicts")
    if result["citation_verdicts"]:
        for v in result["citation_verdicts"]:
            icon = "✅" if v["supported"] else "❌"
            st.markdown(f"{icon} **[{v['chunk_id']}]** {v['claim']}")
            st.caption(v["reason"])
    else:
        st.caption("No citations to verify (either a no-answer response, or no citations found).")

    st.subheader(f"Retrieved Chunks ({retrieval_mode} mode)")
    st.write(result["retrieved_chunk_ids"])

    st.subheader("Reranked Top Chunks (used for generation)")
    st.write(result["reranked_chunk_ids"])

    with st.expander("Raw result (full JSON)"):
        st.json(json.loads(json.dumps(result, default=str)))  # default=str for any non-JSON-safe types