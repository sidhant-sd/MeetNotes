# MeetNotes

Local-first meeting assistant for Windows. Records system + mic audio, transcribes
(faster-whisper locally, or Gemini), identifies speakers, extracts structured notes
and action items with Gemini (Vertex AI), stores everything in SQLite + ChromaDB,
and offers a local web UI with Q&A over past meetings and optional Microsoft Graph
calendar matching.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # then fill in values
gcloud auth application-default login
```

Speaker diarization models (sherpa-onnx) are not included; place them under `models/diarization/`.

## Run

```powershell
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Use a single worker (state is in-memory).

## Layout

- `server.py` - FastAPI backend and API
- `capture_audio.py` - WASAPI loopback + mic recording
- `transcribe_local.py` / `transcribe_gemini.py` - transcription
- `extract_meeting.py`, `pipeline.py` - note extraction pipeline
- `db.py`, `vector_store.py`, `qa.py` - storage and Q&A
- `graph_auth.py`, `calendar_lookup.py` - Microsoft Graph calendar
- `static/` - web UI

Recordings, databases and credentials are git-ignored and never committed.
