from dataclasses import replace

import psycopg
from psycopg.types.json import Jsonb


def test_scheduled_evidence_uses_only_counted_employee_weekdays(scratch_db_url, monkeypatch):
    from app import api
    from app.store import Store

    Store(scratch_db_url)
    monkeypatch.setattr(api, "settings", replace(api.settings, database_url=scratch_db_url))
    with psycopg.connect(scratch_db_url) as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO run(period,summary) VALUES ('2026-10','{}')")
        forms = Jsonb([{"source":"personnel_action_forms/move.pdf","effective":"2026-10-05","building":"B"}])
        cur.execute("INSERT INTO employee(id,name,shift,home_changes) VALUES ('E','Worker','DAY',%s)", [forms])
        cur.execute("INSERT INTO source_record VALUES ('employee','E','{}'),('paf','move.pdf','{}')")
        for name, total, ids in [("A",1,["E"]),("B",1,["E"]),("C",4,["missing"]),("Empty",0,[])]:
            cur.execute("INSERT INTO kpi VALUES (%s,%s,%s)", [name,Jsonb({"scheduled_shifts":total}),
                Jsonb({"scheduled_shifts":[{"source":"employee","ref":eid} for eid in ids]})])
        cur.executemany("INSERT INTO shift_roster(building,date,employee_id,role) VALUES (%s,%s,%s,%s)", [
            ("A","2026-10-02","E","assigned"),("A","2026-10-02","E","assigned"),
            ("B","2026-10-05","E","assigned"),("A","2026-10-03","E","assigned"),
            ("A","2026-09-30","E","assigned"),("A","2026-10-05","E","covering")])
    result = {r["building"]:r for r in api.scheduled_shifts()}
    for b, day in (("A","2026-10-02"),("B","2026-10-05")):
        row=result[b]
        assert row["reconciled"] and row["documented_shifts"] == row["scheduled_shifts"] == 1
        person, = row["employees"]
        assert person["employee_id"] == "E" and [d.isoformat() for d in person["dates"]] == [day]
        assert person["refs"] == [{"source":"employee","ref":"E"},{"source":"paf","ref":"move.pdf"}]
    assert not result["C"]["reconciled"] and result["C"]["documented_shifts"] == 0
    assert result["C"]["employees"][0]["refs"] == [] and result["C"]["employees"][0]["dates"] == []
    assert result["Empty"]["reconciled"] and result["Empty"]["employees"] == []
