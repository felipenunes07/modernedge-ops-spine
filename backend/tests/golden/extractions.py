"""What a correct reader extracts from each message of the sample dataset, written by hand.

Used to test everything after extraction (dates, identity, notice, codes, dedupe) against the
independent expectations in expected_absences.csv, without calling a model.
"""

from app.extraction import CalloutExtraction, DayReference, PafExtraction, PafApproval


def day(kind, weekday=None):
    return DayReference(kind=kind, weekday=weekday, date=None, words="")


def absent(name, kind, building, shift, days, stated=None, repeat=False, conf=0.95):
    return CalloutExtraction(
        is_absence_report=True, not_absence_reason=None, is_repeat_of_earlier_report=repeat,
        absent_worker_name=name, absence_type=kind, building_text=building, shift=shift, days=days,
        stated_contact_time=stated, english_summary="", confidence=conf)


def other(reason):
    return CalloutExtraction(
        is_absence_report=False, not_absence_reason=reason, is_repeat_of_earlier_report=False,
        absent_worker_name=None, absence_type=None, building_text=None, shift=None, days=[],
        stated_contact_time=None, english_summary=reason, confidence=0.95)


T, TM = day("TODAY"), day("TOMORROW")
NIGHT, DAY = "NIGHT", "DAY"

RECEPTION = {
    "2": absent("Gloria Ramirez", "FAMILY_EMERGENCY", "Meridian One", NIGHT, [T]),
    "3": absent("Angela B.", "SICK", "Bramwell Annex", DAY, [T]),
    "4": absent("Fatmire Berisha", "FAMILY_EMERGENCY", "Bramwell House", DAY, [T]),
    "5": absent("Fatos Kelmendi", "SICK", "Halcyon", NIGHT, [TM]),
    "6": absent("Ramon", "FAMILY_EMERGENCY", "Halcyon Tower", NIGHT, [T]),
    "7": absent("Fernando Almonte", "SICK", "Corlett", DAY, [T]),
    "8": absent("Mimoza Leka", "FAMILY_EMERGENCY", "Meridian Plaza", NIGHT, [T]),
    "9": other("asking about a direct deposit change"),
    "10": absent("Kevin", "SICK", "Bramwell Annex", DAY, [T]),
    "11": absent("Valbona Kelmendi", "SICK", "Corlett", DAY, [T]),
    "12": absent("Andre", "SICK", "Meridian One Bldg", NIGHT, [TM]),
    "13": absent("Biljana Petrovic", "JURY", "Meridian Plaza", None, [day("WEEKDAY", "MON")]),
    "14": absent("Besnik Rexhepi", "SICK", "Corlett", NIGHT, [T]),
    "15": absent("Miguel Gonzalez", "SICK", "Halcyon Tower", DAY, [TM]),
    "16": absent("Fatmire Berisha", "SICK", "Bramwell House", DAY, [TM]),
    "17": absent("Jennifer W.", "CLINIC", "Bramwell House", NIGHT, [T]),
    "18": absent("Darnell Walker", "SICK", "Meridian One", NIGHT, [T]),
    "19": absent("Besnik Rexhepi", "CLINIC", "Corlett Building", NIGHT, [T]),
    "20": absent("Miguel Gonzalez", "PERSONAL", "Halcyon Tower", None, [TM]),
    "21": absent("Darnell W.", "PERSONAL", "Meridian One", NIGHT, [T]),
    "22": absent("Ilir Shala", "SICK", "Corlett", NIGHT, [T]),
    "23": absent("Carlos Lopez", "PERSONAL", "Meridian One", NIGHT, [T]),
    "24": absent("Carlos Lopez", None, None, None, [], repeat=True),
    "25": absent("Terrence Coleman", "SICK", "Bramwell Annex", NIGHT, [T]),
    "26": absent("Bennett, David", "FAMILY_EMERGENCY", "Bramwell House", NIGHT, [T]),
    "27": absent("Krasniqi, Mimoza", "SICK", "Halcyon Tower", NIGHT, [T]),
    "28": absent("Blerina Hasani", "PERSONAL", "Halcyon Tower", None, [TM]),
    "29": absent("Yolanda", "SICK", "Bramwell Annex", NIGHT, [TM]),
    "30": absent("Angela Moore", "CLINIC", "Meridian One Bldg", NIGHT, [T]),
    "31": absent("Besnik Rexhepi", "SICK", "Corlett", NIGHT, [T], stated="11:00"),
    "32": absent("Valbona", "SICK", "Corlett Building", DAY, [TM]),
    "33": absent("Gloria Ramirez", "SICK", "Meridian One", NIGHT, [T]),
    "34": absent("Jovanovic, Jelena", "SICK", "Bramwell Annex", NIGHT, [T]),
    "35": other("running about 20 minutes late, will be in"),
    "36": absent("Robert", "SICK", "Bramwell House", DAY, [TM]),
    "37": absent("Maria", "SICK", "the building", NIGHT, [TM]),
    "38": absent("Teuta Bytyqi", "BEREAVEMENT", "Halcyon", NIGHT, [T, day("WEEKDAY", "FRI")]),
    "39": absent("Ramon Cruz", "JURY", "Halcyon Tower", None, [day("WEEKDAY", "TUE")]),
    "40": absent("Kevin Harris", "JURY", "Bramwell Annex", None, [day("WEEKDAY", "TUE")]),
    "41": absent("Ilir Shala", "SICK", "Corlett", NIGHT, [T]),
    "42": absent("Besnik Rexhepi", "SICK", "Corlett", NIGHT, [T]),
    "43": absent("Jovanovic, Biljana", "SICK", "Corlett Building", NIGHT, [T]),
    "44": absent("Jennifer Williams", "SICK", "Bramwell House", NIGHT, [T]),
    "45": absent("Miguel R.", "SICK", "Bramwell Annex", NIGHT, [T]),
    "46": absent("Wilfredo Gonzalez", "SICK", "Bramwell House", DAY, [TM]),
    "47": absent("Zoran", "SICK", "Meridian Plaza", NIGHT, [TM]),
    "48": absent("Angela", "SICK", "Bramwell Annex", DAY, [TM]),
    "49": absent("Fatmire", "CLINIC", "Bramwell House", None, [TM]),
    "50": absent("Hector L.", "PERSONAL", "Bramwell House", None, [T]),
    "51": absent("Maria Gonzalez", "PERSONAL", "Corlett", None, [T]),
}

