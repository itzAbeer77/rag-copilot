# Demo Walkthrough Script

Target length: 3-4 minutes. Every query below has already been tested and confirmed to work correctly, this script isn't a guess, it's a recording of things you've already seen succeed.

## Setup before recording

- Make sure your index is built: `python ingest.py --strategy both --rebuild` (confirm no `GEMINI_API_KEY not set` warning)
- Have `streamlit run dashboard.py` ready to launch, but not yet running
- Have a terminal window ready for the ingestion shot
- Close anything with secrets visible (`.env` file, API keys in terminal history)

## Shot 1: Ingestion (20-30 seconds)

Show the terminal running:
```powershell
python ingest.py --strategy both --rebuild
```
Narrate while it runs: *"This loads 13 support documents, chunks them two different ways, embeds them with Google's Gemini API, and builds both a vector index and a keyword index."*

Let it finish on screen, point out the summary line (`13 docs -> 74 chunks -> 2 indexes`).

## Shot 2: A good answer with verified citations (60-90 seconds)

Launch the dashboard, ask:
> **How do I resolve a SYNC-409 conflict?**

This is your best-proven query, the corpus has a real, deliberate contradiction here (one doc says manual-only, a newer doc says v4.2 added auto-resolve), and the system correctly discloses both instead of picking one.

While it loads, narrate: *"This question hits a real contradiction I built into the test data on purpose, two documents disagree about whether conflict resolution is manual or automatic."*

Once the answer appears, point at the screen and narrate: *"Notice it doesn't pick one, it explains both and cites exactly which document said what."* Expand the **Citation Verdicts** section, scroll through a few, showing the green checkmarks and the reasoning under each. Point at the confidence score (should be in the 0.9+ range based on prior testing).

## Shot 3: A caught bad citation, staged deliberately (45-60 seconds)

This doesn't happen naturally on a good query, so stage it honestly, don't fake a live failure, show it as a deliberate test instead.

Say on camera: *"To show the verification step actually catches mistakes and isn't just decoration, here's a test I ran with a deliberately false claim."*

Run this directly (in a terminal, not the dashboard) and show the output:
```powershell
python -c "
from app.verification import extract_citations, verify_citations
example_answer = 'SYNC-409 conflicts must be resolved manually in the Conflicts tab [sync-errors-h001]. CloudSync offers a 50%% student discount [sync-errors-h001].'
import pickle
from app.indexing import BM25_INDEX_PATH
with open(BM25_INDEX_PATH, 'rb') as f:
    chunks_by_id = pickle.load(f)['chunks_by_id']
for v in verify_citations(example_answer, chunks_by_id):
    print(v['supported'], '-', v['claim'])
"
```
This shows one `True` (the real claim) and one `False` (the fabricated discount claim), proving the judge actually reads and checks content, not just rubber-stamps citations.

## Shot 4: Correct refusal (30-45 seconds)

Back in the dashboard, ask:
> **How do I set up SSO with Okta?**

Narrate: *"This isn't covered anywhere in the knowledge base, on purpose, to test the hardest part of a system like this: does it admit it doesn't know, or does it guess?"*

Point at the answer, "I couldn't find this in the docs," and the confidence panel showing `Refused to answer: Yes`, `Confidence: N/A`. Narrate: *"That's the actual hard part of building something like this. A model that always sounds confident is worse than useless in a support context."*

## Shot 5 (optional, strong close): Dense vs. hybrid toggle (30 seconds)

Toggle the sidebar to **dense** mode, re-ask the SYNC-409 question, then point at the **Retrieved Chunks** list. Narrate: *"I built this toggle because I found real cases during testing where dense-only retrieval was actually cleaner than combining it with keyword search, worth showing you can compare the two live, not just take my word for which is better."*

## Closing line

*"Every result I've shown you is from a real evaluation suite I built and ran, not cherry-picked, the full breakdown, including the bugs I found and fixed along the way, is in the project's known-limitations.md."*

---

## Recording tips

- Record ingestion and the terminal citation-check shot as separate short clips, easier to redo if something goes wrong than one long take.
- If a live dashboard query hits a rate limit mid-recording, that's fine, cut and retry rather than showing the raw error (unless you want to show the graceful error-handling UI on purpose, which is also a legitimate thing to show off).
- Keep narration plain: say what you're doing and why, not marketing language.