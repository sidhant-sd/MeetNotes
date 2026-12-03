"""
Phase 3: Extraction.

Takes a normalized transcript JSON (output of transcribe_local.py or
transcribe_gemini.py — same schema either way, see transcript_schema.py) and
asks Gemini to pull out decisions, action items, open questions, and topics
as guaranteed-valid structured JSON via response_schema (no hand-rolled
parsing/retry).

Usage:
    python extract_meeting.py recordings/meeting_..._local.json
"""

import argparse
import json
from pathlib import Path

from google.genai import types

from gemini_client import build_client

MODEL = "gemini-2.5-flash"

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "meeting_title": {
            "type": "string",
            "description": "Short descriptive title inferred from the discussion, or 'Untitled meeting' if unclear.",
        },
        "date": {
            "type": "string",
            "nullable": True,
            "description": "A date or day explicitly mentioned in the conversation (e.g. 'March 3rd', 'next Monday'), verbatim as said. Null if no date is mentioned — do not guess today's real date.",
        },
        "attendees_mentioned": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Names of people mentioned or self-identified in the conversation. Empty if none identifiable.",
        },
        "summary": {
            "type": "string",
            "description": "A 2-4 sentence plain-language narrative summary of what happened in the meeting — enough for someone who wasn't there to understand the gist at a glance.",
        },
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "decision": {"type": "string"},
                    "context": {"type": "string"},
                    "raised_by": {"type": "string", "nullable": True},
                },
                "required": ["decision", "context", "raised_by"],
            },
        },
        "action_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "owner": {"type": "string", "nullable": True},
                    "due_date": {"type": "string", "nullable": True},
                    "raised_by": {"type": "string", "nullable": True},
                },
                "required": ["task", "owner", "due_date", "raised_by"],
            },
        },
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "topics_discussed": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "meeting_title",
        "date",
        "attendees_mentioned",
        "summary",
        "decisions",
        "action_items",
        "open_questions",
        "topics_discussed",
    ],
}

PROMPT = (
    "You are extracting structured meeting notes from a transcript below. "
    "Write a brief narrative summary of the meeting, then extract decisions "
    "made, action items assigned, open questions raised, and topics "
    "discussed. Only extract what is actually present in the transcript — "
    "never invent names, dates, or details that aren't there. Leave fields "
    "null or empty where nothing applicable was said."
    "{known_attendees_hint}\n\n"
    "Transcript:\n{transcript_text}"
)

KNOWN_ATTENDEES_HINT_TEMPLATE = (
    "\n\nKnown meeting attendees from the calendar invite: {names}. If a "
    "speaker's dialogue clearly matches one of these people (e.g. they "
    "refer to themselves, or context makes it obvious), you may attribute "
    "decisions/action items to them by name instead of a generic SPEAKER_NN "
    "label — but don't guess if you're not confident."
)


def format_transcript(transcript: dict) -> str:
    lines = []
    for seg in transcript["segments"]:
        speaker = seg["speaker"] or "UNKNOWN"
        lines.append(f"[{seg['start']:.2f}-{seg['end']:.2f}] {speaker}: {seg['text']}")
    return "\n".join(lines)


def extract(transcript: dict, model: str = MODEL, known_attendees: list[str] | None = None) -> dict:
    client = build_client()
    transcript_text = format_transcript(transcript)
    known_attendees_hint = (
        KNOWN_ATTENDEES_HINT_TEMPLATE.format(names=", ".join(known_attendees))
        if known_attendees
        else ""
    )

    response = client.models.generate_content(
        model=model,
        contents=PROMPT.format(
            transcript_text=transcript_text, known_attendees_hint=known_attendees_hint
        ),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=EXTRACTION_SCHEMA,
        ),
    )
    return json.loads(response.text)


def main():
    parser = argparse.ArgumentParser(
        description="Extract structured meeting notes from a normalized transcript JSON."
    )
    parser.add_argument("transcript_path", type=Path)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    transcript = json.loads(args.transcript_path.read_text(encoding="utf-8"))
    extracted = extract(transcript, args.model)

    stem = args.transcript_path.stem.replace("_local", "").replace("_gemini", "")
    out_path = args.out or args.transcript_path.with_name(stem + "_extracted.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(extracted, f, indent=2, ensure_ascii=False)

    print(f"Wrote {out_path}")
    print(json.dumps(extracted, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
