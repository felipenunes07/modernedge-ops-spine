"""Call-out messages -> structured absence events -> payroll decisions.

The LLM reads each message (extraction.py). Everything after that is deterministic: which day the
message means, who the worker is, how much notice they gave, and the payroll code.
"""

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .absence_rules import AbsenceRequest, CodedAbsence, Entitlement, NOTICE_REQUIRED, code_absences
from .exceptions import ExceptionLog
from .extraction import CalloutExtraction, DayReference
from .names import match_building, name_score
from .resolve import Building, Employee

SHIFT_START = {"DAY": time(7, 0), "NIGHT": time(16, 0)}
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
KIND_MAP = {"SICK": "SICK", "CLINIC": "CLINIC", "BEREAVEMENT": "BEREAVEMENT", "JURY": "JURY",
            "FAMILY_EMERGENCY": "FAMILY_EMERGENCY", "PERSONAL": "PERSONAL"}


def message_digest(text: str | None) -> str:
    """Fingerprint of a message's words: binds a review decision to the message the reviewer read."""
    return hashlib.sha256((text or "").strip().encode()).hexdigest()[:16]


@dataclass
class Message:
    """One call-out message from either channel, before interpretation."""
    source: str  # reception_log | area_manager_chat
    ref: str  # log row number or chat timestamp
    channel: str  # Phone, Voicemail, Chat
    posted_at: datetime  # when the message was logged / posted
    received_at: datetime | None  # best evidence of when the employer received it
    received_basis: str
    caller: str
    text: str


@dataclass
class AbsenceEvent:
    message: Message
    extraction: CalloutExtraction | None
    employee: Employee | None
    date: date | None
    shift: str | None
    kind: str | None
    received_at: datetime | None
    confidence: float
    notes: list[str] = field(default_factory=list)
    hold_reasons: list[str] = field(default_factory=list)
    duplicates: list[Message] = field(default_factory=list)
    alternate_received_at: datetime | None = None  # second reading of notice time, when unverifiable
    corroborating_posting: str | None = None
    coded: CodedAbsence | None = None
    rejected: bool = False  # a reviewer said this is not an absence to record
    notice_scenarios: dict | None = None
    review_approved: bool = False

    @property
    def held(self) -> bool:
        return bool(self.hold_reasons)

    @property
    def building(self) -> str | None:
        return self.employee.home_building(self.date) if self.employee and self.date else None


def resolve_day(r: DayReference, base: date) -> date | None:
    if r.kind == "TODAY":
        return base
    if r.kind == "TOMORROW":
        return base + timedelta(days=1)
    if r.kind == "YESTERDAY":
        return base - timedelta(days=1)
    if r.kind == "WEEKDAY" and r.weekday:  # the coming one; the same weekday is today (checked against dispatch)
        return base + timedelta(days=(WEEKDAYS.index(r.weekday) - base.weekday()) % 7)
    if r.kind == "PAST_WEEKDAY" and r.weekday:  # "I missed Monday"
        return base - timedelta(days=(base.weekday() - WEEKDAYS.index(r.weekday)) % 7 or 7)
    if r.kind == "DATE" and r.date:
        try:
            return date.fromisoformat(r.date)
        except ValueError:
            return None
    return None


def resolve_days(refs: list[DayReference], base: date) -> list[date]:
    return sorted({d for r in refs if (d := resolve_day(r, base))})


def after_midnight_reading(refs: list[DayReference], base: date) -> list[date]:
    """A message left between midnight and 5 a.m. saying 'tomorrow' often means the coming night,
    because to the caller it is still the previous evening."""
    return sorted({d for r in refs if (d := resolve_day(r, base - timedelta(days=1) if r.kind == "TOMORROW" else base))})


RECEPTION_CLOSE = time(17, 30)  # data guide: live calls 8:30 a.m. to 5:30 p.m. on weekdays, voicemail otherwise


def earliest_voicemail_time(logged_at: datetime) -> datetime:
    """The last time reception closed before this voicemail was transcribed."""
    d = logged_at.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return datetime.combine(d, RECEPTION_CLOSE)


