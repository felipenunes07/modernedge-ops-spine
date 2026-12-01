import csv
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import psycopg
from psycopg.types.json import Jsonb
import pytest

from app.chat import Citation, verify_citations
from app.contracts import BuildingTerms, WageSchedule
from app.coverage import build_coverage, match_invoices, stored_calculation
from app.exceptions import ExceptionLog
from app.finance_reports import InvoiceLine, merge_invoice_registers
from app.kpis import compute_kpis
from app.resolve import Building
from app.store import Store
from app.ties import tie_outs

D = Decimal
DAY, START, END = date(2039, 4, 8), date(2039, 4, 1), date(2039, 4, 30)
TERMS = BuildingTerms("Lake Annex", "Client", "Issuer", 1, 1, "COST_PLUS", None, D(".1"), True, "A", "terms.pdf")


def shift(posting, fill, markup):
    terms = replace(TERMS, markup=markup)
    buildings = {terms.name: Building(terms.name, terms.client, terms.contractor, terms)}
    post = {"posting_id": posting, "site_id": "S", "shift_date": DAY.isoformat(), "shift": "D", "status": "FILLED",
            "events": [{"type": "ASSIGNED", "worker_id": "W", "fill_type": fill}]}
    worker = SimpleNamespace(id="E", hr=SimpleNamespace(job_class="L", union_member=False, employment_type="PERMANENT"))
    wages = WageSchedule({}, {"L": D("20")}, D(".25"), D(".25"))
    rows = build_coverage([post], {"S": terms.name}, buildings, {"W": worker}, {}, wages, (START, END), ExceptionLog())
    return rows[0], buildings


def test_accrual_and_entity_identity_reconcile_late_coverage():
    one, buildings = shift("DX-011", "STANDARD", D(".1"))
    two, _ = shift("DX-012", "STANDARD", D(".1"))
    base = InvoiceLine("A", "100", DAY, "1", "Client", "2039-04", TERMS.name, 1, "CONTRACT", DAY, "Fee", D("50"))
    late = replace(base, entity="B", invoice_date=date(2039, 5, 2), type="COVERAGE",
                   description="Cover day (reference: DX-011)", amount=D("220"))
    next_month = replace(late, invoice="101", type="CONTRACT", service_period="2039-05")
    lines = merge_invoice_registers([base, base], [base, late, next_month], ExceptionLog())
    assert [line.ref for line in lines] == ["A/100#1", "B/100#1", "B/101#1"]
    assert late.posting_ref == "DX-011"
    match_invoices([one, two], lines, buildings, "2039-04", ExceptionLog())
    assert one.invoice_line is late and two.invoice_line is None
    kpis = compute_kpis(buildings, {}, [], [one,two], lines, [], "2039-04", START, END, ExceptionLog())
    k = kpis[TERMS.name]
    assert k.revenue == D("270") and k.refs["revenue"] == [base.ref, late.ref]
    assert k.unbilled_coverage_count == 1 and k.unbilled_coverage_dollars == D("220")
    result = SimpleNamespace(settings=SimpleNamespace(period="2039-04"), invoice_lines=lines, kpis=kpis,
                             gl_lines=[], buildings=buildings)
    tie = tie_outs(result)[0]
    assert tie.ok and tie.right == D("270") and [ref["ref"] for ref in tie.refs] == [base.ref, late.ref]


@pytest.mark.parametrize("fill,markup,expected", [("STANDARD", None, None), (None, D(".1"), None),
                        ("UNKNOWN", D(".1"), None), ("OT", D("0"), D("300")), ("STANDARD", D(".1"), D("220"))])
def test_unpriced_shifts_keep_their_count_and_never_become_zero(fill, markup, expected):
    row, buildings = shift("DX-1", fill, markup)
    assert row.billable == expected
    calc = stored_calculation({"date": DAY, "base_rate": row.base_rate, "burden": row.burden, "fill_type": fill},
                              {"coverage_billable": True, "markup": markup})
    assert (D(calc["computed"]) if calc["computed"] is not None else None) == expected
    data = compute_kpis(buildings, {}, [], [row], [], [], "2039-04", START, END, ExceptionLog())[TERMS.name].row()
    assert data["unbilled_coverage_count"] == 1
    assert data["unbilled_coverage_dollars"] == ("" if expected is None else f"{expected:.2f}")


