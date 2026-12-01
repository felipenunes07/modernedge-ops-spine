from datetime import date
from decimal import Decimal

from app.finance_reports import money, parse_ar_open, parse_gl_labor, parse_invoice_register, register_total

INV = """NORTHGATE BUILDING SERVICES LLC
INVOICE REGISTER     PERIOD: 2026-10     RUN: 11/02/26 06:14

Invoice,Inv Date,Cust No,Customer,Svc Period,Site,Ln,Type,Svc Date,Description,Amount
NBS-40311,10/31/26,C-1001,Halcyon Properties,2026-10,Halcyon Twr,1,CONTRACT,,Contract cleaning,"72,400.00"
NBS-40314,10/05/26,C-1002,Meridian Realty Partners,2026-10,Meridian 1,1,COVERAGE,10/02/26,Coverage 10/02 Night - overtime Jose Hernandez (ref P-1002-001),461.78
CM-NBS-40817,10/27/26,C-1002,Meridian Realty Partners,2026-10,Meridian 1,1,CREDIT,10/14/26,Service credit,"(1,250.00)"
,,,,,,,,,REPORT TOTAL,"71,611.78"
"""

AR = """ENTITY|CUST_NO|CUST_NAME|DOC_TYPE|DOC_NO|APPLY_TO|DOC_DATE|DUE_DATE|AMOUNT
NBS|C-1002|Meridian|INV|NBS-39784||30-SEP-26|30-OCT-26|127049.99
NBS|C-1002|Meridian|PMT|PMT-624621|NBS-39784|27-OCT-26||76229.99-
NBS|C-1002|Meridian|CM|CM-NBS-40817||27-OCT-26||1250.00-
*** END OF REPORT *** 3 RECORDS AS OF 31-OCT-26
"""

GL = """
                   NORTHGATE BUILDING SERVICES LLC                    PAGE   1
PERIOD 2026-10

DEPT  ACCT  ACCOUNT NAME                        WK ENDING           AMOUNT
----  ----  ----------------------------------  ----------  --------------
410   5100  WAGES - STRAIGHT TIME               10/04/26          4,491.20
410   5200  PAYROLL TAXES AND UNION BENEFITS    11/01/26          3,381.82
            DEPT 410 TOTAL                                        7,873.02

            ENTITY TOTAL                                          7,873.02
"""


def test_money_formats():
    assert money('72,400.00') == Decimal("72400.00")
    assert money("(1,250.00)") == Decimal("-1250.00")
    assert money("1250.00-") == Decimal("-1250.00")


def test_invoice_register():
    lines = parse_invoice_register("NBS", INV)
    assert len(lines) == 3
    assert lines[0].amount == Decimal("72400.00") and lines[0].service_date is None
    assert lines[1].posting_ref == "P-1002-001" and lines[1].service_date == date(2026, 10, 2)
    assert lines[2].amount == Decimal("-1250.00")
    assert sum(l.amount for l in lines) == register_total(INV)


def test_ar_open():
    docs = parse_ar_open(AR)
    assert [d.doc_type for d in docs] == ["INV", "PMT", "CM"]
    assert docs[0].due_date == date(2026, 10, 30)
    assert docs[1].amount == Decimal("-76229.99") and docs[1].apply_to == "NBS-39784"
    assert docs[2].due_date is None


def test_gl_labor_ties_to_its_own_totals():
    rep = parse_gl_labor("NBS", GL)
    assert len(rep.lines) == 2
    assert rep.lines[1].week_ending == date(2026, 11, 1)
    assert sum(l.amount for l in rep.lines) == rep.dept_totals["410"] == rep.entity_total


PAGED_INV = INV.replace(",,,,,,,,,REPORT TOTAL", """NORTHGATE BUILDING SERVICES LLC
INVOICE REGISTER     PERIOD: 2026-10     PAGE 2

Invoice,Inv Date,Cust No,Customer,Svc Period,Site,Ln,Type,Svc Date,Description,Amount
NBS-40399,10/31/26,C-1001,Halcyon Properties,2026-10,Halcyon Twr,1,SUNDRY,,Extra,"1,000.00"
,,,,,,,,,REPORT TOTAL""").replace('"71,611.78"', '"72,611.78"')


