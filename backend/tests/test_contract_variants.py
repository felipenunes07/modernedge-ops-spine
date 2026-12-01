"""Contract documents worded differently: the parser where it can, the model where it cannot, never silence."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.contracts import BuildingTerms, parse_agreement, parse_amendment
from app.exceptions import ExceptionLog
from app.extraction import AgreementBuilding, AgreementExtraction, AmendmentChange, AmendmentExtraction

HEAD = 'MASTER SERVICES AGREEMENT by and between Acme Realty ("Client") and Northgate LLC ("Contractor"). '


class Reader:
    def __init__(self, agreement=None, amendment=None):
        self._agreement, self._amendment = agreement, amendment
        self.calls = []

    def agreement(self, path, text):
        self.calls.append("agreement")
        return self._agreement

    def amendment(self, path, text):
        self.calls.append("amendment")
        return self._amendment


def test_an_unreadable_schedule_b_is_read_by_the_model_and_reported():
    text = HEAD + "SCHEDULE B Building Posts Pricing Coverage labor Acme Tower has three day and seven night posts, priced at " \
                  "our cost plus twelve per cent, coverage billable. EXHIBIT C names of personnel shall not be included."
    reader = Reader(agreement=AgreementExtraction(buildings=[AgreementBuilding(
        name="Acme Tower", day_posts=3, night_posts=7, fixed_monthly_fee=None, markup_percent=12, coverage_billable=True)]))
    log = ExceptionLog()
    terms = parse_agreement(Path("x.pdf"), text, log, reader)
    assert [(t.name, t.day_posts, t.night_posts, t.markup, t.backup_template) for t in terms] == [
        ("Acme Tower", 3, 7, Decimal("0.12"), "B")]
    assert any("read by the model" in r.issue for r in log.rows)


def test_a_model_read_billable_schedule_with_unknown_exhibit_flags_the_missing_note():
    text = (HEAD + "SCHEDULE B Coverage labor Acme Tower has three day and seven night posts "
            "billed at cost plus twelve percent. EXHIBIT C See the missing rider.")
    reader = Reader(agreement=AgreementExtraction(buildings=[AgreementBuilding(
        name="Acme Tower", day_posts=3, night_posts=7, fixed_monthly_fee=None, markup_percent=12,
        coverage_billable=True)]))
    log = ExceptionLog()
    term, = parse_agreement(Path("x.pdf"), text, log, reader)
    assert term.coverage_billable and term.backup_template is None
    assert any(r.record_ref == "Acme Tower" and "Exhibit C" in r.issue
               and "no backup notes" in r.action_taken for r in log.rows)


def corlett():
    return [BuildingTerms("Corlett Building", "Corlett", "N", 3, 7, "COST_PLUS", None, Decimal("0.12"), True, "B", "MSA.pdf")]


def test_an_amendment_clause_only_the_model_reads_is_applied_by_date():
    t = corlett()
    reader = Reader(amendment=AmendmentExtraction(changes=[AmendmentChange(
        building="Corlett Building", field="MARKUP_PERCENT", old_value="12", new_value="14%",
        effective_date="October 16th, 2026", clause="the mark-up is increased from 12% to 14%")]))
    parse_amendment(Path("a.pdf"), "AMENDMENT NO. 3 Effective October 16, 2026, the mark-up for Corlett Building is "
                                   "increased from 12% to 14%.", t, ExceptionLog(), reader)
    assert (t[0].markup_on(date(2026, 10, 15)), t[0].markup_on(date(2026, 10, 16))) == (Decimal("0.12"), Decimal("0.14"))


def test_a_model_post_reading_that_disagrees_with_the_parser_is_reported():
    t = corlett()
    reader = Reader(amendment=AmendmentExtraction(changes=[AmendmentChange(
        building="Corlett Building", field="NIGHT_POSTS", old_value="7", new_value="9",
        effective_date="2026-09-01", clause="x")]))
    log = ExceptionLog()
    parse_amendment(Path("a.pdf"), "AMENDMENT NO. 2 Effective September 1, 2026, the number of night posts at Corlett "
                                   "Building stated in Schedule B is increased from 7 to 8.", t, log, reader)
    assert t[0].posts_on(date(2026, 10, 31)) == (3, 8)
    assert any("model reads post changes the parser did not" in r.issue for r in log.rows)


def test_amendments_apply_in_effective_date_order_whatever_the_file_names(tmp_path, monkeypatch):
    import app.contracts as C
    texts = {
        "MSA.pdf": HEAD + "SCHEDULE B Coverage labor Corlett Building 3 7 Cost plus 12% on Contractor's labor cost "
                          "(base wages plus burden) Billable at cost plus the same markup, subject to Exhibit C. "
                          "Posts are staffed. EXHIBIT C Client does not require, and Contractor shall not include, the names of Contractor personnel.",
        "A_later.pdf": "AMENDMENT NO. 3 Effective October 1, 2026, the number of night posts at Corlett Building stated in "
                       "Schedule B is increased from 8 to 9.",
        "B_earlier.pdf": "FIRST AMENDMENT Effective September 1, 2026, the number of night posts at Corlett Building stated "
                         "in Schedule B is increased from 7 to 8.",
        "Wage.pdf": "APPENDIX A: WAGE SCHEDULE Classification Effective 01/01/2026 Cleaner $24.10 Floater RATE CARD "
                    "Classification Hourly rate, 2026 Cleaner $21.00 LABOR BURDEN 32% for bargaining unit employees and "
                    "18% for non-union and temporary employees.",
    }
    for n in texts:
        (tmp_path / n).write_bytes(b"")
    monkeypatch.setattr(C, "pdf_text", lambda p: texts[p.name])
    log = ExceptionLog()
    terms, wages = C.load_contracts(tmp_path, date(2028, 10, 31), log)
    assert terms[0].posts_on(date(2026, 10, 31)) == (3, 9)
    assert not [r for r in log.rows if "agreement has" in r.issue]
    assert any("no column for 2028" in r.issue for r in log.rows)  # 16: a year past the last column is reported
    assert wages.base_rate("Cleaner", True, "PERMANENT") == Decimal("24.10")


@pytest.mark.parametrize("value, expected", [("2026-10", "2026-10"), ("Oct 2026", "2026-10"), ("10/2026", "2026-10"),
                                             ("October 2026", "2026-10"), ("202610", "2026-10")])
def test_the_period_setting_accepts_common_spellings(value, expected):
    from app.config import Settings
    assert Settings(period=value).period == expected


def test_the_period_falls_back_to_the_call_log_and_breaks_ties_by_the_later_month():
    from datetime import datetime

    from app.pipeline import derive_period
    p = lambda d: SimpleNamespace(at=d)
    assert derive_period([p(datetime(2026, 9, 30)), p(datetime(2026, 10, 1))], []) == "2026-10"
    assert derive_period([], [SimpleNamespace(logged_at=datetime(2026, 10, 2))]) == "2026-10"
    with pytest.raises(RuntimeError, match="PERIOD"):
        derive_period([], [])


@pytest.mark.parametrize("tail", [" through October 15, 2026.", " until October 15, 2026.",
                                  " for the period ending October 15, 2026.", " on a temporary basis."])
def test_a_temporary_post_change_is_flagged_not_applied_silently_as_permanent(tail):
    t = corlett()
    log = ExceptionLog()
    parse_amendment(Path("a.pdf"), "AMENDMENT NO. 3 Effective October 1, 2026, the number of night posts at Corlett "
                                   "Building stated in Schedule B is increased from 7 to 9" + tail, t, log, None)
    assert any("temporary" in r.issue.lower() for r in log.rows), [r.issue for r in log.rows]


def test_a_permanent_post_change_raises_no_temporary_flag():
    t = corlett()
    log = ExceptionLog()
    parse_amendment(Path("a.pdf"), "AMENDMENT NO. 3 Effective October 1, 2026, the number of night posts at Corlett "
                                   "Building stated in Schedule B is increased from 7 to 9.", t, log, None)
    assert t[0].posts_on(date(2026, 10, 2)) == (3, 9)
    assert not any("temporary" in r.issue.lower() for r in log.rows)


def _markup_amendment(new_value):
    t = corlett()
    log = ExceptionLog()
    reader = Reader(amendment=AmendmentExtraction(changes=[AmendmentChange(
        building="Corlett Building", field="MARKUP_PERCENT", old_value="12", new_value=new_value,
        effective_date="2026-10-16", clause="the mark-up is changed")]))
    parse_amendment(Path("a.pdf"), "AMENDMENT NO. 3 Effective October 16, 2026, the mark-up for Corlett Building "
                                   "is changed.", t, log, reader)
    return t[0].markup_on(date(2026, 10, 20)), [r.issue for r in log.rows]


@pytest.mark.parametrize("value, expected", [("14", Decimal("0.14")), ("14%", Decimal("0.14")),
                                             ("14.5%.", Decimal("0.145")), ("0.14", Decimal("0.14"))])
def test_a_markup_the_model_writes_several_ways_is_read_as_one_rate(value, expected):
    assert _markup_amendment(value)[0] == expected


@pytest.mark.parametrize("value", ["12% to 14%", "fourteen percent", "", "140"])
def test_a_markup_that_is_not_one_plain_rate_is_reported_not_applied(value):
    markup, issues = _markup_amendment(value)
    assert markup == Decimal("0.12") and any("not applied automatically" in i for i in issues)


def test_amendments_written_with_a_lowercase_effective_clause_are_ordered_by_their_date():
    from app.contracts import amendment_order
    assert amendment_order("This amendment is effective as of September 1, 2026.") == date(2026, 9, 1)
    assert amendment_order("EFFECTIVE OCTOBER 5, 2026 the posts change") == date(2026, 10, 5)


@pytest.mark.parametrize("period", ["2026-13", "13/2026", "garbage"])
def test_a_bad_period_says_what_is_expected(period):
    from app.config import Settings
    with pytest.raises(ValueError, match="PERIOD must be"):
        Settings(period=period)


def test_a_lowercase_effective_as_of_post_change_is_read_by_the_parser():
    t = corlett()
    log = ExceptionLog()
    parse_amendment(Path("a.pdf"), "AMENDMENT NO. 2 This amendment is effective as of September 1, 2026, the number of "
                                   "night posts at Corlett Building stated in Schedule B is increased from 7 to 8.",
                    t, log, None)
    assert t[0].posts_on(date(2026, 9, 2)) == (3, 8) and log.rows == []
