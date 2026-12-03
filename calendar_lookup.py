"""
Finds the calendar event a recording overlaps with, and returns its subject
+ invited-attendee names. Entirely best-effort: returns None on anything
from "not connected" to "ambiguous match" to a network error — callers
treat None as "no calendar data available" and carry on unaffected.
"""

from datetime import datetime, timedelta, timezone

import requests

import graph_auth

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
QUERY_PADDING = timedelta(minutes=15)


def find_matching_event(start_utc: datetime, end_utc: datetime) -> dict | None:
    token = graph_auth.get_access_token()
    if token is None:
        return None

    try:
        window_start = (start_utc - QUERY_PADDING).strftime("%Y-%m-%dT%H:%M:%S")
        window_end = (end_utc + QUERY_PADDING).strftime("%Y-%m-%dT%H:%M:%S")

        response = requests.get(
            f"{GRAPH_BASE}/me/calendarView",
            params={"startDateTime": window_start, "endDateTime": window_end},
            headers={
                "Authorization": f"Bearer {token}",
                "Prefer": 'outlook.timezone="UTC"',
            },
            timeout=10,
        )
        response.raise_for_status()
        events = response.json().get("value", [])
    except Exception:
        return None

    overlapping = []
    for event in events:
        try:
            event_start = _parse_graph_datetime(event["start"]["dateTime"])
            event_end = _parse_graph_datetime(event["end"]["dateTime"])
        except (KeyError, ValueError):
            continue
        if event_start < end_utc and event_end > start_utc:
            overlapping.append(event)

    if len(overlapping) != 1:
        return None

    event = overlapping[0]
    attendees = [
        a["emailAddress"]["name"]
        for a in event.get("attendees", [])
        if a.get("emailAddress", {}).get("name")
    ]
    return {"subject": event.get("subject") or "Untitled event", "attendees": attendees}


def _parse_graph_datetime(value: str) -> datetime:
    # Graph returns "2026-09-02T15:00:00.0000000" (no timezone suffix, but
    # we requested Prefer: outlook.timezone="UTC" so this is already UTC).
    # Attach tzinfo explicitly so this compares against our timezone-aware
    # start_utc/end_utc without Python raising naive-vs-aware TypeErrors.
    return datetime.fromisoformat(value.split(".")[0]).replace(tzinfo=timezone.utc)
