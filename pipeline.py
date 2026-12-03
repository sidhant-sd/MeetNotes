"""
Runs a captured WAV file through the full processing chain: transcribe
(local engine only — see gemini_client/transcribe_gemini.py for the Gemini
path, used manually via CLI for A/B testing, not by the web UI) -> extract
-> render notes -> store. Used by server.py's background processing thread;
kept separate from server.py so it's testable without spinning up FastAPI.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

import calendar_lookup
import db
import extract_meeting
import extract_process_doc
import render_notes
import render_process_doc
import store_meeting
import transcribe_local
from transcript_schema import save_transcript


def process_meeting(
    wav_path: Path,
    on_stage: Optional[Callable[[str], None]] = None,
    recording_start_utc: Optional[datetime] = None,
) -> int:
    def stage(name: str):
        if on_stage:
            on_stage(name)

    stage("transcribing")
    transcript = transcribe_local.transcribe(wav_path, num_speakers=-1, cluster_threshold=0.5)
    transcript_path = wav_path.with_name(wav_path.stem + "_local.json")
    save_transcript(transcript, transcript_path)

    # Best-effort calendar lookup — never lets a failure here affect the
    # rest of the pipeline. No visible stage of its own: one fast HTTP call
    # folded into the transcribing-to-extracting gap.
    calendar_match = None
    if recording_start_utc is not None:
        end_utc = recording_start_utc + timedelta(seconds=transcript["duration_s"])
        calendar_match = calendar_lookup.find_matching_event(recording_start_utc, end_utc)

    stage("extracting")
    known_attendees = calendar_match["attendees"] if calendar_match else None
    extracted = extract_meeting.extract(transcript, known_attendees=known_attendees)
    extracted_path = wav_path.with_name(wav_path.stem + "_extracted.json")
    with open(extracted_path, "w", encoding="utf-8") as f:
        json.dump(extracted, f, indent=2, ensure_ascii=False)

    stage("rendering")
    markdown = render_notes.render_markdown(
        extracted,
        extracted_path,
        calendar_attendees=calendar_match["attendees"] if calendar_match else None,
    )
    notes_path = wav_path.with_name(wav_path.stem + "_notes.md")
    notes_path.write_text(markdown, encoding="utf-8")

    stage("storing")
    meeting_id = store_meeting.store(extracted_path)

    # Process-documentation notes: a second, independent extraction+render
    # pass over the same transcript, purpose-built for knowledge-capture /
    # "walk through your manual steps" meetings (ordered steps, tools,
    # edge cases) rather than decisions/action-items. Best-effort and
    # non-fatal on purpose — it runs after the core notes are already
    # written and the meeting already stored, so a failure here (e.g. a
    # transient Gemini error) never costs the standard notes that the rest
    # of the app already depends on.
    stage("extracting_process_doc")
    try:
        process_extracted = extract_process_doc.extract(transcript)
        process_extracted_path = wav_path.with_name(wav_path.stem + "_process_extracted.json")
        with open(process_extracted_path, "w", encoding="utf-8") as f:
            json.dump(process_extracted, f, indent=2, ensure_ascii=False)

        stage("rendering_process_doc")
        process_markdown = render_process_doc.render_markdown(process_extracted, process_extracted_path)
        process_notes_path = wav_path.with_name(wav_path.stem + "_process_notes.md")
        process_notes_path.write_text(process_markdown, encoding="utf-8")
    except Exception as exc:
        print(f"Process-doc extraction failed (non-fatal, standard notes unaffected): {exc}")

    if calendar_match:
        conn = db.get_connection()
        try:
            db.save_calendar_attendees(
                conn, meeting_id, calendar_match["subject"], calendar_match["attendees"]
            )
        finally:
            conn.close()

    return meeting_id