def test_invoice_register_survives_a_page_break():
    lines = parse_invoice_register("NBS", PAGED_INV)
    assert [l.invoice for l in lines] == ["NBS-40311", "NBS-40314", "CM-NBS-40817", "NBS-40399"]
    assert sum(l.amount for l in lines) == register_total(PAGED_INV) == Decimal("72611.78")


def test_ar_open_with_a_banner_above_the_header():
    docs = parse_ar_open("NORTHGATE BUILDING SERVICES LLC\nOPEN RECEIVABLES AS OF 31-OCT-26\n\n" + AR)
    assert [d.doc_no for d in docs] == ["NBS-39784", "PMT-624621", "CM-NBS-40817"]


def test_money_credit_suffix():
    assert money("1,250.00 CR") == Decimal("-1250.00")
    assert money("1,250.00 DR") == Decimal("1250.00")


def test_schedule_b_building_names_may_start_with_a_digit():
    from pathlib import Path

    from app.contracts import parse_agreement
    from app.exceptions import ExceptionLog
    text = ('MASTER SERVICES AGREEMENT by and between Acme Realty ("Client") and Northgate LLC ("Contractor"). '
            "SCHEDULE B: BUILDINGS Building Day posts Night posts Pricing basis Coverage labor "
            "100 Main Street 2 5 Fixed monthly fee of $10,000.00 Included in the fixed fee. Not separately billable. "
            "Tower 2 3 8 Cost plus 10% on Contractor's labor cost (base wages plus burden) "
            "Billable at cost plus the same markup, subject to Exhibit C. Posts are staffed Monday to Friday.")
    terms = parse_agreement(Path("x.pdf"), text, ExceptionLog())
    assert [(t.name, t.day_posts, t.night_posts, t.pricing) for t in terms] == [
        ("100 Main Street", 2, 5, "FIXED"), ("Tower 2", 3, 8, "COST_PLUS")]


GL_VARIANTS = """
                   NORTHGATE BUILDING SERVICES LLC                    PAGE   1
PERIOD 2026-10
DEPT  ACCT  ACCOUNT NAME                        WK ENDING           AMOUNT
----  ----  ----------------------------------  ----------  --------------
410   5100  WAGES - STRAIGHT TIME               10/04/2026        4,491.20
410   5150  WAGES - OVERTIME AND
            HOLIDAY PREMIUM                     10/11/26            812.40
410   5300  WORKERS COMP ADJUSTMENT             10/18/26           (120.00)
410   5310  ACCRUAL REVERSAL                    10/25/26            50.00-
            DEPT 410 TOTAL                                        5,133.60

                   NORTHGATE BUILDING SERVICES LLC                    PAGE   2
PERIOD 2026-10
DEPT  ACCT  ACCOUNT NAME                        WK ENDING           AMOUNT
----  ----  ----------------------------------  ----------  --------------
0420  5100  WAGES - STRAIGHT TIME               11/01/26          1000
            DEPT 0420 TOTAL                                       1,000.00

            ENTITY TOTAL                                          6,133.60
"""


def test_gl_variants_wrapped_names_negatives_page_breaks_and_whole_dollar_amounts():
    rep = parse_gl_labor("NBS", GL_VARIANTS)
    assert [(l.dept, l.account, l.amount) for l in rep.lines] == [
        ("410", "5100", Decimal("4491.20")), ("410", "5150", Decimal("812.40")),
        ("410", "5300", Decimal("-120.00")), ("410", "5310", Decimal("-50.00")), ("420", "5100", Decimal("1000"))]
    assert rep.lines[1].account_name == "WAGES - OVERTIME AND HOLIDAY PREMIUM"
    assert sum(l.amount for l in rep.lines) == rep.entity_total and rep.unparsed == []


def test_a_gl_row_that_starts_but_never_finishes_is_reported_not_dropped():
    text = GL.replace("410   5200", "410   5250  SOMETHING CUT OFF\n410   5200")
    rep = parse_gl_labor("NBS", text)
    assert any("5250" in u for u in rep.unparsed)


