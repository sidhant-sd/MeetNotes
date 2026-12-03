"""
Renders extracted process-documentation JSON (from extract_process_doc.py)
into a markdown runbook: one section per manual process, in order, with
ordered steps, tools, preconditions, expected result, and the edge-case /
automation-notes fields that make this useful for scoping automation work.
Structurally different from render_notes.py's decisions/action-items layout
on purpose — this content is procedural, not decisional.

Usage:
    python render_process_doc.py recordings/meeting_..._process_extracted.json
"""

import argparse
import json
from datetime import datetime
from pathlib import Path


def render_markdown(data: dict, source_path: Path) -> str:
    lines = []

    title = data.get("meeting_title") or "Untitled process walkthrough"
    lines.append(f"# {title}")
    lines.append("")

    date = data.get("date")
    presenters = data.get("presenters_mentioned") or []
    lines.append(f"**Date:** {date if date else 'Not specified'}  ")
    lines.append(f"**Presenters:** {', '.join(presenters) if presenters else 'Not specified'}")
    lines.append("")

    lines.append("## Summary")
    summary = data.get("summary")
    lines.append(summary if summary else "_No summary available._")
    lines.append("")

    lines.append("## Test Procedures")
    procedures = data.get("procedures") or []
    if procedures:
        for i, p in enumerate(procedures, start=1):
            name = p.get("process_name") or f"Process {i}"
            performed_by = p.get("performed_by")
            heading = f"### {i}. {name}"
            if performed_by:
                heading += f" — performed by {performed_by}"
            lines.append(heading)
            lines.append("")

            objective = p.get("objective")
            if objective:
                lines.append(f"**Objective:** {objective}")
                lines.append("")

            tools = p.get("tools_used") or []
            if tools:
                lines.append(f"**Tools used:** {', '.join(tools)}")
                lines.append("")

            preconditions = p.get("preconditions") or []
            if preconditions:
                lines.append("**Preconditions / Inputs:**")
                for pc in preconditions:
                    lines.append(f"- {pc}")
                lines.append("")

            steps = p.get("steps") or []
            lines.append("**Steps:**")
            if steps:
                for j, s in enumerate(steps, start=1):
                    lines.append(f"{j}. {s}")
            else:
                lines.append("_No steps recorded._")
            lines.append("")

            expected = p.get("expected_result")
            if expected:
                lines.append(f"**Expected Result:** {expected}")
                lines.append("")

            edge_cases = p.get("edge_cases_or_pain_points") or []
            if edge_cases:
                lines.append("**Edge Cases / Pain Points:**")
                for e in edge_cases:
                    lines.append(f"- {e}")
                lines.append("")

            automation_notes = p.get("automation_notes")
            if automation_notes:
                lines.append(f"**Automation Notes:** {automation_notes}")
                lines.append("")

            lines.append("---")
            lines.append("")
    else:
        lines.append("_No procedures recorded._")
        lines.append("")

    lines.append("## Cross-Cutting Observations")
    cross_cutting = data.get("cross_cutting_observations") or []
    if cross_cutting:
        for c in cross_cutting:
            lines.append(f"- {c}")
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

    lines.append("---")
    lines.append(f"_Generated {datetime.now().strftime('%Y-%m-%d %H:%M')} from `{source_path.name}`._")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Render extracted process-documentation JSON into a markdown runbook."
    )
    parser.add_argument("extracted_path", type=Path)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    data = json.loads(args.extracted_path.read_text(encoding="utf-8"))
    markdown = render_markdown(data, args.extracted_path)

    out_path = args.out or args.extracted_path.with_name(
        args.extracted_path.stem.replace("_process_extracted", "") + "_process_notes.md"
    )
    out_path.write_text(markdown, encoding="utf-8")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
