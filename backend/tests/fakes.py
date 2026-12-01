"""A fake payroll that behaves like the real one, including a 503 that still writes."""

import itertools
from types import SimpleNamespace


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


class FakePayroll:
    def __init__(self, script):
        self.script = list(script)  # per POST: "ok", "503-written", "503-lost", "422"
        self.subs = {}
        self.ids = (f"SUB-{i}" for i in itertools.count(1))
        self.http = SimpleNamespace(delete=self.delete)
        self.void_fails = False
        self.lookup_fails_after_first = False
        self.lookups = 0

    note_limit = None  # the real service keeps the first 40 characters of a note

    def _new(self, body):
        if self.note_limit and body.get("note"):
            body = {**body, "note": body["note"][:self.note_limit]}
        sid = next(self.ids)
        self.subs[sid] = {**body, "submission_id": sid, "status": "RECEIVED"}
        return sid

    def post_absence(self, body):
        step = self.script.pop(0) if self.script else "ok"
        if step == "ok":
            return FakeResponse(202, {"submission_id": self._new(body), "status": "RECEIVED"})
        if step == "503-written":
            self._new(body)
            return FakeResponse(503, {"error": "unavailable"})
        if step == "503-lost":
            return FakeResponse(503, {"error": "unavailable"})
        return FakeResponse(422, {"detail": {"error": "INVALID_DATE"}})

    def absences(self, **f):
        self.lookups += 1
        if self.lookup_fails_after_first and self.lookups > 1:
            from app.clients import ApiError
            raise ApiError(503, "unavailable")
        return [s for s in self.subs.values()
                if all(str(s.get(k)) == str(v) for k, v in f.items())]

    def delete(self, path):
        sid = path.rsplit("/", 1)[-1]
        if self.void_fails:
            return FakeResponse(503, {"error": "unavailable"})
        self.subs[sid]["status"] = "VOIDED"
        return FakeResponse(200, self.subs[sid])

    def get_absence(self, sid):
        s = self.subs[sid]
        if s["status"] == "RECEIVED":
            s["status"] = "POSTED"
        return s

    def live(self):
        return [s for s in self.subs.values() if s["status"] in ("RECEIVED", "POSTED")]
