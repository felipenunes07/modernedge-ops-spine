"""Review decisions bind to the held case and commit once (needs DATABASE_URL)."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

import psycopg
import pytest
from fastapi import HTTPException


@pytest.fixture
def review_api(scratch_db_url, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", scratch_db_url)
    from app import api
    from app.store import Store
    monkeypatch.setattr(api, "settings", replace(api.settings, database_url=scratch_db_url,
                                                output_dir=tmp_path, payroll_mode="live"))
    monkeypatch.setattr(api, "store", Store(scratch_db_url))
    return api


def test_review_requires_the_version_shown_even_when_the_id_is_reused(review_api, scratch_db_url):
    api = review_api
    with psycopg.connect(scratch_db_url) as c:
        aid = c.execute("INSERT INTO absence (source, source_ref, decision) "
                        "VALUES ('test', 'previous', 'held_for_review') RETURNING id").fetchone()[0]
    shown = next(a for a in api.review_queue()["absences"] if a["id"] == aid)
    with psycopg.connect(scratch_db_url) as c:
        c.execute("DELETE FROM absence WHERE id=%s", [aid])
        c.execute("INSERT INTO absence (id, source, source_ref, decision) "
                  "VALUES (%s, 'test', 'replacement', 'held_for_review')", [aid])
    current = next(a for a in api.review_queue()["absences"] if a["id"] == aid)
    assert current["review_token"] != shown["review_token"]
    for token in (None, str(shown["review_token"])):
        with pytest.raises(HTTPException) as err:
            api.review(aid, api.ReviewDecision(action="reject", review_token=token))
        assert err.value.status_code == 409 and "reload" in err.value.detail.lower()
    with psycopg.connect(scratch_db_url) as c:
        assert c.execute("SELECT decision FROM absence WHERE id=%s", [aid]).fetchone() == ("held_for_review",)
        assert c.execute("SELECT count(*) FROM review_action WHERE source='test'").fetchone() == (0,)
    assert api.review(aid, api.ReviewDecision(action="reject", review_token=str(current["review_token"]))) == {
        "result": "rejected"
    }


def test_overlapping_review_and_repeat_create_one_payroll_write(review_api, scratch_db_url, monkeypatch):
    from tests.fakes import FakePayroll

    api = review_api
    with psycopg.connect(scratch_db_url) as c:
        aid, token = c.execute(
            "INSERT INTO absence (source, source_ref, employee_id, payroll_id, date, decision, code) "
            "VALUES ('test', 'concurrent', 'E11', 11, '2026-10-14', 'held_for_review', 'UPA') "
            "RETURNING id, review_token::text"
        ).fetchone()

    writing, finish = Event(), Event()

    class PausedPayroll(FakePayroll):
        def codes(self):
            writing.set()
            assert finish.wait(10), "second request did not release the test payroll"
            return [{"code": "UPA"}]

    payroll = PausedPayroll([])
    monkeypatch.setattr(api, "PayrollClient", lambda settings: payroll)
    approval = api.ReviewDecision(action="approve", code="UPA", review_token=token)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(api.review, aid, approval)
        try:
            assert writing.wait(10), "first approval did not reach payroll"
            # Reject takes no employee-balance lock, so only the held absence row can block it.
            with pytest.raises(HTTPException) as conflict:
                api.review(aid, api.ReviewDecision(action="reject", review_token=token))
            assert conflict.value.status_code == 409
        finally:
            finish.set()
        result = first.result(timeout=10)
    assert result["result"] == "written" and result["final_status"] == "POSTED"
    with pytest.raises(HTTPException) as repeat:
        api.review(aid, approval)
    assert repeat.value.status_code == 409
    assert [r["submission_id"] for r in payroll.live()] == [result["submission_id"]]
    with psycopg.connect(scratch_db_url) as c:
        assert c.execute("SELECT decision, submission_id FROM absence WHERE id=%s", [aid]).fetchone() == (
            "written", result["submission_id"]
        )
        assert c.execute("SELECT action, submission_id FROM review_action WHERE source_ref='concurrent'").fetchall() == [
            ("approve", result["submission_id"])
        ]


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
    from app.callouts import build_messages, message_digest
    from app.sources import read_callout_log_with_issues

    store = Store(URL)
    text = next(m.text for m in build_messages(read_callout_log_with_issues(root / "data")[0], [])
                if m.source == "reception_log" and m.ref == "31")
    with psycopg.connect(URL) as c:
        c.execute("DELETE FROM review_action WHERE note = 'golden review test'")
        c.execute("INSERT INTO review_action (source, source_ref, date, employee_id, message_sha, action, code, note, "
                  "submission_id, result) VALUES ('reception_log', '31', '2026-10-19', 'E10033', %s, 'approve', 'SKP', "
                  "'golden review test', 'SUB-R', 'written')", [message_digest(text)])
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
