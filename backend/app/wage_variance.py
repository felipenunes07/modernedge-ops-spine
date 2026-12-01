"""Explain wage estimate variances using the approved transfers in the stored run."""

from datetime import date
from decimal import Decimal


# The resolver stores a dated destination and, when known, an undated origin from the PAF.
# For subsequent transfers, the previous dated assignment is the employee's actual origin.
APPLIED_TRANSFERS = """
SELECT e.id AS employee_id, p.ref AS form_ref, move.change->>'effective' AS effective,
       previous.building AS origin, move.change->>'building' AS destination
FROM employee e
CROSS JOIN LATERAL jsonb_array_elements(e.home_changes) AS move(change)
JOIN source_record p ON p.source = 'paf' AND 'personnel_action_forms/' || p.ref = move.change->>'source'
JOIN LATERAL (
    SELECT h.change->>'building' AS building
    FROM jsonb_array_elements(e.home_changes) WITH ORDINALITY AS h(change, seq)
    WHERE (h.change->>'effective' < move.change->>'effective')
       OR (h.change->>'effective' IS NULL AND h.change->>'source' = move.change->>'source')
    ORDER BY h.change->>'effective' DESC NULLS LAST, h.seq DESC
    LIMIT 1
) AS previous ON true
WHERE e.employment_type = 'PERMANENT' AND left(move.change->>'effective', 7) = %s
ORDER BY effective, employee_id, form_ref
"""


def explain_wage_checks(ties, period, query):
    checks = {t["scope"]: t for t in ties if t["check"] == "labor vs workforce" and not t["exact"]}
    if not any(not t["ok"] for t in checks.values()):
        return ties
    staff = {scope: {r["ref"] for r in t["refs"] if r["source"] == "employee"} for scope, t in checks.items()}
    ledger = {scope: [r for r in t["refs"] if r["source"] == "gl_line"] for scope, t in checks.items()}
    for move in query(APPLIED_TRANSFERS, [period]):
        old, new = move["origin"], move["destination"]
        if old not in checks or new not in checks or (checks[old]["ok"] and checks[new]["ok"]):
            continue
        if Decimal(checks[old]["diff"]) <= 0 or Decimal(checks[new]["diff"]) >= 0:
            continue
        if not ledger[old] or not ledger[new] or move["employee_id"] not in staff[old] & staff[new]:
            continue
        item = {"origin": old, "destination": new, "effective": move["effective"],
                "origin_difference": checks[old]["diff"], "destination_difference": checks[new]["diff"],
                "refs": [{"source": "paf", "ref": move["form_ref"]}, {"source": "employee", "ref": move["employee_id"]}]}
        for scope, counterpart in ((old, new), (new, old)):
            context = checks[scope].setdefault("wage_variance", {"transfers": [], "ledger_refs": []})
            context["transfers"].append(item)
            refs = context["ledger_refs"] + ledger[scope] + ledger[counterpart]
            context["ledger_refs"] = list({ref["ref"]: ref for ref in refs}.values())
    for check in checks.values():
        context = check.get("wage_variance")
        if context:
            transfers = context["transfers"]
            if len(transfers) == 1:
                form = transfers[0]
                when = date.fromisoformat(form["effective"]).strftime("%b %d, %Y")
                context["summary"] = (f"Some wages may have stayed in the former department after the {when} "
                                      f"transfer from {form['origin']} to {form['destination']}.")
            else:
                context["summary"] = (f"Some wages may have stayed in former departments after "
                                      f"{len(transfers)} approved transfers during this period.")
    return ties
