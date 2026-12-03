"""
Shared helper for deriving a meeting's companion file paths from its source
WAV path, following the naming convention established across the pipeline:
meeting_TS.wav -> meeting_TS_local.json / _gemini.json -> _extracted.json -> _notes.md.

Used by server.py (meeting detail view, Q&A "this meeting" scope).
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).parent


def derive_paths(source_audio: str) -> dict:
    """source_audio is the (possibly relative) path stored in the DB's
    meetings.source_audio column. Resolved against PROJECT_ROOT rather than
    the current working directory, since that isn't guaranteed to match."""
    wav_path = Path(source_audio)
    if not wav_path.is_absolute():
        wav_path = PROJECT_ROOT / wav_path

    stem = wav_path.stem
    local_path = wav_path.with_name(stem + "_local.json")
    gemini_path = wav_path.with_name(stem + "_gemini.json")
    transcript_path = local_path if local_path.exists() else gemini_path

    return {
        "wav": wav_path,
        "transcript": transcript_path,
        "extracted": wav_path.with_name(stem + "_extracted.json"),
        "notes": wav_path.with_name(stem + "_notes.md"),
        "process_extracted": wav_path.with_name(stem + "_process_extracted.json"),
        "process_notes": wav_path.with_name(stem + "_process_notes.md"),
    }
