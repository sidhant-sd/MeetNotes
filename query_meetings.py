"""
Phase 5: cross-meeting queries — structured (SQLite) and semantic (ChromaDB).

Usage:
    python query_meetings.py --owner "SPEAKER_02"
    python query_meetings.py --ask "what did we decide about the rollout?"
"""

import argparse

from db import action_items_for_owner, get_connection
from vector_store import get_collection
from vector_store import query as semantic_query


def print_action_items(owner: str) -> None:
    conn = get_connection()
    rows = action_items_for_owner(conn, owner)
    conn.close()

    if not rows:
        print(f"No action items found for '{owner}'.")
        return

    for row in rows:
        due = row["due_date"] or "no due date"
        print(f"[{row['meeting_title']}] {row['task']} - owner: {row['owner']}, due: {due}")


def print_semantic_results(question: str, n_results: int = 3) -> None:
    collection = get_collection()
    results = semantic_query(collection, question, n_results=n_results)

    documents = results["documents"][0]
    metadatas = results["metadatas"][0]
    distances = results["distances"][0]

    if not documents:
        print("No matching meetings found.")
        return

    for doc, meta, dist in zip(documents, metadatas, distances):
        print(f"--- {meta['meeting_title']} (distance={dist:.3f}) ---")
        print(doc)
        print()


def main():
    parser = argparse.ArgumentParser(description="Query stored meetings.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--owner", help="Structured query: action items for this owner (SQLite).")
    group.add_argument("--ask", help="Semantic query across meeting summaries (ChromaDB).")
    parser.add_argument("--n", type=int, default=3, help="Number of semantic results to return.")
    args = parser.parse_args()

    if args.owner:
        print_action_items(args.owner)
    else:
        print_semantic_results(args.ask, n_results=args.n)


if __name__ == "__main__":
    main()
