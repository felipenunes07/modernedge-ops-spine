"""Write absences to payroll exactly once.

What the payroll API does (checked against the running service):
- POST /v1/absences has no idempotency key and accepts duplicates.
- A 503 (or a timeout) can still have created the submission. So a failed POST is never blindly retried:
  we look the employee and date up first, and only post again if nothing of ours is there.
- Submissions are processed asynchronously to POSTED or REJECTED; DELETE voids one.

Every submission carries a key in its note ("ME:<source>:<ref>:<date>"), so a re-run recognises its
own writes. After writing, a reconciliation pass leaves exactly one live submission per absence
and voids anything else of ours. Every request and response goes to the audit log.
"""

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
from . import run_events as observe

from .clients import ApiError, PayrollClient
from .callouts import AbsenceEvent

log = logging.getLogger(__name__)
LIVE = {"RECEIVED", "POSTED"}
KEY_PREFIX = "ME:"


@dataclass
class Submission:
    event: AbsenceEvent
    key: str
    decision: str  # written | held_for_review
    submission_id: str = ""
    final_status: str = ""
    reason: str = ""


def absence_key(source: str, ref: str, day: str, payroll_id) -> str:
    """15 characters: payroll keeps only the first 40 of a note, and two chat messages can share a timestamp,
    so the key is a hash of everything that identifies one absence, the employee included."""
    digest = hashlib.sha1(f"{source}|{ref}|{day}|{payroll_id}".encode()).hexdigest()[:12]
    return f"{KEY_PREFIX}{digest}"


def note_key(note: str | None) -> str:
    return (note or "").split(" ", 1)[0]


def event_key(ev: AbsenceEvent) -> str:
    return absence_key(ev.message.source, ev.message.ref, ev.date.isoformat() if ev.date else "",
                       ev.employee.payroll_id if ev.employee else "")


def matches_shift(row: dict, code: str) -> bool:
    return row["code"] == code and row.get("hours") == 8


class Audit:
    def __init__(self, path: Path, store=None):
        self.path = path
        self.store = store
        path.parent.mkdir(parents=True, exist_ok=True)
        self.f = path.open("a", encoding="utf-8")

    def write(self, action: str, **data) -> None:
        rec = {"at": datetime.now(timezone.utc).isoformat(), "action": action, **data}
        observe.audit(rec)
        self.f.write(json.dumps(rec, default=str) + "\n")
        self.f.flush()
        if self.store:
            self.store.audit(rec)


