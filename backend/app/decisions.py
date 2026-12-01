"""output/decisions_log.md: the standing interpretation decisions, then what this run's data conflicted on."""

from collections import defaultdict
from pathlib import Path

STANDING = Path(__file__).resolve().parent.parent / "docs" / "decisions.md"


def _group(issue: str) -> str:
    """Collapse per-record wording into a conflict type, e.g. 'duplicate report of E10020 ...' -> 'duplicate report'."""
    for key in ("duplicate report", "confirmation of the earlier call-out", "held for review", "not an absence",
                "coverage line has no posting reference", "differs from agreement client", "budget",
                "not in effect", "not updated for approved transfer", "PENDING", "does not match", "inactive duplicate",
                "time clock site", "billed", "clock-in missing", "clock-out missing", "finance site map"):
        if key.lower() in issue.lower():
            return key
    return issue.split(":")[0][:60]


def write_decisions_log(r, path: Path) -> None:
    lines = ["# Decisions log", ""]
    if STANDING.exists():
        lines += [STANDING.read_text(encoding="utf-8").strip(), ""]
    lines += [f"## Conflicts found in this run's data (period {r.settings.period})", "",
              "Each row of output/exceptions.csv is one instance; this groups them by kind.", ""]
    groups = defaultdict(list)
    for row in r.exceptions.rows:
        groups[_group(row.issue)].append(row)
    for kind, rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"### {kind} ({len(rows)})")
        for row in rows[:5]:
            lines.append(f"- `{row.source}` `{row.record_ref}`: {row.issue}. Decision: {row.action_taken} "
                         f"(confidence {row.confidence}).")
        if len(rows) > 5:
            lines.append(f"- and {len(rows) - 5} more in exceptions.csv")
        lines.append("")
    held = [s for s in r.submissions if s.decision == "held_for_review"]
    lines += [f"## Absences held for review ({len(held)})", ""]
    for s in held:
        lines.append(f"- {s.event.message.source} {s.event.message.ref}: {s.reason}")
    lines.append("")
    lines += ["## Tie-outs", "", "| check | scope | left | right | diff | ok |", "|---|---|---|---|---|---|"]
    for t in r.ties:
        row = t.row()
        lines.append(f"| {row['check']} | {row['scope']} | {row['left_label']} {row['left']} | "
                     f"{row['right_label']} {row['right']} | {row['diff']} | {'yes' if row['ok'] else 'NO'} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