def test_old_and_new_invoice_citations_are_unambiguous(scratch_db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", scratch_db_url)
    from app import api
    Store(scratch_db_url)
    monkeypatch.setattr(api, "settings", replace(api.settings, database_url=scratch_db_url))
    with psycopg.connect(scratch_db_url, autocommit=True) as db:
        for ref, entity, invoice in [("LEG#1","A","LEG"), ("A/NEW#2","A","NEW"), ("A/C#3","A","C"), ("B/C#3","B","C")]:
            db.execute("INSERT INTO source_record VALUES ('invoice_line',%s,%s)",
                       [ref,Jsonb({"entity":entity,"invoice":invoice,"line":int(ref.split("#")[-1])})])
    ids = ["LEG#1", "A/LEG#1", "NEW#2", "A/NEW#2", "C#3", "A/C#3", "B/C#3"]
    pairs = [("invoice_line", ref) for ref in ids]
    resolved = {r["ref"]:r["data"]["entity"] for r in api.stored_sources(pairs)}
    assert resolved == {key: ("B" if key == "B/C#3" else "A") for key in ids if key != "C#3"}
    good,bad = verify_citations(scratch_db_url, [Citation(source=source,ref=ref) for source,ref in pairs])
    assert {r["ref"] for r in good} == set(resolved)
    assert [r["ref"] for r in bad] == ["C#3"]


def test_two_issuers_publish_the_same_invoice_and_line(scratch_db_url, tmp_path):
    from app.config import Settings
    from app.pipeline import ApiSnapshot, process
    from tests.fakes import FakePayroll
    from tests.golden.extractions import FixtureReader
    from tests.test_golden import DATA, SNAP

    if not DATA.exists() or not (SNAP / "api_snapshot.json").exists():
        pytest.skip("sample data or API snapshot not present")

    snap = ApiSnapshot.load(SNAP)
    first, second = [entity["entity_code"] for entity in snap.entities]
    header = "Invoice,Inv Date,Cust No,Customer,Svc Period,Site,Ln,Type,Svc Date,Description,Amount\n"
    invoice = "QA-471"
    first_line = f"{invoice},10/31/26,1,Test,2026-10,Halcyon Tower,1,CONTRACT,10/31/26,Fee,17.25\n"
    late_line = f"{invoice},11/02/26,2,Test,2026-10,Corlett Building,1,CONTRACT,10/31/26,Fee,6.75\n"
    future_line = "QA-472,11/03/26,2,Test,2026-11,Corlett Building,1,CONTRACT,11/03/26,Fee,1000.00\n"
    snap.reports.update({
        f"INV_REG/{first}/2026-10": header + first_line,
        f"INV_REG/{first}/2026-11": header + first_line,  # Same issuing entity and line in both extracts.
        f"INV_REG/{second}/2026-10": header,
        f"INV_REG/{second}/2026-11": header + late_line + future_line,
    })
    settings = Settings(data_dir=DATA, output_dir=tmp_path / "outputs", database_url=scratch_db_url,
                        period="2026-10", payroll_mode="dry-run")
    process(settings, snap, FixtureReader(), FakePayroll([]), store=Store(scratch_db_url))

    expected = {(first, f"{first}/{invoice}#1", D("17.25")), (second, f"{second}/{invoice}#1", D("6.75"))}
    with psycopg.connect(scratch_db_url) as db:
        ledger = db.execute("SELECT entity, ref, amount FROM invoice_line WHERE invoice=%s", [invoice]).fetchall()
        sources = db.execute("""SELECT data->>'entity', ref, (data->>'amount')::numeric FROM source_record
                                WHERE source='invoice_line' AND data->>'invoice'=%s""", [invoice]).fetchall()
        tie = db.execute("SELECT data FROM tie WHERE data->>'check'='revenue'").fetchone()[0]
    assert set(ledger) == set(sources) == expected
    assert tie["ok"] and tie["exact"] and tie["left"] == tie["right"] == "24.00"
    assert sorted(row["ref"] for row in tie["refs"] if row["source"] == "invoice_line") == sorted(
        [f"{first}/{invoice}#1", f"{second}/{invoice}#1"])

    with (settings.output_dir / "kpis_by_building.csv").open(newline="", encoding="utf-8") as f:
        revenue = {row["building"]: D(row["revenue"]) for row in csv.DictReader(f)}
    assert revenue["Halcyon Tower"] == D("17.25") and revenue["Corlett Building"] == D("6.75")
    assert sum(revenue.values()) == D("24.00")
    refs = [f"{first}/{invoice}#1", f"{second}/{invoice}#1", f"{invoice}#1"]
    verified, ambiguous = verify_citations(scratch_db_url, [Citation(source="invoice_line", ref=ref) for ref in refs])
    assert {item["ref"] for item in verified} == set(refs[:2])
    assert [item["ref"] for item in ambiguous] == refs[2:]
