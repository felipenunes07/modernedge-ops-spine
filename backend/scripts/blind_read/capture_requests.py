"""Phase 1: run the pipeline through the production reader with a client that records every request and fails it.
Writes one request per file (system prompt, content, schema) for a blind reader to answer."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, ".")
from app.config import Settings  # noqa: E402
from app.extraction import LlmReader  # noqa: E402
from app.llm import Llm  # noqa: E402
from app.pipeline import ApiSnapshot, process  # noqa: E402
from tests.fakes import FakePayroll  # noqa: E402
from tests.test_golden import DATA, SNAP  # noqa: E402

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)


def key(req) -> str:
    return hashlib.sha1(json.dumps([req["system"], req["messages"]], sort_keys=True, default=str).encode()).hexdigest()[:16]


class Recorder:
    def create(self, **req):
        k = key(req)
        block = req["messages"][0]["content"][0]
        item = {"key": k, "system": req["system"], "schema": req["output_config"]["format"]["schema"]}
        if block["type"] == "document":
            import base64
            pdf = OUT / f"{k}.pdf"
            pdf.write_bytes(base64.b64decode(block["source"]["data"]))
            item["pdf"] = pdf.name
            item["text"] = "\n".join(b.get("text", "") for b in req["messages"][0]["content"] if b["type"] == "text")
        else:
            item["text"] = block["text"]
        (OUT / f"{k}.json").write_text(json.dumps(item, indent=1), encoding="utf-8")
        import anthropic, httpx
        raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))


s = Settings(data_dir=DATA, output_dir=OUT / "_out", period="2026-10", payroll_mode="dry-run", anthropic_api_key="x")
llm = Llm(s)
llm.cache_dir = OUT / "_cache"
llm.cache_dir.mkdir(exist_ok=True)
llm.client = SimpleNamespace(beta=SimpleNamespace(messages=Recorder()))
llm.retries = 1 if hasattr(llm, "retries") else None
process(s, ApiSnapshot.load(SNAP), LlmReader(llm), FakePayroll([]))
print(len(list(OUT.glob("*.json"))), "requests recorded")
