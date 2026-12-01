"""Fill a development database from the sample data without a model key.

Runs process() with the hand-written extractions and payroll in dry-run, then stores the result.
For development and screenshots only; the real run is `python -m app run`.
"""

import logging
from pathlib import Path

from app.clients import PayrollClient
from app.config import Settings
from app.pipeline import ApiSnapshot, process
from app.store import Store
from tests.golden.extractions import FixtureReader

ROOT = Path(__file__).resolve().parents[2]

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    s = Settings(data_dir=ROOT / "data", output_dir=ROOT / "output", period="2026-10", payroll_mode="dry-run")
    res = process(s, ApiSnapshot.load(s.raw_dir), FixtureReader(), PayrollClient(s), Store(s.database_url))
    print("stored", len(res.submissions), "absences,", len(res.coverage), "postings")
