"""
Freeform Q&A for the web UI's message panel. Two scopes:
- answer_about_meeting: grounded in one specific meeting's transcript.
- answer_across_meetings: grounded in ChromaDB semantic search across all
  stored meetings (reuses Phase 5's vector_store.py).

Unlike extract_meeting.py, these are plain freeform text answers — no
response_schema, since the output is prose, not structured data.
"""

import threading

from gemini_client import build_client
from vector_store import get_collection
from vector_store import query as semantic_query

MODEL = "gemini-2.5-flash"

# Curated, cost-conscious list the UI's model dropdown is allowed to pick
# from. Enforced here too (not just in the frontend) so a request can't ask
# for something outside this list even if the dropdown were bypassed.
ALLOWED_MODELS = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]

_collection = None
_collection_lock = threading.Lock()


def resolve_model(model: str | None) -> str:
    if model and model in ALLOWED_MODELS:
        return model
    return MODEL


def get_cached_collection():
    """vector_store.get_collection() reloads the sentence-transformers model
    from disk on every call — fine for one-shot CLI scripts, too slow to pay
    on every question in a long-running server. Load once, reuse."""
    global _collection
    if _collection is None:
        with _collection_lock:
            if _collection is None:
                _collection = get_collection()
    return _collection


def answer_about_meeting(meeting_text: str, question: str, model: str | None = None) -> str:
    client = build_client()
    prompt = (
        "Answer the question using ONLY the meeting content below. "
        "If the answer isn't covered by this meeting, say so plainly — "
        "don't guess or pull in outside knowledge.\n\n"
        f"Meeting content:\n{meeting_text}\n\n"
        f"Question: {question}"
    )
    response = client.models.generate_content(model=resolve_model(model), contents=prompt)
    return response.text


def answer_across_meetings(question: str, n_results: int = 3, model: str | None = None) -> str:
    collection = get_cached_collection()
    results = semantic_query(collection, question, n_results=n_results)

    documents = results["documents"][0]
    metadatas = results["metadatas"][0]

    if not documents:
        return "No relevant meetings found."

    context = "\n\n".join(
        f"[{meta['meeting_title']}]\n{doc}" for doc, meta in zip(documents, metadatas)
    )

    client = build_client()
    prompt = (
        "Answer the question using the meeting summaries below. Cite which "
        "meeting(s) (by title) the answer comes from. If none of them are "
        "relevant, say so plainly.\n\n"
        f"Meeting summaries:\n{context}\n\n"
        f"Question: {question}"
    )
    response = client.models.generate_content(model=resolve_model(model), contents=prompt)
    return response.text
