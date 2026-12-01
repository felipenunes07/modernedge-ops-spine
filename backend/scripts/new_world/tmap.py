"""The renaming used to build a new world and to rename the golden answer the same way."""
import re

MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"


def case_like(src: str, new: str) -> str:
    if src.isupper():
        return new.upper()
    if src.islower():
        return new.lower()
    return new[0].upper() + new[1:].lower()


def make_T(maps: dict):
    words, codes, years = maps["words"], maps["codes"], maps["years"]
    if not words and not codes and not years:
        return lambda s: s
    lower = {k.lower(): v for k, v in words.items()}
    word_re = re.compile(r"\b(" + "|".join(sorted(map(re.escape, words), key=len, reverse=True)) + r")\b", re.I)
    code_re = re.compile(r"\b(" + "|".join(codes) + r")\b")
    ids = [(re.compile(r"\bE10(\d{3})\b"), r"E70\1"), (re.compile(r"\b0010(\d{3})\b"), r"0070\1"),
           (re.compile(r"\bBLD-(\d\d)\b"), r"LOC-\1"), (re.compile(r"\bS-1(\d\d)\b"), r"K-1\1"),
           (re.compile(r"\bDS-(\d{4})\b"), r"DQ-\1"), (re.compile(r"\bW-(\d{4})\b"), r"V-\1")]
    # one pass, so a year already moved is never moved again; years only where they are clearly part of a date
    year_re = re.compile(
        r"(?P<iso>(?<![\d])20[0-3]\d)(?=-\d\d)"                                   # 2026-10-14, 2026-10
        r"|(?<=\d/)(?P<us>20[0-3]\d)\b"                                            # 10/14/2026
        r"|\b(?P<p2>\d{1,2}/\d{1,2}/)(?P<yy>\d\d)\b(?![/\d])"                     # 10/01/26
        rf"|\b(?P<pm>(?:{MONTHS})[a-z]*\.? (?:\d{{1,2}}, )?)(?P<my>20[0-3]\d)\b"   # October 14, 2026 / Oct 2026
        r"|(?<=_)(?P<us_>20[0-3]\d)(?![\d-])"                                      # clinic_day_used_2026
        rf"|\b(?P<pd>\d{{1,2}}-(?:{MONTHS.upper()})-)(?P<dy>\d\d(?:\d\d)?)\b"   # 12-OCT-26, 11-NOV-2026
        r"|(?<![A-Za-z])FY(?P<fy>\d\d)\b")

    def year(m):
        g = m.groupdict()
        if g["iso"]:
            return str(int(g["iso"]) + years)
        if g["us"]:
            return str(int(g["us"]) + years)
        if g["yy"]:
            return f"{g['p2']}{int(g['yy']) + years:02d}"
        if g["my"]:
            return g["pm"] + str(int(g["my"]) + years)
        if g["us_"]:
            return str(int(g["us_"]) + years)
        if g["dy"]:
            return g["pd"] + (f"{int(g['dy']) + years:02d}" if len(g["dy"]) == 2 else str(int(g["dy"]) + years))
        return f"FY{int(g['fy']) + years}"

    def T(s):
        if not isinstance(s, str):
            return s
        if words:
            s = word_re.sub(lambda m: case_like(m.group(0), lower[m.group(0).lower()]), s)
        if codes:
            s = code_re.sub(lambda m: codes[m.group(0)], s)
        if words:
            for rx, rep in ids:
                s = rx.sub(rep, s)
        return year_re.sub(year, s) if years else s

    return T
