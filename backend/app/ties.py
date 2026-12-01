"""Tie-outs: does labor agree with finance, and do the building figures add back to the source totals?"""

from dataclasses import dataclass
from decimal import Decimal

from .coverage import cents
from .kpis import weekdays

TOLERANCE = Decimal("0.05")  # 5 % for estimates; exact ties must be 0.00


@dataclass
class Tie:
    check: str
    scope: str
    left_label: str
    left: Decimal
    right_label: str
    right: Decimal
    exact: bool

    @property
    def diff(self) -> Decimal:
        return self.left - self.right

    @property
    def ok(self) -> bool:
        if self.exact:
            return self.diff == 0
        return self.right != 0 and abs(self.diff / self.right) <= TOLERANCE

    def row(self) -> dict:
        return {"check": self.check, "scope": self.scope, "left_label": self.left_label, "left": f"{cents(self.left):.2f}",
                "right_label": self.right_label, "right": f"{cents(self.right):.2f}", "diff": f"{cents(self.diff):.2f}",
                "exact": self.exact, "ok": self.ok}


def tie_outs(r) -> list[Tie]:
    s = r.settings
    ties: list[Tie] = []
    period_lines = [l for l in r.invoice_lines if l.service_period == s.period]
    ties.append(Tie("revenue", "all buildings", "sum of building revenue", sum(k.revenue for k in r.kpis.values()),
                    f"invoice lines with service period {s.period}", sum(l.amount for l in period_lines), True))
    ties.append(Tie("labor cost", "all buildings", "sum of building labor cost",
                    sum(k.labor_cost for k in r.kpis.values()), "GL labor, both entities",
                    sum(g.amount for g in r.gl_lines), True))

    # labor vs workforce: straight-time GL wages against what the roster and wage schedule predict
    for b in r.buildings.values():
        dept = b.department
        if not dept:
            continue
        gl_wages = sum(g.amount for g in r.gl_lines if g.dept == dept and g.account in ("5100", "5120"))
        expected = Decimal(0)
        for e in r.employees.values():
            if not e.is_permanent:
                continue
            for d in weekdays(s.period_start, s.period_end):
                if e.employed_on(d) and e.home_building(d) == b.name:
                    expected += 8 * r.wages.base_rate(e.hr.job_class, e.hr.union_member, e.hr.employment_type)
        ties.append(Tie("labor vs workforce", b.name, "GL straight time + paid leave", gl_wages,
                        "scheduled shifts x 8 h x 2026 rate", expected, False))
    return ties

