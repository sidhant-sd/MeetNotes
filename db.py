"""
Phase 5: structured cross-meeting storage (SQLite).

Stores each meeting's extracted JSON (from extract_meeting.py) as normalized
rows so queries like "all open action items for [person]" are plain SQL,
not something an LLM has to re-derive every time.
"""

import re
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "meetnotes.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meetings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_audio TEXT NOT NULL,
    meeting_title TEXT,
    date_mentioned TEXT,
    recorded_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attendees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    decision TEXT NOT NULL,
    context TEXT,
    raised_by TEXT
);

CREATE TABLE IF NOT EXISTS action_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    task TEXT NOT NULL,
    owner TEXT,
    due_date TEXT,
    raised_by TEXT
);

CREATE TABLE IF NOT EXISTS open_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    question TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    topic TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qa_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    scope TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_attendees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS speaker_names (
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    speaker_label TEXT NOT NULL,
    display_name TEXT NOT NULL,
    PRIMARY KEY (meeting_id, speaker_label)
);

CREATE TABLE IF NOT EXISTS manual_attendees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meeting_id INTEGER NOT NULL REFERENCES meetings(id),
    name TEXT NOT NULL
);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    """CREATE TABLE IF NOT EXISTS won't add new columns to a table that
    already existed on disk before the column was introduced — patch those
    in by hand, guarded so it's a no-op once already applied."""
    qa_cols = [row[1] for row in conn.execute("PRAGMA table_info(qa_history)").fetchall()]
    if "model" not in qa_cols:
        conn.execute("ALTER TABLE qa_history ADD COLUMN model TEXT")
        conn.commit()

    meeting_cols = [row[1] for row in conn.execute("PRAGMA table_info(meetings)").fetchall()]
    if "calendar_subject" not in meeting_cols:
        conn.execute("ALTER TABLE meetings ADD COLUMN calendar_subject TEXT")
        conn.commit()

_FILENAME_TS_RE = re.compile(r"meeting_(\d{8})_(\d{6})")


def parse_recorded_at(source_audio: str) -> str | None:
    """Recover the real capture timestamp from the meeting_YYYYMMDD_HHMMSS.wav
    filename convention — more reliable than trusting an LLM to know the
    real-world date from audio content alone."""
    match = _FILENAME_TS_RE.search(source_audio)
    if not match:
        return None
    dt = datetime.strptime(match.group(1) + match.group(2), "%Y%m%d%H%M%S")
    return dt.isoformat()


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def insert_meeting(conn: sqlite3.Connection, extracted: dict, source_audio: str) -> int:
    recorded_at = parse_recorded_at(source_audio)
    cur = conn.execute(
        "INSERT INTO meetings (source_audio, meeting_title, date_mentioned, recorded_at, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            source_audio,
            extracted.get("meeting_title"),
            extracted.get("date"),
            recorded_at,
            datetime.now().isoformat(),
        ),
    )
    meeting_id = cur.lastrowid

    for name in extracted.get("attendees_mentioned") or []:
        conn.execute(
            "INSERT INTO attendees (meeting_id, name) VALUES (?, ?)", (meeting_id, name)
        )

    for d in extracted.get("decisions") or []:
        conn.execute(
            "INSERT INTO decisions (meeting_id, decision, context, raised_by) VALUES (?, ?, ?, ?)",
            (meeting_id, d["decision"], d.get("context"), d.get("raised_by")),
        )

    for a in extracted.get("action_items") or []:
        conn.execute(
            "INSERT INTO action_items (meeting_id, task, owner, due_date, raised_by) "
            "VALUES (?, ?, ?, ?, ?)",
            (meeting_id, a["task"], a.get("owner"), a.get("due_date"), a.get("raised_by")),
        )

    for q in extracted.get("open_questions") or []:
        conn.execute(
            "INSERT INTO open_questions (meeting_id, question) VALUES (?, ?)", (meeting_id, q)
        )

    for t in extracted.get("topics_discussed") or []:
        conn.execute("INSERT INTO topics (meeting_id, topic) VALUES (?, ?)", (meeting_id, t))

    conn.commit()
    return meeting_id


def save_qa(
    conn: sqlite3.Connection, meeting_id: int, scope: str, question: str, answer: str, model: str
) -> None:
    conn.execute(
        "INSERT INTO qa_history (meeting_id, scope, question, answer, model, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (meeting_id, scope, question, answer, model, datetime.now().isoformat()),
    )
    conn.commit()


