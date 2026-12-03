"""
Normalized transcript schema shared by both Phase 2 transcription paths
(faster-whisper+sherpa-onnx, and Gemini) so Phase 3 extraction doesn't need
to care which one produced its input.

Shape:
{
  "source_audio": "path/to/meeting_....wav",
  "engine": "faster-whisper+sherpa-onnx" | "gemini",
  "duration_s": 123.4,
  "segments": [
    {"start": 0.0, "end": 3.2, "speaker": "SPEAKER_00" | null, "text": "..."}
  ]
}
"""

import json
from pathlib import Path


def build_transcript(source_audio: str, engine: str, duration_s: float, segments: list) -> dict:
    return {
        "source_audio": source_audio,
        "engine": engine,
        "duration_s": duration_s,
        "segments": segments,
    }


def save_transcript(transcript: dict, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(transcript, f, indent=2, ensure_ascii=False)
