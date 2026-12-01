"""Read a selected chat fact again from its contributing records, independently of model SQL."""
from datetime import date
from decimal import Decimal, InvalidOperation

from .kpis import KPI_COLUMNS
from .source_keys import RESOLVED_SOURCES


# Table names, key expressions and columns in verification SQL are application constants.
PROJECTIONS = {
    "contract": ("building", "name", "name client contractor department pricing markup fixed_fee coverage_billable "
                 "backup_template day_posts night_posts contract"),
    "employee": ("employee", "id", "id name job_class union_member employment_type shift hire_date termination_date "
                 "home_building payroll_id payroll_status"),
    "dispatch_posting": ("coverage", "posting_id", "posting_id building date shift reason status absent_text "
                         "absent_employee_id position worker_id covering_employee_id covering_name fill_type "
                         "base_rate burden overtime_dollars billable invoice_ref invoiced_amount on_site_in "
                         "on_site_out backup_note"),
    "invoice_line": ("invoice_line", "ref", "entity invoice invoice_date customer service_period site building "
                     "type service_date description amount posting_ref"),
    "gl_line": ("gl_line", "ref", "entity dept building account account_name week_ending amount"),
    "ar_document": ("ar_item", "entity||'/'||doc_no", "doc_no entity customer doc_type doc_date due_date "
                    "open_amount days_past_due bucket"),
}
ABSENCE_FIELDS = set(("employee_id employee_name payroll_id date shift building kind code rule decision submission_id "
                      "final_status reason confidence received_at received_basis message summary posting_id").split())
ROSTER_FIELDS = set("building date shift contracted employee_id employee_name role status clock_in clock_out code why posting_id".split())
SUM_FIELDS = {"fixed_fee", "markup", "day_posts", "night_posts", "base_rate", "burden", "overtime_dollars",
              "billable", "invoiced_amount", "amount", "open_amount", "days_past_due"}


def at_path(record: dict, field: str):
    value = record
    for part in field.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def same_scalar(actual, observed):
    """Allow the SQL/JSON representations of a scalar without coercing text identities or booleans."""
    if isinstance(actual, bool):
        return actual is observed or (isinstance(observed, str) and observed == str(actual).lower())
    if isinstance(actual, str):
        return bool(actual) and actual == observed
    if isinstance(actual, date):
        return actual == observed or (isinstance(observed, str) and observed in (str(actual), actual.isoformat()))
    if isinstance(actual, (int, float, Decimal)) and isinstance(observed, (int, float, Decimal, str)):
        if isinstance(observed, bool):
            return False
        try:
            value = Decimal(str(actual))
            return value.is_finite() and value == Decimal(str(observed))
        except (ValueError, InvalidOperation):
            return False
    return False


def _key(item):
    if not isinstance(item, dict):
        return None
    source, ref = item.get("source"), item.get("ref", item.get("source_ref"))
    if not isinstance(source, str) or not source or not isinstance(ref, (str, int)) or isinstance(ref, bool):
        return None
    if "source_ref" in item and str(item["source_ref"]) != str(ref):
        return None
    return (source, str(ref)) if str(ref) else None


def _ref_list(items):
    if not isinstance(items, list):
        return set()
    keys = {_key(item) for item in items}
    return set() if None in keys else keys


def _row_keys(row, name):
    direct = _key(row)
    if ("source" in row or "source_ref" in row or "ref" in row) and not direct:
        return set()
    if "refs" in row:
        items = row["refs"]
        keys = _ref_list(items.get(name) if isinstance(items, dict) else items)
        return keys if not direct or keys == {direct} else set()
    if direct:
        return {direct}
    posting = _key({"source": "dispatch_posting", "ref": row.get("posting_id")})
    return {posting} if posting else set()


def _sources(conn, keys):
    ordered = sorted(keys)
    rows = conn.execute(RESOLVED_SOURCES + """
        SELECT r.source, r.ref, r.stored_ref, s.data
        FROM resolved r JOIN source_record s ON (s.source,s.ref)=(r.source,r.stored_ref)
        """, [[s for s, _ in ordered], [r for _, r in ordered]])
    records = {(r["source"], r["stored_ref"]): r for r in rows}
    # Two aliases of one invoice must never be counted as separate contributors.
    return records if len(records) == len(keys) else {}


