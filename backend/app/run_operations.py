"""Persistent pipeline attempts, cross-process exclusion, and immutable per-run evidence."""
import hashlib
import io
import json
import re
import time
import zipfile
from collections import Counter
from pathlib import Path
from decimal import Decimal

import psycopg
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from . import run_events as events

# Session lock releases automatically if an API worker or CLI process exits.
LOCK_KEY = 1835365477
SCHEMA = """
CREATE TABLE IF NOT EXISTS pipeline_execution (
 id bigserial PRIMARY KEY, trigger text NOT NULL, status text NOT NULL, owner_pid int NOT NULL,
 started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz, period text, payroll_mode text,
 snapshot_id int UNIQUE, detail jsonb NOT NULL DEFAULT '{}', archive bytea
);
"""
OUTPUTS = ("kpis_by_building.csv", "ar_aging.csv", "payroll_submissions.csv", "exceptions.csv", "decisions_log.md")


class Busy(RuntimeError):
    pass


def acquire(url, shared=False):
    conn = psycopg.connect(url, autocommit=True, row_factory=dict_row)
    try:
        fn = "pg_try_advisory_lock_shared" if shared else "pg_try_advisory_lock"
        if not conn.execute(f"SELECT {fn}(%s) AS locked", [LOCK_KEY]).fetchone()["locked"]:
            raise Busy("A pipeline run or payroll review is in progress.")
        return conn
    except BaseException:
        conn.close()
        raise


def reap(conn):
    # Only a disconnected PostgreSQL session can lose the lock of a running attempt.
    conn.execute("""
        UPDATE pipeline_execution e SET status = 'failed', finished_at = now(),
          detail = detail || '{"error":"The worker disconnected before publication."}'::jsonb
        WHERE status = 'running' AND NOT EXISTS (
          SELECT 1 FROM pg_locks WHERE locktype='advisory' AND granted AND pid=e.owner_pid
          AND classid=0 AND objid=%s AND objsubid=1 AND mode='ExclusiveLock')
    """, [LOCK_KEY])


def redacted(value, secrets):
    result = str(value)
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[redacted]")
    return result


def absence_identities(conn):
    # Derived database IDs restart on each publication. A source can report multiple people or shifts.
    with conn.cursor(row_factory=tuple_row) as cur:
        return Counter(cur.execute("SELECT source, source_ref, date::text, employee_id, shift FROM absence"))


def record_delta(before, after, fields, clean):
    changes = {}
    for name, difference in (("added", after - before), ("removed", before - after)):
        changes[name] = sum(difference.values())
        sample = []
        for key in sorted(difference, key=lambda row: tuple(value or "" for value in row))[:12]:
            facts = {field: clean(value)[:320] for field, value in zip(fields, key) if value is not None}
            sample.append({**facts, "occurrences": difference[key]})
        changes[name + "_records"] = sample
    return changes


