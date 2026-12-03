"""
Microsoft Graph auth for the calendar-attendee lookup feature. Public client
(PKCE) app — no client secret to manage. Browser-based authorization code
flow: the web UI's "Connect Calendar" button sends the user to Microsoft's
login page, which redirects back to server.py's /auth/callback with a code.

Every function here degrades to returning None/no-op on failure — this
feature is additive, and must never block the core recording/transcription
pipeline for a user who hasn't connected (or can't connect) their calendar.
"""

import os
from pathlib import Path

import msal

TOKEN_CACHE_PATH = Path(__file__).parent / "graph_token_cache.bin"
REDIRECT_URI = "http://localhost:8000/auth/callback"
SCOPES = ["Calendars.Read"]


def _load_cache() -> msal.SerializableTokenCache:
    cache = msal.SerializableTokenCache()
    if TOKEN_CACHE_PATH.exists():
        cache.deserialize(TOKEN_CACHE_PATH.read_text(encoding="utf-8"))
    return cache


def _save_cache(cache: msal.SerializableTokenCache) -> None:
    if cache.has_state_changed:
        TOKEN_CACHE_PATH.write_text(cache.serialize(), encoding="utf-8")


def _build_app(cache: msal.SerializableTokenCache) -> msal.PublicClientApplication | None:
    client_id = os.environ.get("MS_GRAPH_CLIENT_ID")
    tenant_id = os.environ.get("MS_GRAPH_TENANT_ID")
    if not client_id or not tenant_id:
        return None
    return msal.PublicClientApplication(
        client_id,
        authority=f"https://login.microsoftonline.com/{tenant_id}",
        token_cache=cache,
    )


def get_auth_url() -> str | None:
    app = _build_app(_load_cache())
    if app is None:
        return None
    return app.get_authorization_request_url(SCOPES, redirect_uri=REDIRECT_URI)


def exchange_code(code: str) -> bool:
    cache = _load_cache()
    app = _build_app(cache)
    if app is None:
        return False
    result = app.acquire_token_by_authorization_code(code, SCOPES, redirect_uri=REDIRECT_URI)
    _save_cache(cache)
    return "access_token" in result


def get_access_token() -> str | None:
    try:
        cache = _load_cache()
        app = _build_app(cache)
        if app is None:
            return None
        accounts = app.get_accounts()
        if not accounts:
            return None
        result = app.acquire_token_silent(SCOPES, account=accounts[0])
        _save_cache(cache)
        if result and "access_token" in result:
            return result["access_token"]
        return None
    except Exception:
        return None