AR_VARIANTS = """ENTITY|CUST_NO|CUST_NAME|DOC_TYPE|DOC_NO|APPLY_TO|DOC_DATE|DUE_DATE|AMOUNT
NBS|C-1002|Meridian|inv|NBS-39784||09/30/2026|10/30/2026|127,049
NBS|C-1002|Meridian|Payment|PMT-1|nbs-39784|27-OCT-26||$76,229.99 CR
NBS|C-1002|Meridian|Debit Memo|DM-1||2026-10-15|2026-11-14|500.00
NBS|C-1003|Smith & Sons|INV|NBS-1||01-OCT-26|31-OCT-26|(25.00)
*** END OF REPORT *** 4 RECORDS AS OF 31-OCT-26
"""

INV_VARIANTS = """NORTHGATE BUILDING SERVICES LLC
INVOICE REGISTER     PERIOD: 2026-10

Invoice,Inv Date,Cust No,Customer,Svc Period,Site,Ln,Type,Svc Date,Description,Amount
NBS-1,2026-10-31,C-1001,"Halcyon, LLC",Oct 2026,Halcyon Twr,1,contract,,Contract cleaning,72400
NBS-2,10/05/26,C-1002,Meridian,10/2026,Meridian 1,1,COVERAGE,10/02/26,"Coverage 10/02 Night, ref P-1002-001",$461.78
,,,,,,,,,REPORT TOTAL,"72,861.78"
"""


def test_ar_variants_lowercase_and_spelled_types_mixed_dates_cr_and_whole_dollars():
    docs = parse_ar_open(AR_VARIANTS)
    assert [(d.doc_type, d.doc_date, d.due_date, d.amount) for d in docs] == [
        ("INV", date(2026, 9, 30), date(2026, 10, 30), Decimal("127049")),
        ("PMT", date(2026, 10, 27), None, Decimal("-76229.99")),
        ("DM", date(2026, 10, 15), date(2026, 11, 14), Decimal("500.00")),
        ("INV", date(2026, 10, 1), date(2026, 10, 31), Decimal("-25.00"))]


def test_invoice_register_variants_quoted_commas_iso_dates_spelled_periods_and_dollar_signs():
    lines = parse_invoice_register("NBS", INV_VARIANTS)
    assert [(l.invoice_date, l.customer, l.service_period, l.type, l.amount) for l in lines] == [
        (date(2026, 10, 31), "Halcyon, LLC", "2026-10", "CONTRACT", Decimal("72400")),
        (date(2026, 10, 5), "Meridian", "2026-10", "COVERAGE", Decimal("461.78"))]
    assert sum(l.amount for l in lines) == register_total(INV_VARIANTS)


AR_DAY_FIRST = """ENTITY|CUST_NO|CUST_NAME|DOC_TYPE|DOC_NO|APPLY_TO|DOC_DATE|DUE_DATE|AMOUNT
NBS|C-1|M|INV|I-1||31/10/26|30/11/26|100.00
NBS|C-1|M|INV|I-2||05/10/26|04/11/26|100.00
"""


def test_a_day_first_ar_report_is_read_day_first():
    assert [(d.doc_date, d.due_date) for d in parse_ar_open(AR_DAY_FIRST)] == [
        (date(2026, 10, 31), date(2026, 11, 30)), (date(2026, 10, 5), date(2026, 11, 4))]


def test_an_unreadable_date_in_a_finance_report_is_reported_not_a_crash():
    issues = []
    docs = parse_ar_open(AR.replace("30-SEP-26", "sometime in Sept"), issues)
    assert [d.doc_no for d in docs] == ["PMT-624621", "CM-NBS-40817"] and "NBS-39784" in issues[0]
    issues = []
    lines = parse_invoice_register("NBS", INV.replace("10/05/26", "5th Oct"), issues)
    assert [l.invoice for l in lines] == ["NBS-40311", "CM-NBS-40817"] and "NBS-40314" in issues[0]


def test_a_day_first_gl_and_an_unreadable_gl_date_neither_swap_nor_crash():
    day_first_gl = GL.replace("10/04/26", "04/10/26").replace("11/01/26", "13/10/26")
    assert [l.week_ending for l in parse_gl_labor("NBS", day_first_gl).lines] == [date(2026, 10, 4), date(2026, 10, 13)]
    bad = parse_gl_labor("NBS", GL.replace("11/01/26", "99/99/26"))
    assert len(bad.lines) == 1 and any("5200" in u for u in bad.unparsed)