def get_qa_history(conn: sqlite3.Connection, meeting_id: int) -> list[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "SELECT scope, question, answer, model, created_at FROM qa_history WHERE meeting_id = ? ORDER BY id",
        (meeting_id,),
    )
    return cur.fetchall()


def save_calendar_attendees(
    conn: sqlite3.Connection, meeting_id: int, subject: str, attendees: list[str]
) -> None:
    conn.execute("UPDATE meetings SET calendar_subject = ? WHERE id = ?", (subject, meeting_id))
    for name in attendees:
        conn.execute(
            "INSERT INTO calendar_attendees (meeting_id, name) VALUES (?, ?)", (meeting_id, name)
        )
    conn.commit()


def get_calendar_attendees(conn: sqlite3.Connection, meeting_id: int) -> list[str]:
    cur = conn.execute(
        "SELECT name FROM calendar_attendees WHERE meeting_id = ? ORDER BY id", (meeting_id,)
    )
    return [row[0] for row in cur.fetchall()]


def save_speaker_names(conn: sqlite3.Connection, meeting_id: int, mapping: dict[str, str]) -> None:
    """mapping represents the full desired state for the labels it contains:
    a non-empty name upserts, an empty/whitespace name clears that label
    back to unlabeled (deletes the row) rather than storing a blank name."""
    for label, name in mapping.items():
        name = (name or "").strip()
        if name:
            conn.execute(
                "INSERT INTO speaker_names (meeting_id, speaker_label, display_name) VALUES (?, ?, ?) "
                "ON CONFLICT(meeting_id, speaker_label) DO UPDATE SET display_name = excluded.display_name",
                (meeting_id, label, name),
            )
        else:
            conn.execute(
                "DELETE FROM speaker_names WHERE meeting_id = ? AND speaker_label = ?",
                (meeting_id, label),
            )
    conn.commit()


def get_speaker_names(conn: sqlite3.Connection, meeting_id: int) -> dict[str, str]:
    cur = conn.execute(
        "SELECT speaker_label, display_name FROM speaker_names WHERE meeting_id = ?", (meeting_id,)
    )
    return {row[0]: row[1] for row in cur.fetchall()}


def get_mentioned_attendees(conn: sqlite3.Connection, meeting_id: int) -> list[str]:
    """Names the LLM picked up from self-identification in speech during
    extraction (extracted.attendees_mentioned) -- distinct from speaker_names
    (manually linked to a diarization label) and manual_attendees (typed in
    by hand, not yet linked to anything)."""
    cur = conn.execute(
        "SELECT name FROM attendees WHERE meeting_id = ? ORDER BY id", (meeting_id,)
    )
    return [row[0] for row in cur.fetchall()]


def add_manual_attendee(conn: sqlite3.Connection, meeting_id: int, name: str) -> None:
    exists = conn.execute(
        "SELECT 1 FROM manual_attendees WHERE meeting_id = ? AND name = ?", (meeting_id, name)
    ).fetchone()
    if not exists:
        conn.execute(
            "INSERT INTO manual_attendees (meeting_id, name) VALUES (?, ?)", (meeting_id, name)
        )
        conn.commit()


def get_manual_attendees(conn: sqlite3.Connection, meeting_id: int) -> list[str]:
    cur = conn.execute(
        "SELECT name FROM manual_attendees WHERE meeting_id = ? ORDER BY id", (meeting_id,)
    )
    return [row[0] for row in cur.fetchall()]


def remove_manual_attendee(conn: sqlite3.Connection, meeting_id: int, name: str) -> None:
    conn.execute(
        "DELETE FROM manual_attendees WHERE meeting_id = ? AND name = ?", (meeting_id, name)
    )
    conn.commit()


def action_items_for_owner(conn: sqlite3.Connection, owner_query: str) -> list[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        """
        SELECT m.meeting_title, m.recorded_at, a.task, a.due_date, a.owner
        FROM action_items a
        JOIN meetings m ON m.id = a.meeting_id
        WHERE a.owner LIKE ?
        ORDER BY m.recorded_at
        """,
        (f"%{owner_query}%",),
    )
    return cur.fetchall()