def stated_time(base: datetime, hhmm: str | None, day: date | None = None) -> datetime | None:
    if not hhmm:
        return None
    try:
        h, m = map(int, hhmm.split(":")[:2])
        t = datetime.combine(day or base.date(), time(h, m))
    except ValueError:
        return None
    return t if t <= base else None


class PostingIndex:
    """Dispatch call-out postings by (employee, date): independent evidence of who was out when."""

    def __init__(self, postings: list[dict], site_building: dict[str, str], emps: dict[str, Employee],
                 workers: dict[str, Employee] | None = None):
        self.by_key: dict[tuple[str, date], list[dict]] = defaultdict(list)
        self.assigned: dict[tuple[str, date], list[dict]] = defaultdict(list)
        from .coverage import final_assignment
        for p in postings:
            worker, _ = final_assignment(p.get("events", []))
            e = (workers or {}).get(worker) if worker else None
            if e is not None:
                self.assigned[(e.id, date.fromisoformat(p["shift_date"]))].append(p)
        for p in postings:
            if p.get("reason") != "CALLOUT" or p.get("status") == "CANCELLED":
                continue
            d = date.fromisoformat(p["shift_date"])
            b = site_building.get(p["site_id"])
            for e in emps.values():
                if name_score(p.get("absent_employee_text") or "", e.hr.first_name, e.hr.last_name) >= 0.85 \
                        and (b is None or e.home_building(d) == b):
                    self.by_key[(e.id, d)].append(p)

    def assignment(self, emp: Employee, d: date) -> dict | None:
        hits = self.assigned.get((emp.id, d))
        return hits[0] if hits else None

    def find(self, emp: Employee, d: date) -> dict | None:
        hits = self.by_key.get((emp.id, d))
        return hits[0] if hits else None


def build_messages(log_rows, chat) -> list[Message]:
    out = []
    for r in log_rows:
        if r.channel.lower().startswith("voice"):
            if r.vm_received and r.vm_received > r.logged_at:
                received, basis = r.logged_at, (f"log time (voicemail stamp {r.vm_received:%m/%d %H:%M} is after "
                                                "it was transcribed)")
            elif r.vm_received:
                received, basis = r.vm_received, "voicemail timestamp"
            else:
                received, basis = r.logged_at, "log time (voicemail has no timestamp)"
        else:
            received, basis = r.logged_at, "call logged"
        out.append(Message("reception_log", r.ref, r.channel, r.logged_at, received, basis, r.caller, r.message))
    for m in chat:
        out.append(Message("area_manager_chat", m.ref, "Chat", m.at, m.at, "chat message time", m.author, m.text))
    return out


