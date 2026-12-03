"""
Phase 5: semantic cross-meeting storage (ChromaDB).

Embeds a text summary of each meeting so questions like "what did we decide
about X" can be answered by similarity search across all past meetings,
rather than requiring an exact structured field match. Uses a local
sentence-transformers model (all-MiniLM-L6-v2, CPU) — matches the embedding
approach used in the user's existing RAG project, and keeps this local-first
with no per-meeting API cost.
"""

from pathlib import Path

import chromadb
from chromadb.utils import embedding_functions

CHROMA_DIR = Path(__file__).parent / "chroma_data"
COLLECTION_NAME = "meetings"


def get_collection():
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    embedding_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name="all-MiniLM-L6-v2"
    )
    return client.get_or_create_collection(name=COLLECTION_NAME, embedding_function=embedding_fn)


def build_summary_text(extracted: dict) -> str:
    parts = [f"Meeting: {extracted.get('meeting_title') or 'Untitled meeting'}"]

    if extracted.get("date"):
        parts.append(f"Date mentioned: {extracted['date']}")

    if extracted.get("summary"):
        parts.append(f"Summary: {extracted['summary']}")

    if extracted.get("topics_discussed"):
        parts.append("Topics discussed: " + "; ".join(extracted["topics_discussed"]))

    if extracted.get("decisions"):
        decisions = "; ".join(d["decision"] for d in extracted["decisions"])
        parts.append(f"Decisions: {decisions}")

    if extracted.get("action_items"):
        items = "; ".join(
            f"{a['task']} (owner: {a.get('owner') or 'unassigned'})"
            for a in extracted["action_items"]
        )
        parts.append(f"Action items: {items}")

    if extracted.get("open_questions"):
        parts.append("Open questions: " + "; ".join(extracted["open_questions"]))

    return "\n".join(parts)


def add_meeting(collection, meeting_id: int, extracted: dict) -> None:
    summary = build_summary_text(extracted)
    collection.add(
        documents=[summary],
        metadatas=[{"meeting_title": extracted.get("meeting_title") or "Untitled meeting"}],
        ids=[str(meeting_id)],
    )


def query(collection, question: str, n_results: int = 3):
    return collection.query(query_texts=[question], n_results=n_results)
