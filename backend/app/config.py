import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name) or default


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", "./data")))
    output_dir: Path = field(default_factory=lambda: Path(_env("OUTPUT_DIR", "./output")))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", ""))

    payroll_url: str = field(default_factory=lambda: _env("PAYROLL_URL", "http://localhost:8081"))
    dispatch_url: str = field(default_factory=lambda: _env("DISPATCH_URL", "http://localhost:8082"))
    finance_url: str = field(default_factory=lambda: _env("FINANCE_URL", "http://localhost:8083"))

    # credentials as published in each system's API.md; overridable for other environments
    payroll_api_key: str = field(default_factory=lambda: _env("PAYROLL_API_KEY", "assess-7f3c9a"))
    dispatch_client_id: str = field(default_factory=lambda: _env("DISPATCH_CLIENT_ID", "me-assess"))
    dispatch_client_secret: str = field(default_factory=lambda: _env("DISPATCH_CLIENT_SECRET", "d1sp4tch-s3cret"))
    finance_user: str = field(default_factory=lambda: _env("FINANCE_USER", "svc_assess"))
    finance_password: str = field(default_factory=lambda: _env("FINANCE_PASSWORD", "Q4-close!"))

    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY", ""))
    model: str = field(default_factory=lambda: _env("LLM_MODEL", "claude-opus-5-5"))

    # reporting period YYYY-MM; empty means derive it from the time clock punches (see pipeline)
    period: str = field(default_factory=lambda: _env("PERIOD", ""))

    # payroll write mode: "live" writes, "dry-run" logs what it would write
    payroll_mode: str = field(default_factory=lambda: os.environ.get("PAYROLL_MODE", "live"))
    # events below this confidence go to the review queue instead of payroll
    review_threshold: float = field(default_factory=lambda: float(_env("REVIEW_THRESHOLD", "0.8")))

    def __post_init__(self):
        mode = self.payroll_mode.strip().lower()
        if mode not in {"dry-run", "live"}:
            raise ValueError("PAYROLL_MODE must be dry-run or live")
        object.__setattr__(self, "payroll_mode", mode)
        if self.period:  # 'Oct 2026', '10/2026', '202610' -> '2026-10'
            from .finance_reports import norm_period
            object.__setattr__(self, "period", norm_period(self.period))
            m = re.fullmatch(r"(\d{4})-(\d{2})", self.period)
            if not (m and 1 <= int(m[2]) <= 12):
                raise ValueError(f"PERIOD must be a month as YYYY-MM (e.g. 2026-10), got {self.period!r}")

    @property
    def period_start(self) -> date:
        y, m = map(int, self.period.split("-"))
        return date(y, m, 1)

    @property
    def period_end(self) -> date:
        y, m = map(int, self.period.split("-"))
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        return date.fromordinal(nxt.toordinal() - 1)

    @property
    def raw_dir(self) -> Path:
        return Path(_env("RAW_DIR", "./.cache/raw"))

    @property
    def llm_cache_dir(self) -> Path:
        return Path(_env("LLM_CACHE_DIR", "./.cache/llm"))
