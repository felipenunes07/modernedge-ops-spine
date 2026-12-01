"""Instrumentation attached to one pipeline attempt; direct parser and fixture calls remain independent."""
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

active = ContextVar("pipeline_attempt", default=None)


def now():
    return datetime.now(timezone.utc).isoformat()


def stage(name):
    if tracker := active.get():
        tracker.stage(name)


def count(name, amount=1):
    if tracker := active.get():
        tracker.detail["counters"][name] = tracker.detail["counters"].get(name, 0) + amount
        tracker.flush()


def input_record(path, fmt, accepted=None, rejected=None, issues=(), **detected):
    if not (tracker := active.get()):
        return
    if isinstance(path, Path):
        try:
            name = path.relative_to(tracker.settings.data_dir).as_posix()
        except ValueError:
            name = path.name
    else:
        name = path
    item = tracker.inputs.setdefault(name, {"name": name})
    item.update(format=fmt, accepted=accepted, rejected=rejected,
                issues=[tracker.clean(str(i))[:350] for i in issues][:60], **detected)
    tracker.flush()


def audit(record):
    if tracker := active.get():
        action = record["action"]
        tracker.audit_rows.append(record)
        counts = tracker.detail["payroll"]
        counts[action] = counts.get(action, 0) + 1
        if action == "post" and record.get("attempt", 1) > 1:
            count("api_retries")
        if action == "post_result" and record.get("status") == 202:
            counts["accepted_posts"] = counts.get("accepted_posts", 0) + 1
        if action == "void" and "duplicate" in str(record.get("reason", "")).lower():
            counts["duplicate_void_requests"] = counts.get("duplicate_void_requests", 0) + 1
        if action == "void_result" and (record.get("status") == 404 or 200 <= record.get("status", 0) < 300):
            counts["confirmed_voids"] = counts.get("confirmed_voids", 0) + 1
        if action == "final_status" and record.get("status"):
            status = str(record["status"]).lower()
            counts[status] = counts.get(status, 0) + 1
        tracker.flush()