class Attempt:
    def __init__(self, settings, trigger):
        self.settings = settings
        self.conn = acquire(settings.database_url)
        self.inputs = {}
        self.audit_rows = []
        self.last_flush = 0
        self.secrets = [getattr(settings, key) for key in (
            "anthropic_api_key", "payroll_api_key", "dispatch_client_secret", "finance_password", "database_url")]
        self.detail = {"stages": [], "stage": None, "inputs": [], "counters": {
            "api_calls": 0, "api_retries": 0, "model_calls": 0, "model_retries": 0, "model_cache_hits": 0,
        }, "payroll": {}, "summary": {}, "diff": [], "error": None}
        try:
            reap(self.conn)
            self.previous = self.conn.execute("""
                SELECT r.id, r.period, r.summary, e.detail->'summary' AS observed
                FROM run r LEFT JOIN pipeline_execution e ON e.snapshot_id=r.id
                ORDER BY r.id DESC LIMIT 1
            """).fetchone()
            self.prior_absences = absence_identities(self.conn)
            self.prior_issues = {(e["source"], e["record_ref"], e["issue"]) for e in
                                 self.conn.execute("SELECT source, record_ref, issue FROM exception")}
            self.id = self.conn.execute("""
                INSERT INTO pipeline_execution(trigger,status,owner_pid,period,payroll_mode,detail)
                VALUES (%s,'running',pg_backend_pid(),%s,%s,%s) RETURNING id
            """, [trigger, settings.period or None, settings.payroll_mode, Jsonb(self.detail)]).fetchone()["id"]
        except BaseException:
            self.conn.close()
            raise

    def clean(self, text):
        return redacted(text, self.secrets)

    def flush(self, force=False):
        if not force and time.monotonic() - self.last_flush < 1:
            return
        self.detail["inputs"] = list(self.inputs.values())
        self.conn.execute("UPDATE pipeline_execution SET period=%s, detail=%s WHERE id=%s AND status='running'",
                          [self.settings.period or None, Jsonb(self.detail), self.id])
        self.last_flush = time.monotonic()

    def stage(self, name):
        stages = self.detail["stages"]
        at = events.now()
        if stages:
            stages[-1]["finished_at"] = at
        stages.append({"name": name, "started_at": at, "finished_at": None})
        self.detail["stage"] = name
        self.flush(True)

    def fail(self, error):
        self.detail["error"] = self.clean(f"{type(error).__name__}: {error}")[:1200]
        self.detail["inputs"] = list(self.inputs.values())
        if self.detail["stages"]:
            self.detail["stages"][-1]["finished_at"] = events.now()
        self.conn.execute("UPDATE pipeline_execution SET status='failed', finished_at=now(),detail=%s "
                          "WHERE id=%s AND status='running'", [Jsonb(self.detail), self.id])

    def publish(self, cur, result, snapshot_id, summary):
        self.stage("Build audit package")
        buildings = [k.row() for k in result.kpis.values()]
        # Store whole cents from the scored CSV values so repeated runs compare exactly.
        summary = {**summary, "total_revenue_cents": sum(int(Decimal(b["revenue"]) * 100) for b in buildings),
                   "unbilled_coverage_cents": (sum(int(Decimal(b["unbilled_coverage_dollars"]) * 100) for b in buildings)
                                              if all(b["unbilled_coverage_dollars"] != "" for b in buildings) else None)}
        self.detail["summary"] = summary
        previous = self.previous
        if previous and previous["period"] == result.settings.period:
            self.detail["compared_snapshot_id"] = previous["id"]
            before = {**previous["summary"], **(previous["observed"] or {})}
            self.detail["diff"] = [{"metric": k, "before": before[k], "after": v,
                                    "delta": v - before[k]}
                                   for k, v in summary.items() if type(v) in (int, float) and
                                   type(before.get(k)) in (int, float)]
            issues = {(r.source, r.record_ref, r.issue) for r in result.exceptions.rows}
            issue_delta = record_delta(Counter(self.prior_issues), Counter(issues),
                                      ("source", "record_ref", "issue"), self.clean)
            self.detail["exception_changes"] = {"added": issue_delta["added"], "cleared": issue_delta["removed"]}
            self.detail["record_changes"] = {
                "absences": record_delta(self.prior_absences, absence_identities(cur.connection),
                                         ("source", "record_ref", "date", "employee_id", "shift"), self.clean),
                "exceptions": issue_delta,
            }
        submitted = [s for s in result.submissions if s.submission_id and s.submission_id != "DRY-RUN"]
        receipt_ids = {s.submission_id for s in submitted}
        self.detail["payroll"].update(confirmed_posted=sum(s.final_status == "POSTED" for s in submitted),
                                      distinct_receipts=len(receipt_ids), receipt_rows=len(submitted))
        archive = build_archive(self, result, snapshot_id)
        self.detail["stages"][-1]["finished_at"] = events.now()
        self.detail["stage"] = None
        cur.execute("UPDATE pipeline_execution SET snapshot_id=%s,status='succeeded',finished_at=now(),"
                    "period=%s,detail=%s,archive=%s WHERE id=%s",
                    [snapshot_id, result.settings.period, Jsonb(self.detail), archive, self.id])

    def execute(self, run, store):
        token = events.active.set(self)
        try:
            return run(self.settings, store)
        except BaseException as exc:
            self.fail(exc)
            raise
        finally:
            events.active.reset(token)
            self.conn.close()


def build_archive(attempt, result, snapshot_id):
    out = result.settings.output_dir
    files = {}

    def add(name, data):
        files[name] = attempt.clean(data).encode("utf-8")

    for name in OUTPUTS:
        source = out / name
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Missing expected output {name}")
        add("output/" + name, source.read_bytes().decode("utf-8"))
    notes = out / "backup_notes"
    if notes.is_symlink():
        raise ValueError("Unexpected linked backup directory")
    for path in sorted(notes.glob("*.txt")):
        if path.is_file() and not path.is_symlink() and "\\" not in path.name:
            add("output/backup_notes/" + path.name, path.read_bytes().decode("utf-8"))

    def safe_snapshot(obj):
        if isinstance(obj, list):
            return [safe_snapshot(v) for v in obj]
        if isinstance(obj, dict):
            return {k: safe_snapshot(v) for k, v in obj.items()
                    if not re.search(r"password|secret|api.?key|access.?token|refresh.?token|authorization|cookie", k, re.I)}
        return obj

    def dump(obj):
        return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str, indent=1)

    if result.snapshot:
        from dataclasses import asdict
        original = getattr(attempt, "original_snapshot", None)
        add("snapshot/api_snapshot.json", dump(safe_snapshot(original if original is not None else asdict(result.snapshot))))
    add("snapshot/controls.json", dump([t.row() for t in result.ties]))
    add("run/ingest.json", dump(list(attempt.inputs.values())))
    add("run/telemetry.json", dump(attempt.detail))
    # Response bodies can contain arbitrary upstream diagnostic text. Preserve the scalar audit facts.
    audit_fields = {"at", "action", "key", "submission_id", "submission_ids", "code", "employee_id",
                    "date", "reason", "attempt", "status", "dry_run"}
    add("run/payroll_audit.jsonl", "".join(json.dumps({k:v for k,v in row.items() if k in audit_fields},
                                                     default=str, ensure_ascii=False) + "\n" for row in attempt.audit_rows))
    code = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        code.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    add("manifest.json", dump({"schema_version": 1, "created_at": events.now(),
        "run": f"exec-{attempt.id}", "snapshot_id": snapshot_id,
        "period": result.settings.period, "payroll_mode": result.settings.payroll_mode, "model": result.settings.model,
        "application_sha256": code.hexdigest(),
        "files": {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for name,data in files.items()}}))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()