def interpret(msg: Message, x: CalloutExtraction, emps: dict[str, Employee], buildings: dict[str, Building],
              postings: PostingIndex, threshold: float) -> AbsenceEvent | None:
    """Turn one extracted message into an event (None when it is not an absence report)."""
    if not x.is_absence_report:
        return None
    ev = AbsenceEvent(msg, x, None, None, x.shift, KIND_MAP.get(x.absence_type or ""), msg.received_at,
                      x.confidence)

    # when the employer received it: a time stated in the message (manager relaying a text) wins,
    # except for voicemails without a phone-system timestamp, where it is only the caller's claim
    # when the employer received it. An area manager is the employer (14.2), so the time the manager
    # says the worker texted them counts. A caller's own claim about the time does not, except as a
    # second reading for a voicemail the phone system did not timestamp.
    contact_day = resolve_day(x.stated_contact_day, msg.posted_at.date()) if x.stated_contact_day else None
    stated = stated_time(msg.posted_at, x.stated_contact_time, contact_day)
    if x.stated_contact_time and stated is None and msg.source == "area_manager_chat":
        ev.hold_reasons.append(f"message states contact at {x.stated_contact_time}, after it was posted: "
                               "the day of contact is unclear")
    if stated and msg.source == "area_manager_chat":
        ev.received_at = stated
        ev.notes.append(f"notice measured from the time the manager says the worker contacted them "
                        f"({stated:%H:%M}); message posted {msg.posted_at:%H:%M}")
    elif msg.channel == "Voicemail" and msg.received_basis.startswith("log time"):
        # it was left some time after reception last closed; the caller's stated time, if any, narrows it
        ev.alternate_received_at = stated or earliest_voicemail_time(msg.posted_at)
        ev.notes.append("voicemail has no phone-system timestamp; notice time cannot be verified")

    # 'today' and 'tomorrow' are the speaker's words: the caller's for a call or voicemail, the manager's in the chat
    base = msg.posted_at if msg.source == "area_manager_chat" else (ev.received_at or msg.posted_at)
    days = resolve_days(x.days, base.date())
    unread = [r for r in x.days if resolve_day(r, base.date()) is None]
    if unread:
        ev.hold_reasons.append("a day in the message could not be read: "
                               + ", ".join(repr(r.words or r.date or r.kind) for r in unread))
    if ev.alternate_received_at and ev.alternate_received_at.date() != base.date():
        other_days = resolve_days(x.days, ev.alternate_received_at.date())
        if other_days != days:
            ev.hold_reasons.append(
                f"untimestamped voicemail: 'today/tomorrow' means {', '.join(map(str, days))} if left this morning, "
                f"{', '.join(map(str, other_days))} if left after reception closed")
    midnight_ambiguous = base.time() < time(5, 0) and any(r.kind == "TOMORROW" for r in x.days)

    # who: name, then building and shift as filters
    # the absent worker is who the message is about. On the reception log the caller is usually the same
    # person and can complete a partial name ("Kevin" called by "Kevin Harris"), but someone calling for
    # another person must never become the absentee.
    name_text = x.absent_worker_name or msg.caller
    scored = []
    for e in emps.values():
        s = name_score(name_text, e.hr.first_name, e.hr.last_name)
        if s >= 0.6:
            scored.append((s, e))
    if msg.source == "reception_log" and x.absent_worker_name and msg.caller:
        by_caller = [(max(s, name_score(msg.caller, e.hr.first_name, e.hr.last_name)), e) for s, e in scored
                     if name_score(msg.caller, e.hr.first_name, e.hr.last_name) >= 0.6]
        if by_caller:
            scored = by_caller
        else:
            ev.notes.append(f"reported by {msg.caller} on behalf of {x.absent_worker_name}")
    candidates_by_name = len(scored)
    stated_b, b_conf = match_building(x.building_text or "", list(buildings)) if x.building_text else (None, 0.0)
    probe_day = days[0] if days else base.date()
    if stated_b:
        in_b = [(s, e) for s, e in scored if e.home_building(probe_day) == stated_b]
        if in_b:
            scored = in_b
        elif scored:
            ev.notes.append(f"stated building {stated_b} is not the home building of any name match")
    if x.shift:
        by_shift = [(s, e) for s, e in scored if e.hr.shift in (x.shift, "FLEX")]
        scored = by_shift or scored
    best = max((s for s, _ in scored), default=0)
    top = [e for s, e in scored if s == best]

    # dispatch postings as a tie-breaker for the date and the person
    if midnight_ambiguous and top:
        lit = days
        alt = after_midnight_reading(x.days, base.date())
        hit_lit = any(postings.find(e, d) for e in top for d in lit)
        hit_alt = any(postings.find(e, d) for e in top for d in alt)
        if hit_alt and not hit_lit:
            days = alt
            ev.notes.append("voicemail left after midnight said 'tomorrow'; dispatch posting shows the shift that night")
        elif not hit_lit:
            ev.hold_reasons.append("voicemail left after midnight says 'tomorrow': date is ambiguous")
    if len(top) > 1:
        posted = [e for e in top if any(postings.find(e, d) for d in days)]
        if len(posted) == 1:
            ev.notes.append(f"name matches {len(top)} employees; dispatch posting identifies {posted[0].id}")
            top = posted
            ev.confidence = min(ev.confidence, 0.85)
        else:
            ev.hold_reasons.append(f"'{name_text}' matches {len(top)} employees: {', '.join(e.id for e in top)}")
    if not top:
        ev.hold_reasons.append(f"'{name_text}' matches no employee")
    elif len(top) == 1:
        ev.employee = top[0]
        name_conf = best
        if best < 0.85:
            # a partial name ("Jelena", "Andre") is enough when nobody else could be meant
            if candidates_by_name == 1:
                name_conf = 0.85
                ev.notes.append(f"'{name_text}' is a partial name, but only one employee carries it")
            elif stated_b and ev.employee.home_building(probe_day) == stated_b:
                name_conf = 0.8
                ev.notes.append(f"'{name_text}' is a partial name; only one at {stated_b}")
        ev.confidence = min(ev.confidence, name_conf)

    if not days:
        ev.hold_reasons.append("message does not say which day")
    ev.date = days[0] if days else None
    ev._extra_days = days[1:]  # handled by expand()

    if ev.kind is None:
        if x.absence_type == "VACATION":
            ev.notes.append("planned vacation, not a call-out")
        else:
            ev.hold_reasons.append(f"absence type '{x.absence_type}' has no payroll rule")
    if ev.employee and ev.date:
        hb = ev.employee.home_building(ev.date)
        if stated_b and hb and stated_b != hb:
            ev.notes.append(f"message says {stated_b}, employee's home building that day is {hb}")
            ev.confidence = min(ev.confidence, 0.75)
        if ev.employee.hr.shift in SHIFT_START:
            if x.shift and x.shift != ev.employee.hr.shift:
                ev.hold_reasons.append(f"message says {x.shift} shift, roster says {ev.employee.hr.shift}: "
                                       "notice depends on which shift was missed")
            ev.shift = ev.employee.hr.shift
        p = postings.find(ev.employee, ev.date)
        if any(r.kind == "WEEKDAY" and r.weekday == WEEKDAYS[base.weekday()] for r in x.days) and not p:
            ev.hold_reasons.append(f"'{WEEKDAYS[base.weekday()].title()}' said on a {WEEKDAYS[base.weekday()].title()}: "
                                   "today or next week, and no dispatch posting says which")
        if not ev.employee.is_permanent and not p and not postings.assignment(ev.employee, ev.date):
            ev.hold_reasons.append(f"{ev.employee.hr.employment_type.lower()} {ev.employee.id} is not assigned to "
                                   f"any dispatch posting on {ev.date}, and has no roster schedule")
        if p:
            ev.corroborating_posting = p["posting_id"]
            ev.shift = ev.shift or {"D": "DAY", "N": "NIGHT"}.get(p.get("shift"))
    if ev.shift is None:
        ev.hold_reasons.append("shift unknown, so notice cannot be measured")
    if not ev.confidence >= threshold:  # NaN compares false both ways
        ev.hold_reasons.append(f"confidence {ev.confidence:.2f} below review threshold {threshold}")
    return ev


