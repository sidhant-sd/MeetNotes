"""
Alternate Phase 3 extraction, purpose-built for process-documentation /
knowledge-capture meetings (e.g. "walk through the manual test steps you
perform") rather than status/decision meetings.

The standard extract_meeting.py schema (decisions/action_items/open_questions)
has no slot for ordered procedural steps, so content like this gets flattened
into vague topic bullets. This script targets the same normalized transcript
JSON (transcript_schema.py) but asks Gemini to segment the transcript into
one entry per distinct manual process described/demonstrated, preserving
step order and attribution.

Deliberately does NOT take a known_attendees/calendar hint — the Graph
Calendar integration's permission grant isn't approved yet, so this script
relies only on self-identification in speech, same as attendees_mentioned
in the standard extractor.

Usage:
    python extract_process_doc.py recordings/meeting_..._local.json
"""

import argparse
import json
from pathlib import Path

from google.genai import types

from gemini_client import build_client
from extract_meeting import format_transcript

MODEL = "gemini-2.5-flash"

PROCESS_DOC_SCHEMA = {
    "type": "object",
    "properties": {
        "meeting_title": {
            "type": "string",
            "description": "Short descriptive title for the session, or 'Untitled process walkthrough' if unclear.",
        },
        "date": {
            "type": "string",
            "nullable": True,
            "description": "A date or day explicitly mentioned in the conversation, verbatim as said. Null if none mentioned — do not guess today's real date.",
        },
        "presenters_mentioned": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Names of people who self-identified or were named as presenting/demonstrating a process. Empty if none identifiable.",
        },
        "summary": {
            "type": "string",
            "description": "A 2-4 sentence plain-language overview of the whole session — how many processes were walked through and by whom, at a glance.",
        },
        "procedures": {
            "type": "array",
            "description": "One entry per distinct manual process/test described or demonstrated, in the order they occurred in the transcript.",
            "items": {
                "type": "object",
                "properties": {
                    "process_name": {
                        "type": "string",
                        "description": "Short name for the manual process/test being described, e.g. 'Regression check for X module'.",
                    },
                    "performed_by": {
                        "type": "string",
                        "nullable": True,
                        "description": "The presenter's real name if self-identified or clearly attributable; otherwise the diarization speaker label (e.g. SPEAKER_03) exactly as it appears in the transcript. Null only if truly unattributable.",
                    },
                    "objective": {
                        "type": "string",
                        "nullable": True,
                        "description": "What this process verifies or why it's done, if stated.",
                    },
                    "preconditions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Setup, test data, access, or state needed before starting, if mentioned.",
                    },
                    "tools_used": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Applications, tools, screens, or systems named as part of performing this process.",
                    },
                    "steps": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "The manual steps performed, as an ordered list, in the exact sequence described/demonstrated. Do not reorder, merge, or invent steps not present in the transcript.",
                    },
                    "expected_result": {
                        "type": "string",
                        "nullable": True,
                        "description": "What a successful/passing outcome looks like, if stated.",
                    },
                    "edge_cases_or_pain_points": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Anything flagged as tricky, manual-judgement-based, error-prone, or an edge case — high-value signal for automation scoping.",
                    },
                    "automation_notes": {
                        "type": "string",
                        "nullable": True,
                        "description": "Anything explicitly said about how hard/easy this would be to automate, prior automation attempts, or blockers to automating it. Null if not discussed.",
                    },
                },
                "required": [
                    "process_name",
                    "performed_by",
                    "objective",
                    "preconditions",
                    "tools_used",
                    "steps",
                    "expected_result",
                    "edge_cases_or_pain_points",
                    "automation_notes",
                ],
            },
        },
        "cross_cutting_observations": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Patterns or overlaps noticed across multiple procedures (e.g. a shared login/setup step performed by several presenters) — useful for spotting automation that could be built once and reused. Empty if none noticed.",
        },
        "open_questions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Ambiguities, clarifications needed, or unresolved points raised during the walkthrough.",
        },
    },
    "required": [
        "meeting_title",
        "date",
        "presenters_mentioned",
        "summary",
        "procedures",
        "cross_cutting_observations",
        "open_questions",
    ],
}

PROMPT = (
    "The transcript below is from a knowledge-capture session where multiple "
    "people, one at a time, describe or demonstrate the manual testing "
    "process(es) they perform, with the goal of documenting those processes "
    "precisely enough that they can later be automated. This is NOT a "
    "decision-making or status meeting — do not look for decisions or action "
    "items. Instead, segment the transcript into one entry per distinct "
    "manual process described or demonstrated, in the order they occur.\n\n"
    "For each process, extract the ordered steps exactly as described — "
    "preserve the real sequence, don't reorder or paraphrase away detail, "
    "and don't invent steps that weren't mentioned. Attribute each process "
    "to whoever performed/described it: use their real name if they "
    "self-identify or are clearly named by someone else in the transcript, "
    "otherwise use the diarization speaker label (e.g. SPEAKER_03) exactly "
    "as it appears in the transcript text below — never invent a name. Pay "
    "particular attention to anything described as tricky, judgement-based, "
    "or error-prone, since that's the highest-value signal for scoping "
    "future automation work. Leave fields null or empty where nothing "
    "applicable was said.\n\n"
    "Transcript:\n{transcript_text}"
)


def extract(transcript: dict, model: str = MODEL) -> dict:
    client = build_client()
    transcript_text = format_transcript(transcript)

    response = client.models.generate_content(
        model=model,
        contents=PROMPT.format(transcript_text=transcript_text),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=PROCESS_DOC_SCHEMA,
        ),
    )
    return json.loads(response.text)


def main():
    parser = argparse.ArgumentParser(
        description="Extract structured process documentation from a normalized transcript JSON."
    )
    parser.add_argument("transcript_path", type=Path)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    transcript = json.loads(args.transcript_path.read_text(encoding="utf-8"))
    extracted = extract(transcript, args.model)

    stem = args.transcript_path.stem.replace("_local", "").replace("_gemini", "")
    out_path = args.out or args.transcript_path.with_name(stem + "_process_extracted.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(extracted, f, indent=2, ensure_ascii=False)

    print(f"Wrote {out_path}")
    print(json.dumps(extracted, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
