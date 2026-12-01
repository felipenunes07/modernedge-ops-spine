"""Exercise exact KPI operands on stored snapshots that only contain the rounded rate."""
from dataclasses import replace

import psycopg
from psycopg.types.json import Jsonb


def test_kpis_keep_counted_dispatch_refs_and_weighted_operands(scratch_db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", scratch_db_url)
    from app import api
    from app.store import Store

    Store(scratch_db_url)
    monkeypatch.setattr(api, "settings", replace(api.settings, database_url=scratch_db_url))

    def posting(ref):
        return {"source": "dispatch_posting", "ref": ref}

    buildings = ["Drilldown A", "Drilldown B", "Drilldown C"]
    employee = {"source": "employee", "ref": "E1"}
    message = {"source": "reception_log", "ref": "10"}
    shifts = [("DR-1", buildings[0], "FILLED"), ("DR-2", buildings[0], "OPEN"),
              ("DR-3", buildings[0], "CANCELLED"), ("DR-4", buildings[1], "FILLED"),
              ("DR-5", None, "FILLED")]
    scopes = [
        (buildings[0], "0.5000", [posting("DR-1"), posting("DR-2")]),
        (buildings[1], "1.0000", [posting("DR-4")]),
        (buildings[2], "0.0000", []),
    ]
    with psycopg.connect(scratch_db_url) as conn:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO building(name) VALUES (%s)", [(b,) for b in buildings])
            cur.executemany("INSERT INTO coverage(posting_id, building, status) VALUES (%s,%s,%s)", shifts)
            for building, rate, refs in scopes:
                figures = {"callout_shifts": 2, "scheduled_shifts": 10, "callout_rate": "0.2000", "fill_rate": rate}
                sources = {"callout_shifts": [message, message], "scheduled_shifts": [employee], "fill_rate": refs,
                           "gross_margin": [{"source": "gl_line", "ref": "ledger-row"}]}
                cur.execute("INSERT INTO kpi VALUES (%s,%s,%s)", (building, Jsonb(figures), Jsonb(sources)))
    try:
        result = {r["building"]: r for r in api.kpis()["buildings"] if r["building"] in buildings}
        assert [(result[b]["figures"]["filled_postings"], result[b]["figures"]["postings"]) for b in buildings] == [
            (1, 2), (1, 1), (0, 0)]
        for building, rate, included in scopes:
            row = result[building]
            assert row["figures"]["fill_rate"] == rate
            assert row["refs"]["fill_rate"] == included
            assert row["refs"]["callout_rate"] == [message, message, employee]
            assert row["refs"]["gross_margin_pct"] == row["refs"]["gross_margin"]
            assert row["refs"]["filled_postings"] == included[:1]
            assert row["figures"]["callout_shifts"] == 2 and row["refs"]["callout_shifts"] == [message, message]
            assert row["figures"]["scheduled_shifts"] == 10 and row["refs"]["scheduled_shifts"] == [employee]
            assert "filled_ids" not in row
    finally:
        with psycopg.connect(scratch_db_url) as conn:
            conn.execute("DELETE FROM coverage WHERE posting_id = ANY(%s)", ([s[0] for s in shifts],))
            conn.execute("DELETE FROM kpi WHERE building = ANY(%s)", (buildings,))
            conn.execute("DELETE FROM building WHERE name = ANY(%s)", (buildings,))
