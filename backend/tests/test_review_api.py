"""Review approvals: one write per held absence even when approved twice at once (needs DATABASE_URL)."""

from datetime import date

import psycopg
import pytest



def test_a_held_absence_can_be_claimed_for_writing_only_once(scratch_db_url, monkeypatch):
    URL = scratch_db_url
    from app import api
    from app.store import Store
    Store(URL)
    import dataclasses
    monkeypatch.setattr(api, "settings", dataclasses.replace(api.settings, database_url=URL))
    claim_for_review, release_claim = api.claim_for_review, api.release_claim
    with psycopg.connect(URL) as c:
        aid = c.execute("INSERT INTO absence (source, source_ref, date, decision, reason) VALUES "
                        "('test', 'claim', %s, 'held_for_review', 'test') RETURNING id", [date(2026, 10, 14)]).fetchone()[0]
    try:
        assert claim_for_review(aid) is not None
        assert claim_for_review(aid) is None
        release_claim(aid)
        assert claim_for_review(aid) is not None
    finally:
        with psycopg.connect(URL) as c:
            c.execute("DELETE FROM absence WHERE id = %s", [aid])


def test_review_decisions_survive_the_next_run(tmp_path, scratch_db_url):
    URL = scratch_db_url
    """Approve a held absence, run the pipeline again: it stays written with the reviewer's code."""
    from pathlib import Path

    from app.config import Settings
    from app.pipeline import ApiSnapshot, process
    from app.store import Store
    from tests.fakes import FakePayroll
    from tests.golden.extractions import FixtureReader

    root = Path(__file__).resolve().parents[2]
    snap_dir = root / "backend" / ".cache" / "raw"
    if not (root / "data").exists() or not (snap_dir / "api_snapshot.json").exists():
        pytest.skip("sample data not present")
    store = Store(URL)
    with psycopg.connect(URL) as c:
        c.execute("DELETE FROM review_action WHERE note = 'golden review test'")
        c.execute("INSERT INTO review_action (source, source_ref, date, employee_id, action, code, note, submission_id, "
                  "result) VALUES ('reception_log', '31', '2026-10-19', 'E10033', 'approve', 'SKP', 'golden review test', "
                  "'SUB-R', 'written')")
    try:
        s = Settings(data_dir=root / "data", output_dir=tmp_path, period="2026-10", payroll_mode="live")
        fake = FakePayroll([])
        res = process(s, ApiSnapshot.load(snap_dir), FixtureReader(), fake, store)
        sub = next(x for x in res.submissions if x.event.message.ref == "31")
        assert (sub.decision, sub.event.coded.code) == ("written", "SKP")
        assert "approved in review" in sub.reason
        assert [x for x in fake.live() if x["employee_id"] == 10033 and x["date"] == "2026-10-19"]
    finally:
        with psycopg.connect(URL) as c:
            c.execute("DELETE FROM review_action WHERE note = 'golden review test'")
