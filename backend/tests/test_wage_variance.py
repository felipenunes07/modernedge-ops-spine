from app.wage_variance import explain_wage_checks


def check(scope, diff, ok=False):
    return {"check": "labor vs workforce", "scope": scope, "diff": diff, "ok": ok, "exact": False,
            "refs": [{"source": "employee", "ref": "E1"}, {"source": "gl_line", "ref": scope + "/wages"}]}


def transfer():
    return {"origin": "Old Site", "destination": "New Site", "employee_id": "E1",
            "form_ref": "move.pdf", "effective": "2032-03-15"}


def test_opposing_wage_gaps_link_applied_transfer_and_both_ledgers():
    old, new = check("Old Site", "500"), check("New Site", "-125", ok=True)
    def query(sql, params):
        assert params == ["2032-03"]
        return [transfer()]
    explain_wage_checks([old, new], "2032-03", query)
    for tie in (old, new):
        evidence = tie["wage_variance"]
        assert "Mar 15, 2032" in evidence["summary"] and "may" in evidence["summary"]
        item, = evidence["transfers"]
        assert item["origin_difference"] == "500" and item["destination_difference"] == "-125"
        assert {ref["ref"] for ref in item["refs"]} == {"move.pdf", "E1"}
        assert {ref["ref"] for ref in evidence["ledger_refs"]} == {"Old Site/wages", "New Site/wages"}


def test_hypothesis_requires_opposing_directions_and_records_in_both_estimates():
    old = check("Old Site", "500")
    for other in (check("New Site", "125"), check("Unknown", "-125"),
                  {**check("New Site", "-125"), "refs": [{"source": "gl_line", "ref": "only"}]}):
        explain_wage_checks([old, other], "2032-03", lambda *_: [transfer()])
        assert "wage_variance" not in old and "wage_variance" not in other
    explain_wage_checks([old, check("New Site", "-125")], "2032-03", lambda *_: [])
    assert "wage_variance" not in old


def test_no_transfer_lookup_when_wage_checks_pass():
    ties = [check("Old Site", "20", ok=True), {**check("total", "5"), "exact": True}]
    def unexpected_query(*_args):
        raise AssertionError("unnecessary lookup")
    explain_wage_checks(ties, "2032-03", unexpected_query)
    assert all("wage_variance" not in tie for tie in ties)
