"""The model's SQL can select and rename columns. Recheck each against the cited identity."""
from decimal import Decimal

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.chat_evidence import match_fact
from app.store import Store


def ref(source, key):
    return {"source": source, "ref": key}


POSTINGS = [ref("dispatch_posting", k) for k in ("P1", "P2")]
ITEMS = [ref("ar_document", k) for k in ("AC/1", "AC/2")]


@pytest.fixture(scope="module")
def reader(scratch_db_url):
    Store(scratch_db_url)
    with psycopg.connect(scratch_db_url) as db:
        for item in POSTINGS + ITEMS:
            db.execute("INSERT INTO source_record VALUES (%s,%s,'{}')", [item["source"], item["ref"]])
        db.execute("""INSERT INTO source_record VALUES
                    ('reception_log','M1','{"reason":"family matter"}'),
                    ('invoice_line','A/666#1','{"entity":"A","invoice":"666","line":1}'),
                    ('contract','Lake','{}'), ('gl_line','G1','{}'), ('gl_line','G2','{}'), ('gl_line','G3','{}'),
                    ('punch','042','{}'),
                    ('employee','E2','{"name":"name as received"}')""")
        db.execute("INSERT INTO employee(id,name) VALUES ('E2','Resolved name')")
        db.execute("INSERT INTO coverage(posting_id,billable,reason) VALUES ('P1',18.15,'CALLOUT'),('P2',9,'VACATION')")
        db.execute("""INSERT INTO absence(source,source_ref,date,employee_id,decision)
                    VALUES ('reception_log','M1','2039-01-05','E2','written'),
                           ('reception_log','M1','2039-01-06','E2','held_for_review')""")
        db.execute("INSERT INTO ar_item(entity,doc_no,open_amount) VALUES ('AC','1',-5),('AC','2',20)")
        db.execute("INSERT INTO ar_bucket VALUES ('current',15,0,%s)", [Jsonb(ITEMS)])
        db.execute("INSERT INTO kpi VALUES ('Lake',%s,%s)",
                   [Jsonb({"fill_rate":"0.5000"}), Jsonb({"fill_rate":POSTINGS})])
        db.execute("INSERT INTO invoice_line(ref,amount) VALUES ('A/666#1',12)")
        db.execute("INSERT INTO gl_line(ref,dept,amount) VALUES "
                   "('G1','04',8),('G2','04',-3),('G3','05',1000000000000000000000000000000.01)")
        db.execute("INSERT INTO department(code,gl_total) VALUES ('04',5)")
        db.execute("INSERT INTO building(name,client) VALUES ('Lake','Lake Partners')")
        db.execute("INSERT INTO client(name,buildings,entity_code) VALUES ('Lake Partners','{Lake}','AC')")
        db.execute("""INSERT INTO shift_roster(building,date,shift,employee_id,status,role,clock_in,why,refs) VALUES
                       ('Lake','2039-01-05','DAY','E2','present','assigned','2039-01-05 07:02',NULL,%s),
                       ('Lake','2039-01-06','DAY','E2','absent','assigned',NULL,'callout',%s),
                       ('Lake','2039-01-07','DAY','E2','present','assigned',NULL,NULL,%s),
                       ('Lake','2039-01-07','DAY','E2','absent','assigned',NULL,NULL,%s)""",
                   [Jsonb([ref("employee","E2"), ref("punch","042")]), Jsonb([ref("employee","E2"), ref("reception_log","M1")]),
                    Jsonb([ref("employee","E2")]), Jsonb([ref("employee","E2")])])
    with psycopg.connect(scratch_db_url, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL ROLE spine_reader")
        yield conn


def test_shared_absence_message_requires_an_identity(reader):
    row = {"source":"reception_log", "source_ref":"M1", "decision":"written"}
    keys = {("reception_log", "M1")}
    assert match_fact(reader, row, "decision") is None
    row.update(date="2039-01-05", employee_id="E2")
    assert match_fact(reader, row, "decision") == ("written", keys, "2039-01-05 / E2")
    assert match_fact(reader, {**row, "date":"2039-01-06"}, "decision") is None
    assert match_fact(reader, {**row, "date":"2039-01-07", "reason":"family matter"}, "reason") is None
    assert match_fact(reader, {**row, "employee_id":"E3"}, "decision") is None


def test_raw_and_resolved_fields_both_require_the_observed_value(reader):
    row = ref("employee", "E2")
    for name in ("Resolved name", "name as received"):
        assert match_fact(reader, {**row, "name":name}, "name") == (name, {("employee","E2")}, "")
    assert match_fact(reader, {**row, "data":{"name":"Resolved name"}}, "data.name") is None
    assert match_fact(reader, {**row, "name":"Other name"}, "name") is None
    selected = {"reason":"VACATION", "refs":POSTINGS}
    assert match_fact(reader, selected, "reason") == ("VACATION", {("dispatch_posting","P2")}, "")
    assert match_fact(reader, {"posting_id":"P1", "reason":"VACATION"}, "reason") is None


@pytest.mark.parametrize(("row","field","value","subject"), [
    ({"building":"Lake","figures":{"fill_rate":"0.5000"},"refs":{"fill_rate":POSTINGS}},
     "figures.fill_rate", Decimal(".5"), "Lake"),
    ({"building":"Lake","fill_rate":.5,"refs":POSTINGS}, "fill_rate", Decimal(".5"), "Lake"),
    ({"building":"Lake","fill_rate":.5,"refs":POSTINGS[:1]}, "fill_rate", None, ""),
    ({"bucket":"current","open_amount":15,"refs":ITEMS}, "open_amount", Decimal(15), "current"),
    ({"bucket":"current","open_amount":15,"refs":ITEMS[::-1][:1]}, "open_amount", None, ""),
    ({"total_billable":"27.15","refs":POSTINGS}, "total_billable", Decimal("27.15"), ""),
    ({"total_amount":"1000000000000000000000000000008.01","refs":[ref("gl_line","G3"),ref("gl_line","G1")]},
     "total_amount", Decimal("1000000000000000000000000000008.01"), ""),
    ({"total_open_amount":"15.0","refs":ITEMS}, "total_open_amount", Decimal(15), ""),
    ({"total_billable":15,"refs":POSTINGS}, "total_billable", None, ""),
    ({"total_open_amount":15,"refs":POSTINGS}, "total_open_amount", None, ""),
    ({"record_count":2,"refs":ITEMS + ITEMS[:1]}, "record_count", 2, ""),
    ({"record_count":3,"refs":ITEMS + ITEMS[:1]}, "record_count", None, ""),
    ({"record_count":2,"refs":ITEMS[:1] + [ref("ar_document","AC/404")]}, "record_count", None, ""),
    ({"record_count":2,"refs":[ref("invoice_line","666#1"), ref("invoice_line","A/666#1")]}, "record_count", None, ""),
])
def test_all_contributors_are_required(reader, row, field, value, subject):
    result = match_fact(reader, row, field)
    if value is None:
        assert result is None
    else:
        refs = row["refs"]["fill_rate"] if isinstance(row["refs"], dict) else row["refs"]
        assert result == (value, {(r["source"], r["ref"]) for r in refs}, subject)


def test_only_the_observed_server_run_can_verify_a_run_field(reader):
    row = {**ref("pipeline_run", "run1"), "data":{"payroll":{"confirmed_posted":4}}}
    field = "data.payroll.confirmed_posted"
    assert match_fact(reader, row, field) is None
    assert match_fact(reader, row, field, observed_run=row) == (4, {("pipeline_run","run1")}, "")
    assert match_fact(reader, row, field, observed_run={**row,"data":{"payroll":{"confirmed_posted":2}}}) is None


def test_shift_facts_require_the_complete_roster_identity_and_its_sources(reader):
    refs = [ref("employee","E2"), ref("punch","042")]
    row = {"building":"Lake", "date":"2039-01-05", "shift":"DAY", "employee_id":"E2", "refs":refs, "status":"present"}
    assert match_fact(reader, row, "status") == ("present", {("employee","E2"), ("punch","042")}, "Lake / 2039-01-05 / DAY / E2")
    assert match_fact(reader, {**row, "clock_in":"2039-01-05 07:02:00"}, "clock_in")
    assert match_fact(reader, {**row, "date":"2039-01-06"}, "status") is None
    assert match_fact(reader, {**row, "date":"2039-01-07","refs":refs[:1]}, "status") is None
    assert match_fact(reader, {**row, "refs":refs[:1]}, "status") is None
    assert match_fact(reader, {**row, "employee_id":"E3"}, "status") is None
    assert match_fact(reader, {**row, "role":"covering"}, "role") is None


def test_related_client_and_department_records(reader):
    key = ref("contract","Lake")
    assert match_fact(reader, {**key, "entity_code":"AC"}, "entity_code") == ("AC", {("contract","Lake")}, "Lake Partners")
    assert match_fact(reader, {**key, "entity_code":"WRONG"}, "entity_code") is None
    refs = [ref("gl_line", k) for k in ("G1","G2")]
    row = {"code":"04", "gl_total":5, "refs":refs}
    assert match_fact(reader, row, "gl_total") == (Decimal(5), {("gl_line","G1"),("gl_line","G2")}, "04")
    assert match_fact(reader, {**row, "refs":refs[:1]}, "gl_total") is None