def expand(ev: AbsenceEvent) -> list[AbsenceEvent]:
    """One event per missed day ('out tonight and Friday' is two absences)."""
    extra = getattr(ev, "_extra_days", [])
    out = [ev]
    for d in extra:
        clone = AbsenceEvent(ev.message, ev.extraction, ev.employee, d, ev.shift, ev.kind, ev.received_at,
                             ev.confidence, list(ev.notes), list(ev.hold_reasons), [], ev.alternate_received_at)
        out.append(clone)
    return out


def unreported_callouts(coverage, events: list["AbsenceEvent"]) -> list:
    """Dispatch CALLOUT postings for an absence that reached neither the reception log nor the chat.
    Nothing can be written to payroll for them (no reason, no notice time), so a person must follow up."""
    reported = {(ev.employee.id, ev.date) for ev in events if ev.employee and ev.date}
    return [c for c in coverage if c.reason == "CALLOUT" and c.status != "CANCELLED" and c.absent
            and (c.absent.id, c.date) not in reported]


def attach_confirmations(events: list[AbsenceEvent], log: ExceptionLog) -> list[AbsenceEvent]:
    """'Called back to confirm the call-out from earlier' names no day: it belongs to that earlier report."""
    out = []
    for ev in sorted(events, key=lambda e: e.message.posted_at):
        if ev.date is None and ev.employee and ev.extraction and ev.extraction.is_repeat_of_earlier_report:
            prior = [p for p in out if p.employee is ev.employee and p.date
                     and timedelta(0) <= ev.message.posted_at - p.message.posted_at <= timedelta(days=2)]
            if prior:
                keep = prior[-1]
                keep.duplicates.append(ev.message)
                log.add(ev.message.source, ev.message.ref,
                        f"confirmation of the earlier call-out by {ev.employee.id} for {keep.date}",
                        f"merged into {keep.message.source} {keep.message.ref}", 0.9)
                continue
        out.append(ev)
    return out


