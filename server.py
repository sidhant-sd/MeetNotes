"""
Local web UI backend for MeetNotes. Wraps the existing CLI pipeline
(capture_audio, pipeline, qa, db, vector_store) with a FastAPI app.

Run with (from a terminal that has the Vertex AI env vars set — see
DEVLOG.md / meetnotes_env_setup memory):
    D:\\MeetNotes\\.venv\\Scripts\\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000

Must run with the default single worker — app_state below is an in-memory
global; multiple workers would each get their own independent copy.
"""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import markdown_it
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

import capture_audio
import db
import extract_meeting
import graph_auth
import meeting_files
import pipeline
import qa
import render_notes
import render_process_doc
import speaker_labels

app = FastAPI(title="MeetNotes")

_state_lock = threading.Lock()
app_state = {
    "state": "idle",  # idle | recording | processing | error
    "stage": None,  # None | transcribing | extracting | rendering | storing
    "current_meeting_id": None,
    "error_message": None,
}
_stop_event: threading.Event | None = None
_capture_thread: threading.Thread | None = None
_recording_start_utc: datetime | None = None

_md = markdown_it.MarkdownIt("commonmark").enable("table")


def _set_state(**kwargs):
    with _state_lock:
        app_state.update(kwargs)


@app.get("/status")
def get_status():
    with _state_lock:
        return dict(app_state)


@app.post("/recording/start")
def start_recording():
    global _stop_event, _capture_thread, _recording_start_utc

    with _state_lock:
        # "error" is a dismissible notification state, not a stuck one —
        # starting a fresh recording is how the user clears it, same as the
        # frontend's dismiss button clears the banner client-side.
        if app_state["state"] not in ("idle", "error"):
            raise HTTPException(409, f"Cannot start recording while state is '{app_state['state']}'")
        app_state.update(state="recording", stage=None, error_message=None)

    _stop_event = threading.Event()
    _recording_start_utc = datetime.now(timezone.utc)
    wav_holder: dict = {}

    def _run_capture():
        try:
            wav_holder["path"] = capture_audio.record(_stop_event)
        except Exception as exc:
            _set_state(state="error", error_message=f"Recording failed: {exc}")

    _capture_thread = threading.Thread(target=_run_capture, daemon=True)
    _capture_thread.start()
    _capture_thread.wav_holder = wav_holder  # stash for /recording/stop to read
    return {"state": "recording"}


@app.post("/recording/stop")
def stop_recording():
    with _state_lock:
        if app_state["state"] != "recording":
            raise HTTPException(409, f"Cannot stop recording while state is '{app_state['state']}'")

    _stop_event.set()
    _capture_thread.join()

    wav_path = _capture_thread.wav_holder.get("path")
    if wav_path is None:
        # capture_audio.record() raised before producing a file; _run_capture
        # already set state to "error" in that case.
        return dict(app_state)

    _set_state(state="processing", stage=None, error_message=None)

    def _run_pipeline():
        try:
            meeting_id = pipeline.process_meeting(
                wav_path,
                on_stage=lambda name: _set_state(stage=name),
                recording_start_utc=_recording_start_utc,
            )
            _set_state(state="idle", stage=None, current_meeting_id=meeting_id)
        except Exception as exc:
            with _state_lock:
                stage = app_state["stage"]
            _set_state(state="error", error_message=f"Processing failed at stage '{stage}': {exc}")

    threading.Thread(target=_run_pipeline, daemon=True).start()
    return {"state": "processing"}


@app.get("/auth/calendar/start")
def start_calendar_auth():
    url = graph_auth.get_auth_url()
    if url is None:
        raise HTTPException(
            503, "Calendar integration isn't configured (MS_GRAPH_CLIENT_ID/MS_GRAPH_TENANT_ID missing)."
        )
    return RedirectResponse(url)


@app.get("/auth/callback")
def calendar_auth_callback(code: str | None = None, error_description: str | None = None):
    if code is None:
        # Microsoft redirects with ?error=...&error_description=... instead of
        # ?code=... on decline/cancel/failure — never let that 422 on us.
        raise HTTPException(400, error_description or "Calendar sign-in did not complete.")
    graph_auth.exchange_code(code)
    return RedirectResponse("/")


@app.get("/auth/calendar/status")
def calendar_auth_status():
    return {"connected": graph_auth.get_access_token() is not None}


@app.get("/meetings")
def list_meetings():
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT id, meeting_title, recorded_at FROM meetings ORDER BY recorded_at DESC"
        ).fetchall()
        return [{"id": r[0], "meeting_title": r[1] or "Untitled meeting", "recorded_at": r[2]} for r in rows]
    finally:
        conn.close()


