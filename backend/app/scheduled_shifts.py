"""Trace the stored scheduled-shift denominator to assigned employee-days."""


def scheduled_shift_evidence(query):
    rows = query("""
        WITH latest AS (SELECT id, period FROM run ORDER BY id DESC LIMIT 1),
        counted AS (
            SELECT DISTINCT k.building, ref->>'ref' AS employee_id
            FROM kpi k CROSS JOIN LATERAL jsonb_array_elements(k.refs->'scheduled_shifts') ref
            WHERE ref->>'source' = 'employee'
        ), assignments AS (
            SELECT s.building, s.employee_id, array_agg(DISTINCT s.date ORDER BY s.date) AS days
            FROM shift_roster s CROSS JOIN latest
            WHERE s.role='assigned' AND s.employee_id IS NOT NULL
              AND to_char(s.date,'YYYY-MM')=latest.period AND extract(isodow FROM s.date) <= 5
            GROUP BY s.building, s.employee_id
        ), people AS (
            SELECT building, employee_id, c.employee_id IS NOT NULL AS counted, a.days
            FROM counted c FULL JOIN assignments a USING (building, employee_id)
        )
        SELECT latest.period, k.building, (k.figures->>'scheduled_shifts')::int AS expected,
               p.employee_id, p.counted, p.days, e.id AS known_employee, e.name, e.shift,
               roster.ref AS roster_ref, forms.refs AS transfer_refs
        FROM kpi k CROSS JOIN latest LEFT JOIN people p ON p.building=k.building
        LEFT JOIN employee e ON e.id=p.employee_id
        LEFT JOIN source_record roster ON roster.source='employee' AND roster.ref=p.employee_id
        LEFT JOIN LATERAL (
            SELECT array_agg(DISTINCT form.ref ORDER BY form.ref) AS refs
            FROM jsonb_array_elements(e.home_changes) change
            JOIN source_record form ON form.source='paf' AND 'personnel_action_forms/' || form.ref = change->>'source'
            WHERE left(change->>'effective',7) <= latest.period
        ) forms ON true
        ORDER BY k.building, e.name NULLS LAST, p.employee_id
    """)
    buildings = {}
    for row in rows:
        b = buildings.setdefault(row["building"], {
            "building": row["building"], "period": row["period"], "scheduled_shifts": row["expected"],
            "documented_shifts": 0, "reconciled": True, "employees": []})
        if row["employee_id"] is None:
            continue
        dates = row["days"] or []
        refs = ([{"source": "employee", "ref": row["roster_ref"]}] if row["roster_ref"] else [])
        refs.extend({"source": "paf", "ref": ref} for ref in row["transfer_refs"] or [])
        if row["counted"]:
            b["documented_shifts"] += len(dates)
        if not (row["counted"] and dates and row["known_employee"] and row["roster_ref"]):
            b["reconciled"] = False
        b["employees"].append({"employee_id": row["employee_id"], "name": row["name"], "shift": row["shift"],
                               "counted": row["counted"], "dates": dates, "refs": refs})
    for b in buildings.values():
        b["reconciled"] = b["reconciled"] and b["documented_shifts"] == b["scheduled_shifts"]
    return list(buildings.values())
