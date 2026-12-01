from datetime import date
from decimal import Decimal

from app.coverage import billable_amount, stored_calculation


def test_evidence_prices_the_shift_using_the_service_date():
    terms = {"source": "base.pdf", "coverage_billable": True, "markup": "0.10",
             "markup_changes": [["2026-10-15", "0.25", "amendment.pdf"]]}
    row = {"date": date(2026, 10, 14), "base_rate": 31.5, "fill_type": "OT", "burden": 0.32}
    for day, rate, document in [(14, "0.10", "base.pdf"), (15, "0.25", "amendment.pdf")]:
        result = stored_calculation({**row, "date": date(2026, 10, day)}, terms)
        assert result["document"] == document
        assert result["markup"] == rate
        assert Decimal(result["computed"]) == billable_amount(Decimal("31.5"), True, Decimal("0.32"), Decimal(rate))


def test_evidence_preserves_real_zeros_and_missing_inputs():
    terms = {"source": "base.pdf", "coverage_billable": True, "markup": "0"}
    row = {"date": date(2026, 10, 1), "base_rate": 0, "fill_type": "STANDARD", "burden": 0}
    assert stored_calculation(row, terms)["computed"] == "0.00"
    for field in ["base_rate", "burden", "fill_type", "date"]:
        assert stored_calculation({**row, field: None}, {**terms, "markup_changes": [["2026-10-02", "0.12", "amend.pdf"]]})["computed"] is None
    for invalid in [None, {}, {**terms, "markup": None}, {**terms, "coverage_billable": False},
                    {**terms, "markup_changes": [["malformed date", "0.12", "amend.pdf"]]}]:
        assert stored_calculation(row, invalid)["computed"] is None
