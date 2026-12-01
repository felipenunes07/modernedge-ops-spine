"""What the LLM is asked to read, and nothing more.

Two jobs: read scanned Personnel Action Forms, and turn one call-out message (reception log row
or chat message) into facts. The model never decides a payroll code, a date or a notice period.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .llm import Llm, file_digest, pdf_block


def unit_or_zero(v: float) -> float:
    """A score outside 0..1 (NaN, infinity, 1.5) is not a score the model can mean: read it as no confidence,
    so the record goes to review instead of passing every threshold."""
    return v if 0.0 <= v <= 1.0 else 0.0


# ---------------------------------------------------------------- Personnel Action Forms

class PafApproval(BaseModel):
    role: str = Field(description="Approval row label, e.g. Human Resources, Operations, Payroll")
    signed: bool = Field(description="True only if a signature is visibly present in the Signature cell")
    signer: str | None
    date: str | None = Field(description="Date in the Date cell as YYYY-MM-DD, or null if empty")


class PafExtraction(BaseModel):
    action: Literal["NEW_HIRE", "TRANSFER", "TERMINATION", "RATE_CHANGE", "LEAVE_OF_ABSENCE", "UNKNOWN"]
    employee_name: str
    employee_id: str | None
    job_class: str | None
    union_member: bool | None
    effective_date: str | None = Field(description="YYYY-MM-DD")
    from_location: str | None = Field(description="Verbatim text of the From row, if any")
    to_location: str | None = Field(description="Verbatim text of the To row, if any")
    location: str | None = Field(description="Verbatim text of the Location row, if any")
    other_fields: list[str] = Field(description="Any other rows as 'Label: value'")
    remarks: str | None
    approvals: list[PafApproval]
    legibility: float = Field(description="0 to 1, how confident you are that you read every field correctly")

    @field_validator("legibility")
    @classmethod
    def _legibility_in_unit(cls, v: float) -> float:
        return unit_or_zero(v)


PAF_SYSTEM = """You transcribe scanned HR Personnel Action Forms. Report exactly what is on the page.
Mark the action whose box is checked with an X. For each approval row, signed is true only when the
Signature cell visibly contains a signature; an empty cell is false even if other rows are signed.
Do not infer or complete anything that is not written."""


def read_paf(llm: Llm, path: Path) -> PafExtraction:
    return llm.extract(
        PAF_SYSTEM,
        [pdf_block(path), {"type": "text", "text": "Transcribe this Personnel Action Form."}],
        PafExtraction,
        cache_parts=("paf", file_digest(path)),
    )


# ---------------------------------------------------------------- Call-outs

AbsenceType = Literal["SICK", "CLINIC", "BEREAVEMENT", "JURY", "FAMILY_EMERGENCY", "PERSONAL", "VACATION", "OTHER"]


class DayReference(BaseModel):
    kind: Literal["TODAY", "TOMORROW", "YESTERDAY", "WEEKDAY", "PAST_WEEKDAY", "DATE"] = Field(
        description="TODAY for today/tonight/this morning; TOMORROW for tomorrow; YESTERDAY for yesterday or "
                    "last night; WEEKDAY for a coming named weekday ('on Monday', 'Friday'); PAST_WEEKDAY for a "
                    "named weekday already gone ('I missed Monday', 'was out Friday'); DATE for an explicit "
                    "calendar date")
    weekday: Literal["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"] | None
    date: str | None = Field(description="YYYY-MM-DD, only when kind is DATE")
    words: str = Field(description="The words in the message that refer to this day, verbatim")


class CalloutExtraction(BaseModel):
    is_absence_report: bool = Field(
        description="True if the message reports that a worker will miss (part of) a scheduled shift")
    not_absence_reason: str | None = Field(
        description="When false: what the message is instead (late arrival, payroll question, chatter...)")
    is_repeat_of_earlier_report: bool = Field(
        description="True if the message says it confirms or repeats a call-out already made "
                    "('called back to confirm', 'said they called the front desk too')")
    absent_worker_name: str | None = Field(description="Name of the absent worker exactly as written")
    absence_type: AbsenceType | None = Field(
        description="SICK: the worker is ill. FAMILY_EMERGENCY: a family member (e.g. child) is ill or an "
                    "urgent family matter. CLINIC: a medical appointment / clinic day. BEREAVEMENT: death in "
                    "the family. JURY: jury duty. PERSONAL: personal day. VACATION: planned vacation")
    building_text: str | None = Field(description="Building as written, e.g. 'Meridian One Bldg', 'Corlett'")
    shift: Literal["DAY", "NIGHT"] | None = Field(
        description="NIGHT if the message says night/tonight shift or 'tonight'; DAY if day shift or today "
                    "in a day context; null if not stated")
    days: list[DayReference] = Field(description="Every day the worker says they will miss")
    stated_contact_time: str | None = Field(
        description="HH:MM (24h) if the message states when the worker actually made contact, different "
                    "from the message time, e.g. 'texted me this morning around 10:32' -> '10:32', "
                    "'it's about 11 in the morning' -> '11:00'. Otherwise null")
    stated_contact_day: DayReference | None = Field(
        default=None, description="The day of stated_contact_time when the message says it was not today "
                                  "('texted me yesterday at 06:30' -> YESTERDAY); null when today or not stated")
    english_summary: str = Field(description="One-line English translation/summary of the message")
    confidence: float = Field(description="0 to 1: how sure you are about the fields above")

    @field_validator("confidence")
    @classmethod
    def _confidence_in_unit(cls, v: float) -> float:
        return unit_or_zero(v)


CALLOUT_SYSTEM = """You read attendance messages for a building-services company. Messages come from a
reception call log (typed by reception, sometimes transcribed voicemails, often in Spanish, Albanian or
Serbian) or from the area managers' group chat (a manager relaying what a worker told them).
Extract only what the message says. Do not compute dates: describe each missed day as TODAY, TOMORROW,
YESTERDAY, a WEEKDAY or an explicit DATE, using the words of the message ('tonight' and 'today' are TODAY,
'mañana', 'nesër', 'sutra' are TOMORROW, 'sot', 'sonte', 'hoy', 'esta noche' are TODAY,
'yesterday', 'last night', 'ayer', 'anoche', 'dje', 'mbrëmë', 'juče', 'sinoć' are YESTERDAY).
A worker sick themselves is SICK; a sick child or family member is FAMILY_EMERGENCY.
If the message is not an absence report (running late, a question, building chatter), say so."""


def callout_prompt(channel: str, when: str, caller: str, message: str) -> str:
    return (
        f"Channel: {channel}\n"
        f"Message received/posted: {when}\n"
        f"Caller / author: {caller}\n"
        f"Message: {message}"
    )


def read_callout(llm: Llm, source: str, channel: str, when: str, caller: str, message: str) -> CalloutExtraction:
    text = callout_prompt(channel, when, caller, message)
    return llm.extract(
        CALLOUT_SYSTEM,
        [{"type": "text", "text": text}],
        CalloutExtraction,
        cache_parts=("callout", source, text),
    )


# ---------------------------------------------------------------- Contract amendments

class AmendmentChange(BaseModel):
    building: str = Field(description="Building name exactly as the amendment writes it")
    field: Literal["DAY_POSTS", "NIGHT_POSTS", "MARKUP_PERCENT", "FIXED_MONTHLY_FEE", "OTHER"]
    old_value: str | None
    new_value: str | None = Field(description="New number only, e.g. '8', '15', '72400.00'")
    effective_date: str | None = Field(description="YYYY-MM-DD")
    clause: str = Field(description="The clause text, verbatim")


class AmendmentExtraction(BaseModel):
    changes: list[AmendmentChange]


AMENDMENT_SYSTEM = """You read amendments to building-services agreements. List every change the amendment
makes to a building's staffing (day or night posts) or pricing (cost-plus markup percent, fixed monthly fee),
with its effective date. Clauses that change nothing (insurance, notices, 'remains in effect') are not changes.
Report only what the text states."""


def read_amendment(llm: Llm, path: Path, text: str) -> AmendmentExtraction:
    return llm.extract(AMENDMENT_SYSTEM, [{"type": "text", "text": text}], AmendmentExtraction,
                       cache_parts=("amendment", file_digest(path)))


# ---------------------------------------------------------------- Agreements the parser cannot read

class AgreementBuilding(BaseModel):
    name: str = Field(description="Building name exactly as Schedule B writes it")
    day_posts: int
    night_posts: int
    fixed_monthly_fee: float | None = Field(description="Monthly fee in dollars when priced as a fixed fee, else null")
    markup_percent: float | None = Field(description="Cost-plus markup percent (12 for 12%) when cost plus, else null")
    coverage_billable: bool = Field(description="True when coverage labor is separately billable")


class AgreementExtraction(BaseModel):
    buildings: list[AgreementBuilding]


AGREEMENT_SYSTEM = """You read Schedule B of a building-services agreement. List each building with its day posts,
night posts, pricing (a fixed monthly fee, or a cost-plus markup percent) and whether coverage labor is separately
billable. Report only what the schedule states."""


def read_agreement(llm: Llm, path: Path, text: str) -> AgreementExtraction:
    return llm.extract(AGREEMENT_SYSTEM, [{"type": "text", "text": text}], AgreementExtraction,
                       cache_parts=("agreement", file_digest(path)))


class LlmReader:
    """The production reader: every unstructured input goes through the model, cached."""

    def __init__(self, llm: Llm):
        self.llm = llm

    def callout(self, m) -> CalloutExtraction:
        return read_callout(self.llm, m.source, m.channel, f"{m.posted_at:%a %Y-%m-%d %H:%M}", m.caller, m.text)

    def paf(self, path: Path) -> PafExtraction:
        return read_paf(self.llm, path)

    def amendment(self, path: Path, text: str) -> AmendmentExtraction | None:
        return read_amendment(self.llm, path, text)

    def agreement(self, path: Path, text: str) -> AgreementExtraction | None:
        return read_agreement(self.llm, path, text)
