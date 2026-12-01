import csv
from dataclasses import dataclass, asdict
from pathlib import Path


@dataclass(frozen=True)
class ExceptionRow:
    source: str
    record_ref: str
    issue: str
    action_taken: str
    confidence: float


class ExceptionLog:
    """Everything the system could not resolve or chose to flag (output/exceptions.csv)."""

    def __init__(self):
        self.rows: list[ExceptionRow] = []
        self._seen: set[tuple] = set()

    def add(self, source: str, record_ref: str, issue: str, action_taken: str, confidence: float) -> None:
        key = (source, record_ref, issue)
        if key in self._seen:
            return
        self._seen.add(key)
        self.rows.append(ExceptionRow(source, str(record_ref), issue, action_taken, round(float(confidence), 2)))

    def write(self, path: Path) -> None:
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["source", "record_ref", "issue", "action_taken", "confidence"])
            w.writeheader()
            for r in self.rows:
                w.writerow(asdict(r))