CHAT = {
    "2026-10-07 09:47:00": absent("Jelena", "FAMILY_EMERGENCY", "Bramwell Annex", NIGHT, [T]),
    "2026-10-09 09:26:00": absent("Andre", "SICK", "Meridian One", NIGHT, [T], repeat=True),
    "2026-10-12 09:11:00": absent("Ana L", "SICK", "Corlett Building", NIGHT, [T]),
    "2026-10-15 13:20:00": absent("Gloria", "SICK", "Meridian One", NIGHT, [T], stated="10:32"),
    "2026-10-23 10:37:00": absent("Miguel R", "SICK", "Bramwell Annex", NIGHT, [T]),
}


def paf(action, emp_id, name, eff, frm=None, to=None, loc=None, signed=("Human Resources", "Operations", "Payroll")):
    roles = ["Human Resources", "Operations", "Payroll"]
    return PafExtraction(
        action=action, employee_name=name, employee_id=emp_id, job_class=None, union_member=True,
        effective_date=eff, from_location=frm, to_location=to, location=loc, other_fields=[], remarks=None,
        approvals=[PafApproval(role=r, signed=r in signed, signer=None, date=None) for r in roles], legibility=0.95)


PAFS = {
    "PAF_scan_223394.pdf": paf("TRANSFER", "E10044", "Brian E. Walker", "2026-10-26",
                               "BLD-05 (Bramwell House), Night, Dept 450", "BLD-06 (Bramwell Annex), Night, Dept 460",
                               signed=("Human Resources",)),
    "PAF_scan_489006.pdf": paf("TERMINATION", "E10010", "Jennifer G. Moore", "2026-10-09",
                               loc="BLD-01 (Halcyon Tower), Night"),
    "PAF_scan_721704.pdf": paf("NEW_HIRE", "E10061", "Wilfredo M. Gonzalez", "2026-10-26",
                               loc="BLD-05 (Bramwell House), Day, Dept 450"),
    "PAF_scan_818853.pdf": paf("TRANSFER", "E10028", "Mimoza M. Leka", "2026-10-19",
                               "BLD-03 (Meridian Plaza), Night, Dept 430", "BLD-02 (Meridian One), Night, Dept 420"),
}


class FixtureReader:
    """Stands in for the LLM reader: returns the hand-written extraction for each message."""

    def callout(self, msg):
        table = RECEPTION if msg.source == "reception_log" else CHAT
        return table.get(msg.ref) or other("chatter")

    def paf(self, path):
        return PAFS[path.name]

    def amendment(self, path, text):
        return None
