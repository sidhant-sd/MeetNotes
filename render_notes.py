"""
Phase 4: Notes output.

Renders extracted meeting JSON (from extract_meeting.py) into a clean,
readable markdown notes file: a short summary up top, decisions/topics/open
questions in the middle, action items as a table at the very end. Markdown
chosen over docx — no extra dependency, and it's just as easy to paste into
an email/chat/wiki.

Usage:
    python render_notes.py recordings/meeting_..._extracted.json
"""

import argparse
import json
from datetime import datetime
from pathlib import Path


def render_markdown(data: dict, source_path: Path, calendar_attendees: list | None = None) -> str:
    lines = []

    title = data.get("meeting_title") or "Untitled meeting"
    lines.append(f"# {title}")
    lines.append("")

    date = data.get("date")
    attendees = data.get("attendees_mentioned") or []
    lines.append(f"**Date:** {date if date else 'Not specified'}  ")
    lines.append(f"**Attendees:** {', '.join(attendees) if attendees else 'Not specified'}  ")
    if calendar_attendees:
        lines.append(f"**Invited (calendar):** {', '.join(calendar_attendees)}")
    lines.append("")

    lines.append("## Summary")
    summary = data.get("summary")
    lines.append(summary if summary else "_No summary available._")
    lines.append("")

    lines.append("## Decisions")
    decisions = data.get("decisions") or []
    if decisions:
        for d in decisions:
            raised_by = f" (raised by {d['raised_by']})" if d.get("raised_by") else ""
            lines.append(f"- **{d['decision']}** — {d['context']}{raised_by}")
    else:
        lines.append("_No decisions recorded._")
    lines.append("")

    lines.append("## Topics Discussed")
    topics = data.get("topics_discussed") or []
    if topics:
        for t in topics:
            lines.append(f"- {t}")
    else:
        lines.append("_None recorded._")
    lines.append("")

    lines.append("## Open Questions")
    questions = data.get("open_questions") or []
    if questions:
        for q in questions:
            lines.append(f"- {q}")
    else:
        lines.append("_None recorded._")
    lines.append("")

    lines.append("## Action Items")
    action_items = data.get("action_items") or []
    if action_items:
        lines.append("| Task | Owner | Due |")
        lines.append("|---|---|---|")
        for a in action_items:
            owner = a.get("owner") or "—"
            due = a.get("due_date") or "—"
            lines.append(f"| {a['task']} | {owner} | {due} |")
    else:
        lines.append("_No action items recorded._")
    lines.append("")

    lines.append("---")
    lines.append(f"_Generated {datetime.now().strftime('%Y-%m-%d %H:%M')} from `{source_path.name}`._")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Render extracted meeting JSON into a markdown notes file."
    )
    parser.add_argument("extracted_path", type=Path)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    data = json.loads(args.extracted_path.read_text(encoding="utf-8"))
    markdown = render_markdown(data, args.extracted_path)

    out_path = args.out or args.extracted_path.with_name(
        args.extracted_path.stem.replace("_extracted", "") + "_notes.md"
    )
    out_path.write_text(markdown, encoding="utf-8")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
