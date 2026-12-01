"""Time-clock attendance: which punches belong to a shift, and punches nobody was rostered for."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

SHIFT_TIMES = {"DAY": (time(7, 0), time(15, 0)), "NIGHT": (time(16, 0), time(0, 0))}
DISPATCH_SHIFT = {"D": "DAY", "N": "NIGHT"}  # dispatch writes D/N; everything else uses DAY/NIGHT


def localize_punches(punches, buildings) -> None:
    """Punches exported with a UTC offset are read on the wall clock of the building they were made at
    (its dispatch time zone). Punches exported as local time are already on that clock."""
    zone_by_site = {s: getattr(b, "timezone", None) or "America/New_York" for b in buildings.values() for s in b.ta_sites}
    for p in punches:
        zone = zone_by_site.get(p.site_text)
        if p.aware is not None and zone:
            p.at = p.aware.astimezone(ZoneInfo(zone)).replace(tzinfo=None)


def shift_window(d: date, shift: str) -> tuple[datetime, datetime]:
    start_t, end_t = SHIFT_TIMES[shift]
    return (datetime.combine(d, start_t),
            datetime.combine(d + timedelta(days=1 if shift == "NIGHT" else 0), end_t))


def on_site(punches: list, ta_sites: set[str], d: date, shift: str):
    """First clock-in around the shift and the last clock-out after it, at one building's clocks.
    An OUT before the first IN is the end of the employee's own earlier shift."""
    start, end = shift_window(d, shift)
    window = [p for p in punches if start - timedelta(hours=3) <= p.at <= end + timedelta(hours=4)
              and p.site_text in ta_sites]
    ins = sorted((p for p in window if p.kind == "IN"), key=lambda p: p.at)
    outs = sorted((p for p in window if p.kind == "OUT" and (not ins or p.at > ins[0].at)), key=lambda p: p.at)
    return (ins[0] if ins else None), (outs[-1] if outs else None)


def shift_of(at: datetime) -> tuple[date, str]:
    """The shift a clock-in starts. Night shifts belong to the date they start (KPI definitions)."""
    if at.time() < time(4, 0):
        return at.date() - timedelta(days=1), "NIGHT"
    if at.time() < time(13, 0):
        return at.date(), "DAY"
    return at.date(), "NIGHT"


def unrostered_punches(punches, badges, buildings, coverage, period) -> list[tuple]:
    """Clock-ins by someone who was neither scheduled at that building and shift nor covering a posting there.
    Returns (employee, building, date, shift, punch, kind, reason); kind is not_employed or unscheduled."""
    site_building = {s: b.name for b in buildings.values() for s in b.ta_sites}
    covering = {(c.covering.id, c.building, c.date, DISPATCH_SHIFT[c.shift])
                for c in coverage if c.filled and c.covering}
    seen, out = set(), []
    for p in sorted(punches, key=lambda p: p.at):
        e = badges.get(p.badge)
        b = site_building.get(p.site_text)
        if p.kind != "IN" or e is None or b is None:
            continue
        d, shift = shift_of(p.at)
        if not (period[0] <= d <= period[1]) or (e.id, d, shift) in seen:
            continue
        seen.add((e.id, d, shift))
        if not e.employed_on(d):
            out.append((e, b, d, shift, p, "not_employed",
                        f"{e.id} {e.name} punched in at {b} ({p.ref}) but is not employed on {d}"))
        elif (e.id, b, d, shift) in covering:
            continue
        elif not (e.is_permanent and e.home_building(d) == b and e.hr.shift == shift and d.weekday() < 5):
            out.append((e, b, d, shift, p, "unscheduled",
                        f"{e.id} {e.name} punched in at {b} ({p.ref}) on {d} {shift.lower()} "
                        "without being scheduled or covering"))
    return out
