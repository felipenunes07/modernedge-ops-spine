"""Billing and coverage edge cases: rounding, ambiguous invoice lines, billed amounts that disagree."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.coverage import Coverage, cents, match_invoices
from app.exceptions import ExceptionLog
from app.finance_reports import InvoiceLine


def test_rounding_is_half_up_to_the_cent():
    assert cents(Decimal("2.345")) == Decimal("2.35")
    assert cents(Decimal("2.335")) == Decimal("2.34")
    assert cents(Decimal("227.976")) == Decimal("227.98")
    assert cents(Decimal("-1.005")) == Decimal("-1.01")


def cov(pid, d, shift="N", billable="227.98", name=("Maria", "Hernandez")):
    emp = SimpleNamespace(hr=SimpleNamespace(first_name=name[0], last_name=name[1].upper()), id=pid)
    return Coverage({"posting_id": pid}, "Meridian Plaza", d, shift, "CALLOUT", "FILLED", "", None, "W", "STANDARD",
                    emp, billable=Decimal(billable))


def line(ln, desc, amount, d=date(2026, 10, 14)):
    return InvoiceLine("NBS", "NBS-1", date(2026, 10, 19), "C", "Meridian", "2026-10", "Meridian Plz", ln, "COVERAGE",
                       d, desc, Decimal(amount))


BUILDINGS = {"Meridian Plaza": SimpleNamespace(name="Meridian Plaza")}


def test_two_postings_a_line_cannot_tell_apart_are_left_unmatched_and_flagged():
    a, b = cov("P-1", date(2026, 10, 14)), cov("P-2", date(2026, 10, 14), name=("Teuta", "Berisha"))
    b.billable = Decimal("227.98")
    log = ExceptionLog()
    match_invoices([a, b], [line(1, "Coverage 10/14 Night", "227.98")], BUILDINGS, "2026-10", log)
    assert a.invoice_line is None and b.invoice_line is None
    assert any("matches 2 postings" in r.issue for r in log.rows)


def test_the_replacement_name_and_then_the_amount_break_ties():
    a, b = cov("P-1", date(2026, 10, 14)), cov("P-2", date(2026, 10, 14), billable="292.67", name=("Teuta", "Berisha"))
    log = ExceptionLog()
    match_invoices([a, b], [line(1, "Coverage 10/14 Night - replacement Teuta Berisha", "292.67"),
                            line(2, "Coverage 10/14 Night", "227.98")], BUILDINGS, "2026-10", log)
    assert (a.invoice_line.line, b.invoice_line.line) == (2, 1)


def test_a_billed_amount_that_disagrees_with_the_formula_is_flagged_but_counts_as_billed():
    a = cov("P-1", date(2026, 10, 14))
    log = ExceptionLog()
    match_invoices([a], [line(1, "Coverage 10/14 Night (ref P-1)", "200.00")], BUILDINGS, "2026-10", log)
    assert a.invoice_line is not None and a.invoice_amount_mismatch
    assert any("agreement formula gives 227.98" in r.issue for r in log.rows)


def test_a_posting_billed_twice_is_flagged():
    a = cov("P-1", date(2026, 10, 14))
    log = ExceptionLog()
    match_invoices([a], [line(1, "Coverage 10/14 Night (ref P-1)", "227.98"), line(2, "Coverage again (ref P-1)", "227.98")],
                   BUILDINGS, "2026-10", log)
    assert any("billed more than once" in r.issue for r in log.rows)


def test_a_line_citing_an_unknown_posting_is_flagged():
    log = ExceptionLog()
    match_invoices([], [line(1, "Coverage 10/14 Night (ref P-999)", "227.98")], BUILDINGS, "2026-10", log)
    assert any("unknown posting P-999" in r.issue for r in log.rows)