@app.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: int):
    conn = db.get_connection()
    try:
        row = conn.execute(
            "SELECT source_audio, meeting_title, recorded_at FROM meetings WHERE id = ?",
            (meeting_id,),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        raise HTTPException(404, "Meeting not found")

    source_audio, meeting_title, recorded_at = row
    paths = meeting_files.derive_paths(source_audio)

    conn = db.get_connection()
    try:
        calendar_attendees = db.get_calendar_attendees(conn, meeting_id)
        speaker_mapping = db.get_speaker_names(conn, meeting_id)
    finally:
        conn.close()

    notes_markdown = _load_or_render_notes(paths, calendar_attendees, speaker_mapping)
    if notes_markdown is None:
        raise HTTPException(404, "Meeting has no notes or extracted data available")

    process_notes_markdown = _load_or_render_process_notes(paths, speaker_mapping)

    conn = db.get_connection()
    try:
        qa_rows = db.get_qa_history(conn, meeting_id)
    finally:
        conn.close()

    return {
        "id": meeting_id,
        "meeting_title": meeting_title or "Untitled meeting",
        "recorded_at": recorded_at,
        "notes_html": _md.render(notes_markdown),
        "process_notes_html": _md.render(process_notes_markdown) if process_notes_markdown else None,
        "qa_history": [
            {
                "scope": r["scope"],
                "question": r["question"],
                "answer": r["answer"],
                "model": r["model"],
            }
            for r in qa_rows
        ],
    }


@app.get("/models")
def list_models():
    return {"models": qa.ALLOWED_MODELS, "default": qa.MODEL}


def _load_or_render_notes(
    paths: dict, calendar_attendees: list | None = None, speaker_mapping: dict | None = None
) -> str | None:
    if paths["notes"].exists():
        return paths["notes"].read_text(encoding="utf-8")

    if not paths["extracted"].exists():
        return None

    # Self-heal: this meeting was never rendered (e.g. processed before the
    # UI existed). Render now and write it back so future loads are fast.
    extracted = json.loads(paths["extracted"].read_text(encoding="utf-8"))
    extracted = speaker_labels.apply_speaker_names(extracted, speaker_mapping or {})
    markdown = render_notes.render_markdown(
        extracted, paths["extracted"], calendar_attendees=calendar_attendees
    )
    paths["notes"].write_text(markdown, encoding="utf-8")
    return markdown


def _load_or_render_process_notes(paths: dict, speaker_mapping: dict | None = None) -> str | None:
    """Process-documentation notes are optional (best-effort in pipeline.py),
    so absence is normal, not an error — unlike _load_or_render_notes above."""
    if paths["process_notes"].exists():
        return paths["process_notes"].read_text(encoding="utf-8")

    if not paths["process_extracted"].exists():
        return None

    extracted = json.loads(paths["process_extracted"].read_text(encoding="utf-8"))
    extracted = speaker_labels.apply_speaker_names(extracted, speaker_mapping or {})
    markdown = render_process_doc.render_markdown(extracted, paths["process_extracted"])
    paths["process_notes"].write_text(markdown, encoding="utf-8")
    return markdown


def _rerender_notes_for_meeting(meeting_id: int, paths: dict) -> None:
    """Re-renders both notes files from their untouched original extracted
    JSON plus the meeting's *current* full speaker-name mapping -- called
    right after a speaker-labeling save so the UI reflects it immediately,
    and safe to call repeatedly since it never reads its own prior output."""
    conn = db.get_connection()
    try:
        calendar_attendees = db.get_calendar_attendees(conn, meeting_id)
        mapping = db.get_speaker_names(conn, meeting_id)
    finally:
        conn.close()

    if paths["extracted"].exists():
        extracted = json.loads(paths["extracted"].read_text(encoding="utf-8"))
        extracted = speaker_labels.apply_speaker_names(extracted, mapping)
        markdown = render_notes.render_markdown(
            extracted, paths["extracted"], calendar_attendees=calendar_attendees
        )
        paths["notes"].write_text(markdown, encoding="utf-8")

    if paths["process_extracted"].exists():
        process_extracted = json.loads(paths["process_extracted"].read_text(encoding="utf-8"))
        process_extracted = speaker_labels.apply_speaker_names(process_extracted, mapping)
        process_markdown = render_process_doc.render_markdown(process_extracted, paths["process_extracted"])
        paths["process_notes"].write_text(process_markdown, encoding="utf-8")


@app.get("/meetings/{meeting_id}/speakers")
def get_speakers(meeting_id: int):
    conn = db.get_connection()
    try:
        row = conn.execute("SELECT source_audio FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Meeting not found")
        mapping = db.get_speaker_names(conn, meeting_id)
    finally:
        conn.close()

    paths = meeting_files.derive_paths(row[0])
    if not paths["transcript"].exists():
        raise HTTPException(404, "No transcript available for this meeting")

    transcript = json.loads(paths["transcript"].read_text(encoding="utf-8"))
    speakers = speaker_labels.distinct_speakers(transcript)
    for s in speakers:
        s["name"] = mapping.get(s["label"], "")
    return {"speakers": speakers}


class SpeakerNamesRequest(BaseModel):
    mapping: dict[str, str]  # speaker_label -> real name ("" clears that label)


@app.post("/meetings/{meeting_id}/speakers")
def set_speakers(meeting_id: int, body: SpeakerNamesRequest):
    conn = db.get_connection()
    try:
        row = conn.execute("SELECT source_audio FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Meeting not found")
        db.save_speaker_names(conn, meeting_id, body.mapping)
    finally:
        conn.close()

    paths = meeting_files.derive_paths(row[0])
    _rerender_notes_for_meeting(meeting_id, paths)
    return {"ok": True}


@app.get("/meetings/{meeting_id}/attendees")
def get_attendees(meeting_id: int):
    conn = db.get_connection()
    try:
        row = conn.execute("SELECT source_audio FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Meeting not found")
        mentioned = db.get_mentioned_attendees(conn, meeting_id)
        speaker_mapping = db.get_speaker_names(conn, meeting_id)  # label -> name
        manual = db.get_manual_attendees(conn, meeting_id)
    finally:
        conn.close()

    paths = meeting_files.derive_paths(row[0])
    detected_speakers = []
    if paths["transcript"].exists():
        transcript = json.loads(paths["transcript"].read_text(encoding="utf-8"))
        detected_speakers = speaker_labels.distinct_speakers(transcript)
    unlabeled_speakers = [s for s in detected_speakers if s["label"] not in speaker_mapping]

    linked_by_name: dict[str, list[str]] = {}
    for label, name in speaker_mapping.items():
        linked_by_name.setdefault(name, []).append(label)

    names = set(mentioned) | set(linked_by_name) | set(manual)
    attendees = [
        {"name": name, "labels": sorted(linked_by_name.get(name, []))} for name in sorted(names)
    ]

    return {"attendees": attendees, "unlabeled_speakers": unlabeled_speakers}


class AddAttendeeRequest(BaseModel):
    name: str


@app.post("/meetings/{meeting_id}/attendees")
def add_attendee(meeting_id: int, body: AddAttendeeRequest):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Name is required")

    conn = db.get_connection()
    try:
        row = conn.execute("SELECT id FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Meeting not found")
        db.add_manual_attendee(conn, meeting_id, name)
    finally:
        conn.close()

    return {"ok": True}


class LinkAttendeeRequest(BaseModel):
    name: str
    speaker_label: str


@app.post("/meetings/{meeting_id}/attendees/link")
def link_attendee(meeting_id: int, body: LinkAttendeeRequest):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Name is required")

    conn = db.get_connection()
    try:
        row = conn.execute("SELECT source_audio FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Meeting not found")
        db.save_speaker_names(conn, meeting_id, {body.speaker_label: name})
        db.remove_manual_attendee(conn, meeting_id, name)
    finally:
        conn.close()

    paths = meeting_files.derive_paths(row[0])
    _rerender_notes_for_meeting(meeting_id, paths)
    return {"ok": True}


class AskRequest(BaseModel):
    question: str
    scope: str = "all"  # "this" | "all"
    model: str | None = None  # must be in qa.ALLOWED_MODELS, else falls back to qa.MODEL


@app.post("/meetings/{meeting_id}/ask")
def ask_about_meeting(meeting_id: int, body: AskRequest):
    resolved_model = qa.resolve_model(body.model)

    if body.scope == "all":
        answer = qa.answer_across_meetings(body.question, model=resolved_model)
    else:
        conn = db.get_connection()
        try:
            row = conn.execute(
                "SELECT source_audio FROM meetings WHERE id = ?", (meeting_id,)
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Meeting not found")
            speaker_mapping = db.get_speaker_names(conn, meeting_id)
        finally:
            conn.close()

        paths = meeting_files.derive_paths(row[0])
        if not paths["transcript"].exists():
            raise HTTPException(404, "No transcript available for this meeting")

        transcript = json.loads(paths["transcript"].read_text(encoding="utf-8"))
        transcript = speaker_labels.apply_to_transcript(transcript, speaker_mapping)
        meeting_text = extract_meeting.format_transcript(transcript)
        answer = qa.answer_about_meeting(meeting_text, body.question, model=resolved_model)

    conn = db.get_connection()
    try:
        db.save_qa(conn, meeting_id, body.scope, body.question, answer, resolved_model)
    finally:
        conn.close()

    return {"answer": answer, "model": resolved_model}


# Registered last so it doesn't shadow the API routes above.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
