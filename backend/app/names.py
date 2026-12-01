"""Normalisation and matching for building names and person names.

Every source spells buildings and people differently ("HALCYON TWR", "Halcyon Twr",
"Meridian 1", "Meridian One Bldg", "Corlett"). Matching works on token sets after
expanding known abbreviations, never on hard-coded building names.
"""

import re
import unicodedata
from difflib import SequenceMatcher

ABBREVIATIONS = {
    "TWR": "TOWER",
    "TWRS": "TOWERS",
    "PLZ": "PLAZA",
    "HSE": "HOUSE",
    "BLDG": "BUILDING",
    "BLD": "BUILDING",
    "ANX": "ANNEX",
    "CTR": "CENTER",
    "CNTR": "CENTER",
    "ST": "STREET",
    "AVE": "AVENUE",
    "SQ": "SQUARE",
    "1": "ONE",
    "2": "TWO",
    "3": "THREE",
    "4": "FOUR",
    "5": "FIVE",
}
# words that do not tell two buildings apart
GENERIC = {"THE", "BUILDING", "BLDG"}


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def building_tokens(name: str) -> frozenset[str]:
    text = strip_accents(name).upper()
    text = re.sub(r"\(.*?\)", " ", text)  # "(OLD - DO NOT USE)"
    words = re.findall(r"[A-Z0-9]+", text)
    expanded = [ABBREVIATIONS.get(w, w) for w in words]
    return frozenset(w for w in expanded if w not in GENERIC)


def match_building(alias: str, canonical: list[str]) -> tuple[str | None, float]:
    """Return (canonical building name, confidence) for a free-text building reference."""
    toks = building_tokens(alias)
    if not toks:
        return None, 0.0
    exact = [c for c in canonical if building_tokens(c) == toks]
    if len(exact) == 1:
        return exact[0], 1.0
    # alias is a unique subset ("Corlett" -> "Corlett Building", "Halcyon" -> "Halcyon Tower")
    subset = [c for c in canonical if toks <= building_tokens(c)]
    if len(subset) == 1:
        return subset[0], 0.9
    if len(subset) > 1:
        return None, 0.0  # ambiguous ("Meridian", "Bramwell")
    # fall back on string similarity of the expanded names
    joined = " ".join(sorted(toks))
    scored = sorted(
        ((SequenceMatcher(None, joined, " ".join(sorted(building_tokens(c)))).ratio(), c) for c in canonical),
        reverse=True,
    )
    if scored and scored[0][0] >= 0.85 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.1):
        return scored[0][1], round(scored[0][0] * 0.8, 2)
    return None, 0.0


def person_tokens(name: str) -> list[str]:
    text = strip_accents(name).upper()
    if "," in text:  # "LAST, FIRST M" -> "FIRST M LAST"
        last, _, first = text.partition(",")
        text = f"{first} {last}"
    return re.findall(r"[A-Z]+", text)


def name_score(text: str, first: str, last: str, middle: str = "") -> float:
    """How well a free-text person reference fits a roster name. 0 means no fit.

    Handles "Gloria Ramirez", "Ramirez, Gloria", "Angela B.", "Ana L", "F. Berisha", "Jennifer W".
    """
    toks = person_tokens(text)
    if not toks:
        return 0.0
    first, last, middle = first.upper(), last.upper(), (middle or "").upper()
    full = [t for t in toks if len(t) > 1]
    initials = [t for t in toks if len(t) == 1]
    has_first = first in full
    has_last = last in full
    if has_first and has_last:
        return 1.0
    if has_first and not full[1:] and initials:  # "Angela B."
        return 0.85 if initials[0] == last[0] else 0.0
    if has_last and initials and not [t for t in full if t != last]:  # "F. Berisha"
        return 0.85 if initials[0] == first[0] else 0.0
    if has_first and len(full) == 1 and not initials:  # "Jelena"
        return 0.6
    if has_last and len(full) == 1 and not initials:
        return 0.4
    return 0.0
