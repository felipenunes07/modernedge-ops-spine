"""Thin wrapper over the Anthropic SDK: structured output validated by Pydantic, with a disk cache.

The cache key is the model, prompt, inputs and schema, so a re-run over the same data gives the
same extraction (repeatable runs and no repeated spend). The model only ever extracts facts;
every business rule (dates, notice, entitlement, codes) is applied afterwards in code.
"""

import base64
import hashlib
import json
import logging
from pathlib import Path
from typing import TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from .config import Settings
from . import run_events as observe

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LlmUnavailable(RuntimeError):
    pass


class ModelServiceUnavailable(LlmUnavailable):
    """A missing credential or failed provider request: the record is held, and the run writes nothing to payroll."""


def strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic JSON schema made strict: every object closed and every property required."""
    schema = model.model_json_schema()

    def fix(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"])
            for k in ("title", "default"):
                node.pop(k, None)
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)
    fix(schema)
    return schema


def _sdk_attempt(request):
    # Stainless marks automatic transport retries; validation retries are counted separately below.
    if request.headers.get("x-stainless-retry-count", "0").isdigit() and int(request.headers.get("x-stainless-retry-count", "0")):
        observe.count("model_calls")
        observe.count("model_retries")


class Llm:
    def __init__(self, s: Settings):
        self.s = s
        self.cache_dir = s.llm_cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.client = anthropic.Anthropic(api_key=s.anthropic_api_key, max_retries=4,
            http_client=anthropic.DefaultHttpxClient(event_hooks={"request": [_sdk_attempt]})) if s.anthropic_api_key else None
        self.calls = 0
        self.outage: str | None = None

    def _key(self, *parts) -> str:
        h = hashlib.sha256()
        for p in parts:
            h.update(p if isinstance(p, bytes) else json.dumps(p, sort_keys=True, default=str).encode())
        return h.hexdigest()[:32]

    def extract(self, system: str, content: list[dict], out: type[T], cache_parts: tuple) -> T:
        schema = strict_schema(out)
        key = self._key(self.s.model, system, cache_parts, schema)
        cached = self.cache_dir / f"{key}.json"
        if cached.exists():
            parsed = out.model_validate_json(cached.read_text(encoding="utf-8"))
            observe.count("model_cache_hits")
            return parsed
        if self.client is None:
            raise ModelServiceUnavailable("ANTHROPIC_API_KEY is required for uncached inputs")
        if self.outage:
            # the SDK already retried; waiting out its backoff again for every remaining record only delays the run
            raise ModelServiceUnavailable(f"{self.outage} (earlier in this run)")

        last_error = None
        for _attempt in range(3):
            self.calls += 1
            observe.count("model_calls")
            if _attempt:
                observe.count("model_retries")
            try:
                resp = self._create(schema, system, content)
            except anthropic.APIError as e:
                self.outage = f"model API error: {type(e).__name__}"
                raise ModelServiceUnavailable(self.outage) from e
            if resp.stop_reason == "refusal":
                raise LlmUnavailable("model declined the request")
            text = next((b.text for b in resp.content if b.type == "text"), "")
            try:
                parsed = out.model_validate_json(text)
            except ValidationError as e:  # schema-valid JSON can still fail our field validators
                last_error = e
                log.warning("LLM output failed validation, retrying: %s", e)
                continue
            cached.write_text(parsed.model_dump_json(indent=1), encoding="utf-8")
            return parsed
        raise LlmUnavailable(f"LLM output failed validation 3 times: {last_error}")

    def _create(self, schema: dict, system: str, content: list[dict]):
        return self.client.beta.messages.create(
            model=self.s.model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            system=system,
            messages=[{"role": "user", "content": content}],
        )


def pdf_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode()
    return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}}


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
