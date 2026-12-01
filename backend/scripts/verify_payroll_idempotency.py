"""Run the decision path twice against a real payroll service and prove it converges.

Uses the hand-written extractions (no model) so the check is deterministic. Resets payroll first,
and refuses to reset anything that is not on localhost.

    python -m scripts.verify_payroll_idempotency   (from backend/, mock systems running)
"""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from app.clients import PayrollClient
from app.config import Settings
from app.payroll_writer import LIVE
from app.pipeline import ApiSnapshot, collect, process
from tests.golden.extractions import FixtureReader

ROOT = Path(__file__).resolve().parents[2]


def live(payroll):
    return [s for s in payroll.absences() if s["status"] in LIVE]


def main() -> int:
    s0 = Settings(data_dir=ROOT / "data", period="2026-10")
    host = urlparse(s0.payroll_url).hostname
    if host not in ("localhost", "127.0.0.1"):
        print(f"refusing to reset payroll at {host}")
        return 2
    payroll = PayrollClient(s0)
    r = payroll.http.post("/v1/admin/reset")
    assert r.status_code == 200, r.text
    snap = collect(s0, payroll)

    runs = []
    for i in (1, 2):
        out = Path(tempfile.mkdtemp(prefix=f"run{i}-"))
        s = Settings(data_dir=ROOT / "data", output_dir=out, period="2026-10", payroll_mode="live")
        res = process(s, snap, FixtureReader(), payroll)
        subs = live(payroll)
        all_subs = payroll.absences()
        written = [x for x in res.submissions if x.decision == "written"]
        per_absence = Counter((x["employee_id"], x["date"]) for x in subs)
        audit = [json.loads(l) for l in (out / "payroll_audit.jsonl").read_text().splitlines()]
        runs.append({
            "run": i,
            "written": len(written),
            "held": len(res.submissions) - len(written),
            "live_in_payroll": len(subs),
            "all_in_payroll": len(all_subs),
            "absences_with_more_than_one_live": sum(1 for v in per_absence.values() if v > 1),
            "posts_sent": sum(1 for a in audit if a["action"] == "post"),
            "post_errors": sum(1 for a in audit if a["action"] == "post_result" and a["status"] != 202),
            "recovered_after_error": sum(1 for a in audit if a["action"] == "recovered_after_error"),
            "voids": sum(1 for a in audit if a["action"] == "void"),
            "final_status": dict(Counter(x.final_status for x in written)),
            "ids_match_payroll": {x.submission_id for x in written} == {x["submission_id"] for x in subs},
            "orphans_reported": sum(1 for e in res.exceptions.rows if "earlier submission of ours" in e.issue),
            "longest_note_kept": max(len(x.get("note") or "") for x in subs) if subs else 0,
        })
        print(json.dumps(runs[-1]))

    first, second = runs
    checks = {
        "every written absence has exactly one live submission": first["absences_with_more_than_one_live"] == 0
        and first["live_in_payroll"] == first["written"],
        "submission ids in the output are the live ones": first["ids_match_payroll"] and second["ids_match_payroll"],
        "second run posts nothing": second["posts_sent"] == 0,
        "second run leaves payroll unchanged": second["all_in_payroll"] == first["all_in_payroll"]
        and second["live_in_payroll"] == first["live_in_payroll"],
        "every written absence ends POSTED": set(first["final_status"]) == {"POSTED"},
        "no absence of ours is reported as an orphan on either run": first["orphans_reported"] == 0
        and second["orphans_reported"] == 0,
    }
    for name, ok in checks.items():
        print(("PASS " if ok else "FAIL ") + name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
