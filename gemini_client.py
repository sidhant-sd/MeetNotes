"""
Shared Gemini client construction, used by both transcribe_gemini.py (Phase 2,
Path B) and extract_meeting.py (Phase 3).

Two auth modes, tried in this order:
  1. Gemini Developer API key: GEMINI_API_KEY or GOOGLE_API_KEY.
  2. Vertex AI + Application Default Credentials: GOOGLE_GENAI_USE_VERTEXAI=True,
     GOOGLE_CLOUD_PROJECT, optionally GOOGLE_CLOUD_LOCATION (default us-central1).
     Requires `gcloud auth application-default login` to have been run.
     This org's Cloud policy disallows API keys entirely, making this the
     only viable option here — see DEVLOG.md for the full setup trail.
"""

import os

from google import genai


def build_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if api_key:
        return genai.Client(api_key=api_key)

    use_vertex = os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("true", "1")
    project = os.environ.get("GOOGLE_CLOUD_PROJECT")
    if use_vertex and project:
        location = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1")
        return genai.Client(vertexai=True, project=project, location=location)

    raise RuntimeError(
        "No Gemini credentials found. Set GEMINI_API_KEY/GOOGLE_API_KEY, or set "
        "GOOGLE_GENAI_USE_VERTEXAI=True + GOOGLE_CLOUD_PROJECT and run "
        "`gcloud auth application-default login` for Vertex AI + ADC."
    )
