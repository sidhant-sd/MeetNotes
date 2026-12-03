"""
Phase 2, Path B: send the raw meeting WAV directly to Gemini, prompted to
transcribe with speaker turns and timestamps, using response_schema for
guaranteed structured JSON output (no hand-rolled parsing).

Two auth modes, tried in this order:
  1. Gemini Developer API key: GEMINI_API_KEY or GOOGLE_API_KEY.
  2. Vertex AI + Application Default Credentials: GOOGLE_GENAI_USE_VERTEXAI=True,
     GOOGLE_CLOUD_PROJECT, optionally GOOGLE_CLOUD_LOCATION (default us-central1).
     Requires `gcloud auth application-default login` to have been run.
     Org policy may disallow API keys entirely, making this the only option.

The two modes need different upload paths: the Files API (client.files.upload)
only exists on the Gemini Developer backend and raises under Vertex AI, so
Vertex AI mode instead inlines the WAV bytes directly into the request.

Usage:
    python transcribe_gemini.py recordings/meeting_20260818_142742.wav
"""

import argparse
import json
import wave
from pathlib import Path

from google.genai import types

from gemini_client import build_client
from transcript_schema import build_transcript, save_transcript

MODEL = "gemini-2.5-flash"

SEGMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number", "description": "Segment start time in seconds"},
                    "end": {"type": "number", "description": "Segment end time in seconds"},
                    "speaker": {
                        "type": "string",
                        "description": "Speaker label, e.g. SPEAKER_00. Label distinct voices consistently; do not guess real names.",
                    },
                    "text": {"type": "string"},
                },
                "required": ["start", "end", "speaker", "text"],
            },
        }
    },
    "required": ["segments"],
}

PROMPT = (
    "Transcribe this meeting recording verbatim. Split it into segments by "
    "speaker turn. Label distinct speakers consistently as SPEAKER_00, "
    "SPEAKER_01, etc. (do not guess real names). Give start and end time "
    "in seconds for each segment."
)


def wav_duration_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / wf.getframerate()


def transcribe(wav_path: Path, model: str = MODEL) -> dict:
    client = build_client()

    if client.vertexai:
        print(f"Inlining {wav_path} for Vertex AI (ADC)...")
        audio_content = types.Part.from_bytes(data=wav_path.read_bytes(), mime_type="audio/wav")
    else:
        print(f"Uploading {wav_path} to Gemini Files API...")
        audio_content = client.files.upload(file=str(wav_path))

    print(f"Requesting transcription from {model}...")
    response = client.models.generate_content(
        model=model,
        contents=[audio_content, PROMPT],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=SEGMENT_SCHEMA,
        ),
    )

    result = json.loads(response.text)
    segments = [
        {
            "start": round(float(s["start"]), 2),
            "end": round(float(s["end"]), 2),
            "speaker": s["speaker"],
            "text": s["text"].strip(),
        }
        for s in result["segments"]
    ]

    duration_s = wav_duration_seconds(wav_path)
    return build_transcript(str(wav_path), "gemini", duration_s, segments)


def main():
    parser = argparse.ArgumentParser(description="Transcribe a meeting WAV via Gemini.")
    parser.add_argument("wav_path", type=Path)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    transcript = transcribe(args.wav_path, args.model)

    out_path = args.out or args.wav_path.with_name(args.wav_path.stem + "_gemini.json")
    save_transcript(transcript, out_path)
    print(f"Wrote {out_path}")
    for seg in transcript["segments"]:
        print(f"[{seg['start']:.2f}-{seg['end']:.2f}] {seg['speaker']}: {seg['text']}")


if __name__ == "__main__":
    main()
