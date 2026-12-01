"""CBA Article 14 and the employer's payroll coding guide, as deterministic code.

Order per the coding guide: eligibility (14.10, probation in 14.3), then notice (14.9),
then remaining balance. Absences are applied in date order so that balances used
earlier in the month reduce what is available later.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

AbsenceKind = Literal["SICK", "CLINIC", "BEREAVEMENT", "JURY", "FAMILY_EMERGENCY", "PERSONAL"]

NOTICE_REQUIRED = timedelta(hours=4)
PROBATION_DAYS = 90
BEREAVEMENT_MAX_DAYS = 3


@dataclass(frozen=True)
class Entitlement:
    union_member: bool
    employment_type: str  # PERMANENT, FLOATER, TEMP
    hire_date: date
    sick_days_remaining: int | None
    clinic_day_used: bool | None
    bereavement_days_used: int = 0

    @property
    def bargaining_unit(self) -> bool:
        return self.union_member and self.employment_type != "TEMP"


@dataclass(frozen=True)
class AbsenceRequest:
    ref: str
    kind: AbsenceKind
    date: date
    received_at: datetime  # when the call-out reached the employer (naive local time)
    shift_start: datetime  # naive local time
    zone: str = "America/New_York"  # the building's clock, for the hours between the two


@dataclass(frozen=True)
class CodedAbsence:
    ref: str
    date: date
    code: str | None
    rule: str
    review_reason: str | None = None


def elapsed(earlier: datetime, later: datetime, zone: str = "America/New_York") -> timedelta:
    """Real time between two wall-clock readings, so a clock change overnight adds or removes its hour."""
    z = ZoneInfo(zone)
    return later.replace(tzinfo=z).astimezone(timezone.utc) - earlier.replace(tzinfo=z).astimezone(timezone.utc)


def has_notice(r: AbsenceRequest) -> bool:
    return elapsed(r.received_at, r.shift_start, r.zone) >= NOTICE_REQUIRED


def past_probation(e: Entitlement, on: date) -> bool:
    return (on - e.hire_date).days >= PROBATION_DAYS


def code_absences(e: Entitlement, requests: list[AbsenceRequest]) -> list[CodedAbsence]:
    """Code every absence of one employee. Returns results in date order."""
    sick_left = e.sick_days_remaining
    clinic_used = e.clinic_day_used
    bereavement_used = e.bereavement_days_used
    out: list[CodedAbsence] = []

    for r in sorted(requests, key=lambda r: (r.date, r.received_at)):
        late = not has_notice(r)
        if r.kind == "SICK":
            if not e.bargaining_unit:
                c = CodedAbsence(r.ref, r.date, "SKU", "14.10: not in bargaining unit")
            elif not past_probation(e, r.date):
                c = CodedAbsence(r.ref, r.date, "SKU", "14.3: under 90 days of employment")
            elif late:
                c = CodedAbsence(r.ref, r.date, "LTN", "14.9: less than 4 hours notice")
            elif sick_left is None:
                c = CodedAbsence(r.ref, r.date, None, "14.3: sick balance unknown",
                                 "paid sick leave requires a documented remaining balance")
            elif sick_left > 0:
                sick_left -= 1
                c = CodedAbsence(r.ref, r.date, "SKP", f"14.3: paid sick, {sick_left} left after")
            else:
                c = CodedAbsence(r.ref, r.date, "SKU", "14.3: no sick days left")
        elif r.kind == "CLINIC":
            if not e.bargaining_unit:
                c = CodedAbsence(r.ref, r.date, "PER", "14.10: clinic day not available, coded personal")
            elif late:
                c = CodedAbsence(r.ref, r.date, "LTN", "14.9: less than 4 hours notice")
            elif clinic_used is None:
                c = CodedAbsence(r.ref, r.date, None, "14.4: clinic balance unknown",
                                 "paid clinic leave requires a documented annual clinic balance")
            elif clinic_used:
                c = CodedAbsence(r.ref, r.date, "PER", "14.4: annual clinic day already used, coded personal")
            else:
                clinic_used = True
                c = CodedAbsence(r.ref, r.date, "CLN", "14.4: annual clinic day")
        elif r.kind == "BEREAVEMENT":
            if bereavement_used >= BEREAVEMENT_MAX_DAYS:
                c = CodedAbsence(
                    r.ref, r.date, None, "14.5: cap reached",
                    review_reason="bereavement beyond three paid days: code needs a human decision",
                )
            elif late:  # unpaid, so it does not use one of the three paid days
                c = CodedAbsence(r.ref, r.date, "LTN", "14.9: less than 4 hours notice")
            else:
                bereavement_used += 1
                c = CodedAbsence(r.ref, r.date, "BRV", "14.5: bereavement")
        elif r.kind == "JURY":
            c = CodedAbsence(r.ref, r.date, "JRY", "14.6: jury duty, no notice requirement; paid on presentation of the summons")
        elif r.kind == "FAMILY_EMERGENCY":
            c = CodedAbsence(r.ref, r.date, "FEM", "14.7: family emergency, unpaid")
        elif r.kind == "PERSONAL":
            c = CodedAbsence(r.ref, r.date, "PER", "14.8: personal day, unpaid")
        else:  # pragma: no cover - guarded by the type
            raise ValueError(f"unknown absence kind {r.kind}")
        out.append(c)
    return out


def with_ref(c: CodedAbsence, ref: str) -> CodedAbsence:
    return replace(c, ref=ref)


def review_balance_problem(query, absence, code: str) -> str | None:
    """Check the published HR balance and outstanding commitments under the review lock."""
    if code not in {"SKP", "CLN"}:
        return None
    rows = query("""
        SELECT s.data AS roster, (SELECT count(DISTINCT date) FROM absence
          WHERE employee_id=%s AND id<>%s AND decision='written' AND code=%s
            AND coalesce(final_status,'') NOT IN ('REJECTED','VOIDED')) AS committed
        FROM source_record s WHERE s.source='employee' AND s.ref=%s
    """, [absence["employee_id"], absence["id"], code, absence["employee_id"]])
    roster = rows[0]["roster"] if rows else {}
    committed = rows[0]["committed"] if rows else 0
    if code == "CLN":
        if type(roster.get("clinic_day_used")) is not bool:
            return "The annual clinic balance is unknown. Verify the HR balance before approving paid clinic leave."
        if roster["clinic_day_used"] or committed:
            return "The annual clinic day is already used or committed to another absence."
    else:
        days = roster.get("sick_days_remaining")
        if type(days) is not int or days < 0:
            return "The sick balance is unknown. Verify the HR balance before approving paid sick leave."
        if committed >= days:
            return "No paid sick days remain after other written absences."
    return None