def _official(conn, row, name, keys, kpi):
    if kpi:
        if name not in KPI_COLUMNS or name == "building" or not isinstance(row.get("building"), str):
            return None
        official = conn.execute("SELECT building AS subject, figures->%s AS value, refs->%s AS refs "
                                "FROM kpi WHERE building=%s", [name, name, row["building"]]).fetchone()
    else:
        official = conn.execute("SELECT bucket AS subject, open_amount AS value, refs FROM ar_bucket "
                                "WHERE bucket=%s", [row["bucket"]]).fetchone()
    if not official or keys != _ref_list(official["refs"]):
        return None
    value = official["value"]
    if kpi and isinstance(value, str):
        try:
            value = Decimal(value)
        except InvalidOperation:
            return None
    return value, keys, official["subject"]


def _projected(conn, source, refs, field):
    projection = PROJECTIONS.get(source)
    if not projection or field not in projection[2].split():
        return {}
    table, key, _ = projection
    rows = conn.execute(f"SELECT {key} AS record_ref, {field} AS value FROM {table} WHERE {key}=ANY(%s)", [refs])
    return {r["record_ref"]: r["value"] for r in rows}


def _sum(conn, records, field):
    sources = {s for s, _ in records}
    if field not in SUM_FIELDS or len(sources) != 1:
        return None
    projection = PROJECTIONS.get(sources.pop())
    if not projection or field not in projection[2].split():
        return None
    table, key, _ = projection
    row = conn.execute(f"SELECT sum({field}) AS total, count({field}) AS contributors "
                       f"FROM {table} WHERE {key}=ANY(%s)", [[r for _, r in records]]).fetchone()
    return row["total"] if row["contributors"] == len(records) else None


def _roster(conn, row, field, keys):
    identity = ("building", "date", "shift")
    if not all(isinstance(row.get(k), (str, date)) for k in identity):
        return None
    if not any(isinstance(row.get(k), str) and row[k] for k in ("employee_id", "posting_id")):
        return None
    where = ["building=%s", "date::text=%s", "shift=%s"]
    args = [str(row[k]) for k in identity]
    for attr in ("employee_id", "posting_id"):
        if attr in row:
            where.append(f"{attr} IS NOT DISTINCT FROM %s")
            args.append(str(row[attr]) if row[attr] is not None else None)
    records = conn.execute(f"SELECT {field} AS value, building, date, shift, employee_id, posting_id, refs "
                           "FROM shift_roster WHERE " + " AND ".join(where) + " LIMIT 2", args).fetchall()
    if len(records) != 1 or _ref_list(records[0]["refs"]) != keys:
        return None
    record = records[0]
    subject = " / ".join(str(record[k]) for k in identity) + " / " + (record["employee_id"] or record["posting_id"])
    return record["value"], keys, subject


def _department(conn, row, keys):
    if not isinstance(row.get("code"), str) or any(s != "gl_line" for s, _ in keys):
        return None
    record = conn.execute("""
        SELECT d.code, d.gl_total, sum(g.amount) AS total, array_agg(g.ref) AS refs
        FROM department d JOIN gl_line g ON g.dept=d.code WHERE d.code=%s GROUP BY d.code
        """, [row["code"]]).fetchone()
    if record and record["total"] == record["gl_total"] and set(record["refs"]) == {r for _, r in keys}:
        return record["gl_total"], keys, record["code"]
    return None


def _client(conn, refs, field):
    rows = conn.execute(f"""
        SELECT b.name AS record_ref, c.name AS client, c.{field} AS value
        FROM building b JOIN client c ON c.name=b.client
        WHERE b.name=ANY(%s) AND b.name=ANY(c.buildings)""", [refs])
    return {r["record_ref"]: (r["value"], r["client"]) for r in rows}


