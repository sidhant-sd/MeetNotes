"""
Phase 5: process one meeting's extracted JSON into both stores — SQLite for
structured queries, ChromaDB for semantic ones.

Usage:
    python store_meeting.py recordings/meeting_..._extracted.json
"""

import argparse
import json
from pathlib import Path

from db import get_connection, insert_meeting
from vector_store import add_meeting, get_collection


def derive_source_audio(extracted_path: Path) -> str:
    stem = extracted_path.stem.replace("_extracted", "")
    return str(extracted_path.with_name(stem + ".wav"))


def store(extracted_path: Path) -> int:
    extracted = json.loads(extracted_path.read_text(encoding="utf-8"))
    source_audio = derive_source_audio(extracted_path)

    conn = get_connection()
    meeting_id = insert_meeting(conn, extracted, source_audio)
    conn.close()

    collection = get_collection()
    add_meeting(collection, meeting_id, extracted)

    return meeting_id


def main():
    parser = argparse.ArgumentParser(
        description="Store an extracted meeting JSON into SQLite + ChromaDB."
    )
    parser.add_argument("extracted_path", type=Path)
    args = parser.parse_args()

    meeting_id = store(args.extracted_path)
    print(f"Stored meeting id={meeting_id} from {args.extracted_path}")


if __name__ == "__main__":
    main()
