"""Exercise the production reader with two invented French messages and a fresh cache."""

import os
from tempfile import TemporaryDirectory

from app.config import Settings
from app.extraction import read_callout
from app.llm import Llm, LlmUnavailable


def check(reader):
    caller = "Camille Martin"
    received = "Wed 2033-04-13 10:00"
    absence = read_callout(reader, "synthetic-fr-1", "phone", received, caller,
                           "Je suis Camille Martin. Mon fils est malade. "
                           "Je manquerai mon service de nuit demain au Pavillon Azur.")
    if not (absence.is_absence_report and absence.absence_type == "FAMILY_EMERGENCY"
            and absence.shift == "NIGHT" and [day.kind for day in absence.days] == ["TOMORROW"]):
        raise SystemExit("The reader missed the family emergency, night shift or relative day.")
    question = read_callout(reader, "synthetic-fr-2", "phone", received, caller,
                            "Je suis Camille Martin. Mon fils va mieux. Je ferai bien mon service de nuit "
                            "demain. À quelle heure dois-je arriver ?")
    if question.is_absence_report:
        raise SystemExit("The reader treated an arrival-time question as a new absence.")


if __name__ == "__main__":
    settings = Settings()
    if not settings.anthropic_api_key:
        raise SystemExit("Set ANTHROPIC_API_KEY to run this live check.")
    with TemporaryDirectory() as scratch:
        os.environ["LLM_CACHE_DIR"] = scratch
        try:
            check(Llm(settings))
            print("Both French messages passed the live extraction check.")
        except LlmUnavailable as error:
            status = getattr(error.__cause__, "status_code", None)
            detail = f" (HTTP {status})" if status else ""
            raise SystemExit(f"Live extraction unavailable{detail}: {error}") from None