def _absences(conn, row, keys, field):
    # A message can describe multiple employees or dates. Narrow to an identity before reading its fact.
    where = ["a.source=w.source", "a.source_ref=w.ref"]
    args = [[s for s, _ in keys], [r for _, r in keys]]
    if "id" in row or ("date" in row and "employee_id" in row):
        for attr in ("id", "date", "employee_id"):
            if attr in row:
                where.append(f"a.{attr}::text IS NOT DISTINCT FROM %s")
                args.append(str(row[attr]) if row[attr] is not None else None)
    records = conn.execute(f"""
        SELECT w.source, w.ref, event.* FROM unnest(%s::text[], %s::text[]) w(source,ref)
        CROSS JOIN LATERAL (
          SELECT {field} AS value, date, employee_id FROM absence a WHERE {" AND ".join(where)} LIMIT 2
        ) event""", args)
    matches = {}
    for rec in records:
        key = rec["source"], rec["ref"]
        if key in matches or any(k in row and str(rec[k]) != str(row[k]) for k in ("date", "employee_id")):
            matches[key] = None
        else:
            subject = " / ".join(str(rec[k]) for k in ("date", "employee_id") if rec[k] is not None)
            matches[key] = rec["value"], subject
    return matches


def match_fact(conn, row: dict, field: str, *, observed_run: dict | None = None) -> tuple[object, set[tuple[str, str]], str] | None:
    """Verify a column or data/figures path using only identities present in this observed row.

    Totals and counts take a JSON refs list. Official metrics additionally require their building
    or bucket and the complete metric-specific refs. A run is supplied separately by the server.
    """
    observed = at_path(row, field)
    if observed is None or isinstance(observed, (dict, list)) or field in {"source", "source_ref", "ref", "review_token"}:
        return None
    name = field.rsplit(".", 1)[-1]
    keys = _row_keys(row, name)
    if not keys:
        return None
    if observed_run is not None:
        if (field.startswith("data.") and _key(observed_run) == _key(row) and keys == {_key(observed_run)}
                and observed_run.get("source") == "pipeline_run"):
            actual = at_path(observed_run, field)
            if same_scalar(actual, observed):
                return actual, keys, ""
        return None
    if any(s == "pipeline_run" for s, _ in keys):
        return None
    records = _sources(conn, keys)
    if not records:
        return None
    flat_kpi = field in KPI_COLUMNS and field != "building" and "building" in row and "refs" in row
    kpi = field == "figures." + name or flat_kpi
    bucket = field == "open_amount" and isinstance(row.get("bucket"), str) and "refs" in row
    is_roster = field in ROSTER_FIELDS and isinstance(row.get("refs"), list) and (
        {"building", "date", "shift"} <= row.keys() or field in {"role", "contracted", "why", "clock_in", "clock_out"})
    if kpi or bucket or is_roster or field == "gl_total":
        if is_roster:
            result = _roster(conn, row, field, keys)
        elif field == "gl_total":
            result = _department(conn, row, keys)
        else:
            result = _official(conn, row, name, keys, kpi)
        return result if result and same_scalar(result[0], observed) else None
    if field == "record_count":
        return (len(keys), keys, "") if "refs" in row and same_scalar(len(keys), observed) else None
    if field.startswith("total_"):
        total = _sum(conn, records, field.removeprefix("total_"))
        return (total, keys, "") if "refs" in row and same_scalar(total, observed) else None
    candidates = {}
    absence_keys = [key for key in records if key[0] not in PROJECTIONS]
    absences = _absences(conn, row, absence_keys, field) if field in ABSENCE_FIELDS and absence_keys else {}
    for source in {s for s, _ in records}:
        refs = [r for s, r in records if s == source]
        projected = _projected(conn, source, refs, field)
        clients = _client(conn, refs, field) if source == "contract" and field in {"name", "contractor", "entity_code"} else {}
        for ref in refs:
            record = records[(source, ref)]
            key = source, record["ref"]
            data_field = field.removeprefix("data.")
            if "." not in field or field.startswith("data."):
                value = at_path(record["data"], data_field)
                if same_scalar(value, observed):
                    candidates[key] = value, ""
            match = absences.get((source, ref))
            if match and same_scalar(match[0], observed):
                candidates[key] = match
            elif (field in ABSENCE_FIELDS and source in ("area_manager_chat", "reception_log")
                  and ("source_ref" in row or "id" in row or {"date", "employee_id"} <= row.keys())):
                candidates.pop(key, None)
            if same_scalar(projected.get(ref), observed):
                candidates[key] = projected[ref], ""
            if ref in clients and same_scalar(clients[ref][0], observed):
                candidates[key] = clients[ref]
    if len(candidates) == 1:
        key, (value, subject) = candidates.popitem()
        return value, {key}, subject
    return None
