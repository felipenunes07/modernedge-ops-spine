"""Run controls use a throwaway database. Upstream payroll and model calls are never made."""
import io
import json
import zipfile
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest
from fastapi import BackgroundTasks, HTTPException
from psycopg.types.json import Jsonb


@pytest.fixture
def runtime(scratch_db_url, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", scratch_db_url)
    from app import api
    from app.store import Store
    s = replace(api.settings, database_url=scratch_db_url, period="2026-10", payroll_mode="dry-run",
                data_dir=Path(__file__).resolve().parents[2] / "data", output_dir=tmp_path,
                anthropic_api_key="test-worker-credential")
    monkeypatch.setattr(api, "settings", s)
    monkeypatch.setattr(api, "store", Store(scratch_db_url))
    return s, api.store


def test_api_and_cli_exclude_runs_and_review_and_recover_disconnect(runtime, monkeypatch):
    from app import api, pipeline, run_control, run_events
    from app.run_operations import Attempt, Busy, acquire
    settings, store = runtime

    def fail(s, _store):
        run_events.stage("Test stage")
        run_events.count("api_retries")
        raise RuntimeError("provider refused " + s.anthropic_api_key)

    monkeypatch.setattr(pipeline, "_run", fail)
    tasks = BackgroundTasks()
    started = run_control.start(run_control.RunRequest(), tasks)
    assert run_control.history()["active_id"] == started["id"]
    with pytest.raises(Busy):
        pipeline.run(settings, store)
    with pytest.raises(HTTPException) as error:
        api.review(987654321, api.ReviewDecision(action="reject"))
    assert error.value.status_code == 409
    tasks.tasks[0].func()
    failed = run_control.detail(started["id"])
    assert failed["status"] == "failed" and failed["counters"]["api_retries"] == 1
    assert settings.anthropic_api_key not in failed["error"] and failed["stages"][0]["finished_at"]
    assert failed["audit_url"] is None
    with acquire(settings.database_url, shared=True):
        with pytest.raises(HTTPException) as error:
            run_control.start(run_control.RunRequest(), BackgroundTasks())
        assert error.value.status_code == 409
    abandoned = Attempt(settings, "cli")
    abandoned.conn.close()
    assert run_control.detail(f"exec-{abandoned.id}")["status"] == "failed"


def test_fixture_pipeline_keeps_audit_outputs_inputs_and_real_diffs(runtime):
    from app import run_control
    from app.pipeline import ApiSnapshot, process
    from app.run_operations import Attempt
    from tests.fakes import FakePayroll
    from tests.golden.extractions import FixtureReader
    settings, store = runtime
    raw = Path(__file__).resolve().parents[1] / ".cache" / "raw"
    if not settings.data_dir.exists() or not (raw / "api_snapshot.json").is_file():
        pytest.skip("needs local assessment inputs and offline API snapshot")
    with psycopg.connect(settings.database_url) as con:
        previous = con.execute("INSERT INTO run(period,summary) VALUES (%s,%s) RETURNING id", [
            settings.period, Jsonb({"absences":1, "written":0, "held":0, "exceptions":1, "payroll_mode":"dry-run"})]).fetchone()[0]
        con.execute("INSERT INTO absence(source,source_ref,date) VALUES ('test','removed','2026-10-19')")
        con.execute("INSERT INTO exception(source,record_ref,issue) VALUES ('test','old','resolved issue')")
    old = run_control.detail(f"snapshot-{previous}")
    assert not old.get("record_changes")
    assert old["started_at"] is None and old["inputs"] == [] and old["audit_url"] is None
    attempt = Attempt(settings, "cli")
    def fixture_run(s, st):
        return process(s, ApiSnapshot.load(raw), FixtureReader(), FakePayroll([]), st)
    result = attempt.execute(fixture_run, store)
    stored = run_control.detail(f"exec-{attempt.id}")
    assert stored["status"] == "succeeded" and stored["snapshot_id"] > previous
    assert len(stored["stages"]) >= 6 and all(row["finished_at"] for row in stored["stages"])
    assert stored["summary"]["absences"] == len(result.submissions)
    assert not any(d["metric"].endswith("_cents") for d in stored["diff"])
    assert stored["compared_snapshot_id"] == previous and stored["exception_changes"]["cleared"] >= 1
    assert any(row["metric"] == "absences" and row["delta"] == len(result.submissions) - 1 for row in stored["diff"])
    a_delta = stored["record_changes"]["absences"]
    assert a_delta["added"] == len(result.submissions) and len(a_delta["added_records"]) == 12
    assert a_delta["removed"] == 1 and a_delta["removed_records"] == [
        {"source": "test", "record_ref": "removed", "date": "2026-10-19", "occurrences": 1}]
    assert stored["record_changes"]["exceptions"]["removed_records"] == [
        {"source": "test", "record_ref": "old", "issue": "resolved issue", "occurrences": 1}]
    ingest = run_control.latest_ingest()
    assert ingest["available"] and any(row["format"].startswith("CSV") and row["accepted"] for row in ingest["inputs"])
    assert any(row["headers"] for row in stored["inputs"] if row.get("headers"))
    response = run_control.audit_package(f"exec-{attempt.id}")
    with zipfile.ZipFile(io.BytesIO(response.body)) as z:
        assert z.testzip() is None
        names = z.namelist()
        assert "output/kpis_by_building.csv" in names and "output/exceptions.csv" in names
        assert "snapshot/api_snapshot.json" in names and any(n.startswith("output/backup_notes/") for n in names)
        assert all(".." not in n and not n.startswith("/") for n in names)
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["snapshot_id"] == stored["snapshot_id"] and len(manifest["application_sha256"]) == 64
        assert manifest["created_at"].endswith("+00:00")
        assert z.read("output/kpis_by_building.csv") == (settings.output_dir / "kpis_by_building.csv").read_bytes()
        assert all(settings.anthropic_api_key.encode() not in z.read(n) for n in names)
    (settings.output_dir / "expenses-private.txt").write_text("never included")
    assert response.body == run_control.audit_package(f"exec-{attempt.id}").body
    again = Attempt(settings, "cli")
    def missing_register(s, st):
        snap = ApiSnapshot.load(raw)
        key = next(k for k in snap.reports if k.startswith("INV_REG/") and k.endswith("/" + s.period))
        snap.reports[key] = ""
        return process(s, snap, FixtureReader(), FakePayroll([]), st)
    again.execute(missing_register, store)
    changes = run_control.detail(f"exec-{again.id}")
    assert changes["record_changes"]["absences"] == {"added":0,"removed":0,"added_records":[],"removed_records":[]}
    diffs = {item["metric"]: item for item in changes["diff"]}
    for metric in ("total_revenue_cents", "unbilled_coverage_cents"):
        assert diffs[metric]["before"] == stored["summary"][metric]
        assert diffs[metric]["after"] == changes["summary"][metric]
    assert diffs["total_revenue_cents"]["delta"] < 0
    assert run_control.audit_package(f"exec-{attempt.id}").body == response.body


def test_count_real_transport_retries_and_validated_model_cache(tmp_path, monkeypatch):
    import httpx
    from types import SimpleNamespace
    from pydantic import BaseModel
    from app import clients, run_events
    from app.config import Settings
    from app.llm import Llm, _sdk_attempt
    telemetry = SimpleNamespace(detail={"counters": {}}, flush=lambda: None)
    token = run_events.active.set(telemetry)
    try:
        monkeypatch.setattr(clients.time, "sleep", lambda _seconds: None)
        states = iter([429, 200])
        with httpx.Client(base_url="http://mock", transport=httpx.MockTransport(
                lambda request: httpx.Response(next(states)))) as client:
            assert clients._send(client, "GET", "/").status_code == 200
        monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
        model = Llm(Settings(anthropic_api_key=""))
        class Result(BaseModel):
            number: int
        model.client = object()
        replies = iter(["{}", '{"number":17}'])
        monkeypatch.setattr(model, "_create", lambda *args: SimpleNamespace(stop_reason="end_turn",
            content=[SimpleNamespace(type="text",text=next(replies))]))
        assert model.extract("read", [], Result, ("fixture",)).number == 17
        assert model.extract("read", [], Result, ("fixture",)).number == 17
        _sdk_attempt(SimpleNamespace(headers={"x-stainless-retry-count":"1"}))
        assert telemetry.detail["counters"] == {
            "api_calls":2, "api_retries":1, "model_calls":3, "model_retries":2, "model_cache_hits":1}
    finally:
        run_events.active.reset(token)
