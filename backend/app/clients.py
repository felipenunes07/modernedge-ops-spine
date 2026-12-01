"""HTTP clients for the client's three systems.

All three are flaky on purpose (429 with Retry-After, 502/503 during processing,
expiring OAuth tokens). Every call goes through `_send`, which retries those.
"""

import logging
import time
from typing import Any

import httpx

from .config import Settings
from . import run_events as observe

log = logging.getLogger(__name__)

RETRYABLE = {429, 500, 502, 503, 504}


class ApiError(RuntimeError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


def _send(client: httpx.Client, method: str, url: str, attempts: int = 8, **kw) -> httpx.Response:
    delay = 0.5
    for attempt in range(1, attempts + 1):
        observe.count("api_calls")
        if attempt > 1:
            observe.count("api_retries")
        try:
            r = client.request(method, url, **kw)
        except httpx.TransportError as e:
            if attempt == attempts:
                raise
            log.warning("%s %s transport error %s, retrying", method, url, e)
        else:
            if r.status_code not in RETRYABLE:
                return r
            if attempt == attempts:
                return r
            retry_after = r.headers.get("Retry-After")
            if retry_after:
                try:
                    delay = max(delay, float(retry_after))
                except ValueError:
                    pass
            log.info("%s %s -> %s, retry %d", method, url, r.status_code, attempt)
        time.sleep(delay)
        delay = min(delay * 2, 8)
    raise AssertionError("unreachable")


class PayrollClient:
    def __init__(self, s: Settings):
        self.http = httpx.Client(base_url=s.payroll_url, headers={"X-API-Key": s.payroll_api_key}, timeout=30)

    def _json(self, method: str, path: str, **kw) -> Any:
        r = _send(self.http, method, path, **kw)
        if r.status_code >= 400:
            raise ApiError(r.status_code, r.text)
        return r.json()

    def codes(self) -> list[dict]:
        return self._json("GET", "/v1/codes")["codes"]

    def employees(self) -> list[dict]:
        out, page = [], 1
        while True:
            j = self._json("GET", "/v1/employees", params={"page": page, "page_size": 100})
            items = j.get("data") or j.get("employees") or j.get("items") or []
            out += items
            if not items or len(out) >= j.get("total", 0):
                return out
            page += 1

    def absences(self, **filters) -> list[dict]:
        out, page = [], 1
        while True:
            j = self._json("GET", "/v1/absences", params={**filters, "page": page, "page_size": 100})
            items = j.get("absences", [])
            out += items
            if not items or len(out) >= j.get("total", 0):
                return out
            page += 1

    def get_absence(self, submission_id: str) -> dict:
        return self._json("GET", f"/v1/absences/{submission_id}")

    def post_absence(self, body: dict) -> httpx.Response:
        """Single attempt on purpose: the writer decides about retries after checking for duplicates."""
        observe.count("api_calls")
        return self.http.post("/v1/absences", json=body)


class DispatchClient:
    def __init__(self, s: Settings):
        self.s = s
        self.http = httpx.Client(base_url=s.dispatch_url, timeout=30)
        self._token: str | None = None
        self._token_expiry = 0.0

    def _auth(self) -> dict:
        if not self._token or time.time() > self._token_expiry - 30:
            r = _send(
                self.http, "POST", "/oauth/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.s.dispatch_client_id,
                    "client_secret": self.s.dispatch_client_secret,
                },
            )
            if r.status_code >= 400:
                raise ApiError(r.status_code, r.text)
            j = r.json()
            self._token = j["access_token"]
            self._token_expiry = time.time() + float(j.get("expires_in", 300))
        return {"Authorization": f"Bearer {self._token}"}

    def _get(self, path: str, **params) -> Any:
        for attempt in range(3):
            if attempt:
                observe.count("api_retries")
            r = _send(self.http, "GET", path, params=params, headers=self._auth())
            if r.status_code == 401:
                self._token = None  # token expired mid-run
                continue
            if r.status_code >= 400:
                raise ApiError(r.status_code, r.text)
            return r.json()
        raise ApiError(401, "could not authenticate to dispatch")

    def _all(self, path: str) -> list[dict]:
        out, cursor = [], None
        while True:
            params = {"limit": 50}
            if cursor:
                params["cursor"] = cursor
            j = self._get(path, **params)
            out += j["data"]
            cursor = j.get("next_cursor")
            if not cursor:
                return out

    def sites(self) -> list[dict]:
        j = self._get("/v2/sites")
        return j["data"] if isinstance(j, dict) else j

    def workers(self) -> list[dict]:
        return self._all("/v2/workers")

    def postings(self) -> list[dict]:
        return self._all("/v2/postings")


class FinanceClient:
    def __init__(self, s: Settings):
        self.http = httpx.Client(base_url=s.finance_url, auth=(s.finance_user, s.finance_password), timeout=60)

    def _json(self, method: str, path: str, **kw) -> Any:
        r = _send(self.http, method, path, **kw)
        if r.status_code >= 400:
            raise ApiError(r.status_code, r.text)
        return r.json()

    def entities(self) -> list[dict]:
        return self._json("GET", "/api/v1/entities")["items"]

    def customers(self) -> list[dict]:
        out, offset = [], 0
        while True:
            j = self._json("GET", "/api/v1/customers", params={"offset": offset, "limit": 100})
            out += j["items"]
            offset += len(j["items"])
            if not j["items"] or offset >= j.get("total", 0):
                return out

    def sites(self) -> list[dict]:
        return self._json("GET", "/api/v1/sites")["items"]

    def report(self, report_code: str, entity_code: str, period: str, max_submits: int = 5) -> str:
        """Submit, poll, download. A FAILED job is resubmitted, as the API docs ask."""
        for attempt in range(max_submits):
            if attempt:
                observe.count("api_retries")
            job = self._json("POST", "/api/v1/reports",
                             json={"report_code": report_code, "entity_code": entity_code, "period": period})
            job_id = job["job_id"]
            deadline = time.time() + 120
            while time.time() < deadline:
                st = self._json("GET", f"/api/v1/reports/{job_id}")
                if st["status"] == "COMPLETE":
                    r = _send(self.http, "GET", f"/api/v1/reports/{job_id}/file")
                    if r.status_code >= 400:
                        raise ApiError(r.status_code, r.text)
                    return r.text
                if st["status"] == "FAILED":
                    log.warning("report %s %s failed: %s, resubmitting", report_code, entity_code, st.get("error"))
                    break
                time.sleep(0.5)
        raise ApiError(0, f"report {report_code}/{entity_code}/{period} did not complete")