def dedupe(events: list[AbsenceEvent], log: ExceptionLog) -> list[AbsenceEvent]:
    """Same employee and date reported twice (or through both channels) is one absence.
    The earliest report is kept: notice runs from the first time the employer heard."""
    keyed: dict[tuple, list[AbsenceEvent]] = defaultdict(list)
    loose = []
    for ev in events:
        if ev.employee and ev.date:
            keyed[(ev.employee.id, ev.date)].append(ev)
        else:
            loose.append(ev)
    out = []
    for (_, _), group in keyed.items():
        group.sort(key=lambda e: (e.received_at or e.message.posted_at))
        keep = group[0]
        for dup in group[1:]:
            keep.duplicates.append(dup.message)
            if dup.kind and keep.kind and dup.kind != keep.kind:
                keep.hold_reasons.append(f"reports disagree on the reason: {keep.kind} vs {dup.kind}")
            log.add(dup.message.source, dup.message.ref,
                    f"duplicate report of {keep.employee.id} absence on {keep.date}",
                    f"merged into {keep.message.source} {keep.message.ref}", 0.95)
        out.append(keep)
    return out + loose


def uses_balance(c: CodedAbsence) -> bool:
    """Codes that would change if an earlier absence used a sick day or the clinic day."""
    return c.code in ("SKP", "CLN") or "no sick days left" in c.rule or "already used" in c.rule


