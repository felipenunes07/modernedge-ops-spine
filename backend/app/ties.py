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
    refs: list | None = None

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
                "exact": self.exact, "ok": self.ok, "refs": self.refs or []}


def tie_outs(r) -> list[Tie]:
    s = r.settings
    ties: list[Tie] = []
    period_lines = [l for l in r.invoice_lines if l.service_period == s.period]
    ties.append(Tie("revenue", "all buildings", "sum of building revenue", sum((k.revenue for k in r.kpis.values()), Decimal(0)),
                    f"invoice lines with service period {s.period}", sum((l.amount for l in period_lines), Decimal(0)), True,
                    [{"source": "invoice_line", "ref": l.ref} for l in period_lines]))
    ties.append(Tie("labor cost", "all buildings", "sum of building labor cost",
                    sum((k.labor_cost for k in r.kpis.values()), Decimal(0)), "GL labor, both entities",
                    sum((g.amount for g in r.gl_lines), Decimal(0)), True,
                    [{"source": "gl_line", "ref": g.ref} for g in r.gl_lines]))

    # labor vs workforce: straight-time GL wages against what the roster and wage schedule predict
    for b in r.buildings.values():
        dept = b.department
        if not dept or r.departments[dept].building is None:
            continue
        lines = [g for g in r.gl_lines if g.dept == dept and g.account in ("5100", "5120")]
        expected = Decimal(0)
        staff = []
        for e in r.employees.values():
            if not e.is_permanent:
                continue
            for d in weekdays(s.period_start, s.period_end):
                if e.employed_on(d) and e.home_building(d) == b.name:
                    expected += 8 * (r.wages.base_rate(e.hr.job_class, e.hr.union_member, e.hr.employment_type, d) or 0)
                    if e.id not in staff:
                        staff.append(e.id)
        ties.append(Tie("labor vs workforce", b.name, "GL straight time + paid leave", sum((g.amount for g in lines), Decimal(0)),
                        f"scheduled shifts x 8 h x {s.period_end.year} rate", expected, False,
                        [{"source": "gl_line", "ref": g.ref} for g in lines]
                        + [{"source": "employee", "ref": i} for i in staff]))
    return ties