class PayrollWriter:
    def __init__(self, client: PayrollClient, audit: Audit, dry_run: bool, settle_timeout: float = 90):
        self.c = client
        self.audit = audit
        self.dry_run = dry_run
        self.settle_timeout = settle_timeout

    def _live(self, employee_id: int, d: str) -> list[dict]:
        return [s for s in self.c.absences(employee_id=employee_id, date=d) if s["status"] in LIVE]

    def _void(self, s: dict, why: str) -> bool:
        """True when payroll confirms the submission no longer counts."""
        self.audit.write("void", submission_id=s["submission_id"], employee_id=s["employee_id"], date=s["date"],
                         code=s["code"], reason=why, dry_run=self.dry_run)
        if self.dry_run:
            return True
        r = None
        for attempt in range(6):
            try:
                observe.count("api_calls")
                if attempt:
                    observe.count("api_retries")
                r = self.c.http.delete(f"/v1/absences/{s['submission_id']}")
                if r.status_code < 400 or r.status_code == 404:
                    break
            except httpx.TransportError:
                pass
            time.sleep(1.5)
        self.audit.write("void_result", submission_id=s["submission_id"],
                         status=r.status_code if r is not None else 0, body=r.text[:300] if r is not None else "")
        return r is not None and (r.status_code < 400 or r.status_code == 404)

    def _hold(self, sub: Submission, reason: str) -> None:
        sub.decision, sub.reason, sub.submission_id = "held_for_review", reason, ""
        self.audit.write("held", key=sub.key, reason=reason)

    def write(self, sub: Submission) -> None:
        try:
            self._write(sub)
        except (ApiError, httpx.HTTPError) as e:  # payroll down while we look: never guess, hold
            self._hold(sub, f"payroll unavailable while checking for an existing submission: {e}")

    def _resolve_existing(self, sub: Submission, existing: list[dict], code: str) -> bool:
        """Return true when the existing payroll rows settle this decision or require review."""
        ours = [s for s in existing if (s.get("note") or "").startswith(KEY_PREFIX)]
        theirs = [s for s in existing if s not in ours]
        if theirs:
            # payroll already holds this absence from outside this system: adopt it, or leave it to a person
            if len(theirs) > 1 or not matches_shift(theirs[0], code):
                self._hold(sub, f"payroll already holds {', '.join(s['code'] for s in theirs)} for this employee and "
                                f"date, entered outside this system with hours {[r.get('hours') for r in theirs]}; "
                                f"expected {code} for 8 hours")
                return True
            sub.submission_id = theirs[0]["submission_id"]
            self.audit.write("adopted_existing", key=sub.key, submission_id=sub.submission_id, code=code)
            for s in ours:
                if not self._void(s, "payroll already holds this absence"):
                    self._hold(sub, f"could not void duplicate submission {s['submission_id']}")
                    return True
            return True
        for s in [s for s in ours if not matches_shift(s, code)]:
            if not self._void(s, f"superseded: expected {code} for 8 hours"):
                self._hold(sub, f"could not void superseded submission {s['submission_id']} ({s['code']})")
                return True
        same = [s for s in ours if matches_shift(s, code)]
        if same:
            sub.submission_id = same[0]["submission_id"]
            for extra in same[1:]:
                if not self._void(extra, "duplicate submission"):
                    self._hold(sub, f"could not void duplicate submission {extra['submission_id']}")
                    return True
            self.audit.write("exists", key=sub.key, submission_id=sub.submission_id, code=code)
            return True
        return False

    def _write(self, sub: Submission) -> None:
        ev = sub.event
        emp_id, d = ev.employee.payroll_id, ev.date.isoformat()
        code = ev.coded.code
        received = ev.received_at.strftime("%m/%d %H:%M") if ev.received_at else "time unavailable"
        body = {"employee_id": emp_id, "date": d, "code": code, "hours": 8,
                "note": f"{sub.key} {ev.message.source} {ev.message.ref} | received {received} | "
                        f"{ev.coded.rule}"}

        if self._resolve_existing(sub, self._live(emp_id, d), code):
            return

        if self.dry_run:
            self.audit.write("dry_run_post", key=sub.key, body=body)
            sub.submission_id = "DRY-RUN"
            return

        for attempt in range(1, 9):
            self.audit.write("post", key=sub.key, attempt=attempt, body=body)
            try:
                r = self.c.post_absence(body)
                status, text = r.status_code, r.text
            except httpx.TransportError as e:
                status, text = 0, repr(e)
            self.audit.write("post_result", key=sub.key, attempt=attempt, status=status, body=text[:300])
            if status == 202:
                sub.submission_id = r.json()["submission_id"]
                return
            if status not in (0, 429) and status < 500:
                self._hold(sub, f"payroll refused the request (HTTP {status}): {text[:200]}")
                return
            # the write may have happened anyway: look before posting again
            time.sleep(min(1.5 * attempt, 6))
            if self._resolve_existing(sub, self._live(emp_id, d), code):
                if sub.submission_id:
                    self.audit.write("recovered_after_error", key=sub.key, submission_id=sub.submission_id)
                return
        self._hold(sub, "payroll unavailable after 8 attempts")

    def reconcile(self, subs: list[Submission]) -> list[str] | None:
        """One live submission per absence written this run: void its duplicates. A submission of ours for an
        absence this run did not write (the message could not be read, or is now held) is left in place and
        returned, so a person decides; a run must never undo payroll it did not re-decide.
        None when payroll could not be read."""
        try:
            return self._reconcile(subs)
        except (ApiError, httpx.HTTPError) as e:
            self.audit.write("reconcile_failed", error=str(e))
            return None

    def _reconcile(self, subs: list[Submission]) -> list[str]:
        by_key = {s.key: s for s in subs if s.decision == "written"}
        orphans = []
        for s in self.c.absences():
            note = s.get("note") or ""
            if not note.startswith(KEY_PREFIX) or s["status"] not in LIVE:
                continue
            owner = by_key.get(note_key(note))
            if owner is None:
                orphans.append(s["submission_id"])
                continue
            if s["submission_id"] == owner.submission_id:
                continue
            if not owner.submission_id and matches_shift(s, owner.event.coded.code):
                owner.submission_id = s["submission_id"]
                continue
            self._void(s, "reconciliation: duplicate of the submission of record for this absence")
        if orphans:
            self.audit.write("orphans_left_in_place", submission_ids=orphans)
        return orphans

    def settle(self, subs: list[Submission]) -> None:
        """Wait for payroll to process our submissions and record the status it reports."""
        pending = {s.submission_id: s for s in subs if s.decision == "written" and s.submission_id
                   and s.submission_id != "DRY-RUN"}
        deadline = time.time() + self.settle_timeout
        while pending and time.time() < deadline:
            for sid, s in list(pending.items()):
                try:
                    st = self.c.get_absence(sid)
                except Exception as e:  # noqa: BLE001 - transient; try again next round
                    log.info("status check %s failed: %s", sid, e)
                    continue
                s.final_status = st["status"]
                if st["status"] != "RECEIVED":
                    if st["status"] == "REJECTED":
                        s.reason = f"payroll rejected: {st.get('reason')}"
                    self.audit.write("final_status", submission_id=sid, status=st["status"], reason=st.get("reason"))
                    del pending[sid]
            if pending:
                time.sleep(2)
        for s in pending.values():
            self.audit.write("final_status", submission_id=s.submission_id, status=s.final_status or "RECEIVED",
                             reason="still processing at end of run")