def code_events(events: list[AbsenceEvent], period: tuple[date, date], accepted_codes: set[str] | None = None,
                zones: dict[str, str] | None = None) -> None:
    """Apply Article 14 per employee in date order. Held events do not consume balances."""
    by_emp: dict[str, list[AbsenceEvent]] = defaultdict(list)
    for ev in events:
        if ev.rejected or not ev.employee or not ev.date:
            continue
        if not (period[0] <= ev.date <= period[1]):
            ev.hold_reasons.append(f"date {ev.date} outside the open pay period")
            continue
        if ev.date.weekday() >= 5:
            ev.hold_reasons.append(f"{ev.date} is a weekend; no scheduled shift")
            continue
        if not ev.employee.employed_on(ev.date):
            ev.hold_reasons.append(f"{ev.employee.id} not employed on {ev.date}")
            continue
        if not ev.review_approved and (not ev.shift or not ev.kind):
            continue
        if not ev.review_approved and ev.employee.hr.hire_date is None:
            ev.hold_reasons.append(f"{ev.employee.id} has no hire date; paid-leave eligibility cannot be checked")
        if ev.employee.payroll_id is None:
            ev.hold_reasons.append(f"{ev.employee.id} has no payroll record")
        elif ev.employee.payroll_status != "ACTIVE":
            ev.hold_reasons.append(f"{ev.employee.id} is {ev.employee.payroll_status} in payroll")
        by_emp[ev.employee.id].append(ev)

    for emp_events in by_emp.values():
        e = emp_events[0].employee
        # An approved entry is already committed, even if a new earlier report appears on a later run.
        approved = [ev.coded.code for ev in emp_events if ev.review_approved and not ev.held]
        sick = e.hr.sick_days_remaining
        ent = Entitlement(e.hr.union_member, e.hr.employment_type, e.hire_date,
                          None if sick is None else max(0, sick - approved.count("SKP")),
                          True if "CLN" in approved else e.hr.clinic_day_used, approved.count("BRV"))
        automatic = [ev for ev in emp_events if not ev.review_approved]

        def req(ev, when):
            start = datetime.combine(ev.date, SHIFT_START[ev.shift])
            zone = (zones or {}).get(ev.building) or "America/New_York"
            return AbsenceRequest(f"{ev.message.source}|{ev.message.ref}|{ev.date}", ev.kind, ev.date, when, start, zone)

        # re-run until no new hold appears, so a held absence never consumes a balance
        for _ in range(len(emp_events) + 1):
            live = [ev for ev in automatic if not ev.held]
            pending = [p for p in automatic if p.held and p.kind in ("SICK", "CLINIC")]
            coded = {c.ref: c for c in code_absences(ent, [req(ev, ev.received_at) for ev in live])}
            new_hold = False
            for ev in live:
                ev.coded = coded[f"{ev.message.source}|{ev.message.ref}|{ev.date}"]
                earlier = [p for p in pending if p.kind == ev.kind and p.date < ev.date]
                if accepted_codes is not None and ev.coded.code and ev.coded.code not in accepted_codes:
                    ev.hold_reasons.append(f"code {ev.coded.code} not accepted by payroll")
                    new_hold = True
                elif earlier and uses_balance(ev.coded):
                    ev.hold_reasons.append(f"code depends on the {ev.kind.lower()} balance, and an earlier "
                                           f"{ev.kind.lower()} absence on {earlier[0].date} is still held for review")
                    new_hold = True
                elif ev.coded.code is None:
                    ev.hold_reasons.append(ev.coded.review_reason)
                    new_hold = True
                elif ev.alternate_received_at:
                    # same month, same balances used before it; only this absence's notice time changes
                    alt_reqs = [req(o, ev.alternate_received_at if o is ev else o.received_at) for o in live]
                    alt = {c.ref: c for c in code_absences(ent, alt_reqs)}[f"{ev.message.source}|{ev.message.ref}|{ev.date}"]
                    if alt.code != ev.coded.code:
                        ev.hold_reasons.append(
                            f"code depends on unverifiable voicemail time: {ev.coded.code} by log time "
                            f"{ev.received_at:%H:%M}, {alt.code} by caller's stated time "
                            f"{ev.alternate_received_at:%H:%M}")
                        new_hold = True
            if not new_hold:
                break
        for ev in automatic:
            if ev.held and ev.coded is None:
                # code it anyway so the reviewer sees the proposed code, without consuming balance
                ev.coded = code_absences(ent, [req(ev, ev.received_at or ev.message.posted_at)])[0]
            if ev.kind not in ("SICK", "CLINIC", "BEREAVEMENT") or not e.hr.hire_date:
                continue
            if ev.kind == "SICK" and e.hr.sick_days_remaining is None:
                continue
            earlier = [p for p in automatic if p.date < ev.date and not p.held and p.received_at]
            previous = [req(p, p.received_at) for p in earlier]
            zone = ZoneInfo((zones or {}).get(ev.building) or "America/New_York")
            start = datetime.combine(ev.date, SHIFT_START[ev.shift], zone).astimezone(timezone.utc)
            cutoff = start - NOTICE_REQUIRED
            ev.notice_scenarios = {}
            for label, instant in (("on_time", cutoff), ("late", cutoff + timedelta(minutes=1))):
                local = instant.astimezone(zone).replace(tzinfo=None)
                result = code_absences(ent, previous + [req(ev, local)])[-1]
                ev.notice_scenarios[label] = {"received_at": local.isoformat(), "code": result.code,
                                              "rule": result.rule, "reason": result.review_reason}
