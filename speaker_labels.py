"""
Manual speaker-label -> real-name resolution (the speaker-names backlog's
Option 3), built because Option 1 (Microsoft Graph Calendar) is blocked on
an unapproved permission grant.

Deliberately never mutates the pipeline's original transcript/extracted/
process_extracted JSON files on disk -- the speaker_names DB table is the
single source of truth for the current name mapping, applied fresh onto a
copy of those originals every time notes are (re-)rendered. That makes
labeling, relabeling, and clearing a name all idempotent: correcting a typo
just means saving a new mapping and re-rendering from the untouched
originals again, never patching already-patched text.
"""

import copy
import re


def distinct_speakers(transcript: dict, sample_len: int = 100) -> list[dict]:
    """Distinct diarization speaker labels in a transcript, each paired with
    a short sample utterance so a human can tell them apart in the UI."""
    samples: dict[str, str] = {}
    for seg in transcript.get("segments", []):
        label = seg.get("speaker")
        if not label:
            continue
        text = (seg.get("text") or "").strip()
        if label not in samples and text:
            samples[label] = text[:sample_len]
    return [{"label": label, "sample": samples.get(label, "")} for label in sorted(samples)]


def apply_speaker_names(obj, mapping: dict[str, str]):
    """Recursively substitutes SPEAKER_NN tokens for real names throughout a
    JSON-like structure (dict/list/str), e.g. an extracted-notes JSON where
    an LLM referred to an unidentified speaker by their diarization label
    (in raised_by/performed_by/summary text/etc.). Longest labels first and
    word-bounded, as cheap insurance against one label being a substring of
    another in free text."""
    if not mapping:
        return obj

    if isinstance(obj, dict):
        return {k: apply_speaker_names(v, mapping) for k, v in obj.items()}
    if isinstance(obj, list):
        return [apply_speaker_names(v, mapping) for v in obj]
    if isinstance(obj, str):
        result = obj
        for label in sorted(mapping, key=len, reverse=True):
            result = re.sub(rf"\b{re.escape(label)}\b", mapping[label], result)
        return result
    return obj


def apply_to_transcript(transcript: dict, mapping: dict[str, str]) -> dict:
    """Swaps segments[].speaker (an exact label, not free text) for the
    mapped real name -- used for Q&A over the raw transcript."""
    if not mapping:
        return transcript
    patched = copy.deepcopy(transcript)
    for seg in patched.get("segments", []):
        label = seg.get("speaker")
        if label in mapping:
            seg["speaker"] = mapping[label]
    return patched
