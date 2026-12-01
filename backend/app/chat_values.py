"""Bind monetary claims in a model draft to the rows retrieved for this question."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import psycopg
from psycopg.rows import dict_row


MONEY_FIELDS = {
    "amount", "open_amount", "billable", "invoiced_amount", "fixed_fee", "base_rate", "rate",
    "revenue", "labor_cost", "gross_margin", "unbilled_coverage_dollars", "overtime_dollars",
    "gl_total", "total_amount",
}
NUMBER = r"\d+(?:[.,]\d+)*"
UNIT = r"(?:US\$|R\$|\$|€|£|USD\b|BRL\b|EUR\b|GBP\b)"
SUFFIX = r"(?:USD|BRL|EUR|GBP|dollars?|dólares|reais|euros?)\b"
CLAIM = re.compile(rf"(?P<prefix>[-−]?{UNIT}\s*[-−]?\s*{NUMBER})"
                   rf"|(?P<suffix>(?<![\w/#-])[-−]?{NUMBER}\s*{SUFFIX})"
                   rf"|(?P<bare>(?<![\w/#.-])[-−]?{NUMBER}(?![\w/#-]|[.,]\d))",
                   re.I)
SCALE = re.compile(r"^\s*(?:[kmb]\b|thousands?\b|millions?\b|billions?\b|mil\b|milh[ãõ])", re.I)
MONEY_CONTEXT = re.compile(r"\b(?:amount|cost|revenue|margin|price|total|balance|billed|billable|unbilled|"
                          r"invoice|charge|paid|valor|custo|receita|margem|saldo|cobrado|fatur\w*)\b", re.I)
NON_MONEY_UNIT = re.compile(r"^\s*(?:%|hours?\b|days?\b|shifts?\b|postings?\b|invoices?\b|turnos?\b|horas?\b)", re.I)
ASKS_AMOUNT = re.compile(r"\b(?:how much|what (?:is|was) (?:the |its )?(?:revenue|cost|amount|gross margin)|"
                         r"quanto (?:foi|custa|custou)|qual (?:é |foi )?o (?:valor|custo|saldo))\b", re.I)


def dollars(text):
    digits = re.search(NUMBER, text).group()
    if re.search(r"[.,]\d{1,2}$", digits):
        whole, cents = re.split(r"[.,](?=\d{1,2}$)", digits)
    else:
        whole, cents = digits, "00"
    return Decimal(re.sub(r"[.,]", "", whole) + "." + cents) * (-1 if "-" in text or "−" in text else 1)


def row_refs(row):
    refs = row.get("refs")
    if isinstance(refs, list):
        return {(r["source"], str(r["ref"])) for r in refs if isinstance(r, dict)
                and isinstance(r.get("source"), str) and r.get("ref") is not None}
    if isinstance(row.get("source"), str) and row.get("ref") is not None:
        return {(row["source"], str(row["ref"]))}
    if row.get("posting_id"):
        return {("dispatch_posting", str(row["posting_id"]))}
    return set()


def trusted_values(url, cited):
    """Read amounts independently of the model's SQL, including official building aggregates."""
    records = {}
    kpis = {}
    with psycopg.connect(url, row_factory=dict_row) as conn:
        for source, table, key, fields in (
            ("invoice_line", "invoice_line", "ref", "amount"),
            ("gl_line", "gl_line", "ref", "amount"),
            ("ar_document", "ar_item", "entity||'/'||doc_no", "open_amount"),
            ("dispatch_posting", "coverage", "posting_id", "billable,invoiced_amount,overtime_dollars,base_rate"),
            ("contract", "building", "name", "fixed_fee"),
        ):
            keys = [ref for s, ref in cited if s == source]
            if keys:
                for row in conn.execute(f"SELECT {key} AS ref,{fields} FROM {table} WHERE {key}=ANY(%s)", [keys]):
                    ref = row.pop("ref")
                    records[(source, ref)] = {k: v for k, v in row.items() if v is not None}
        for row in conn.execute("SELECT building,figures,refs FROM kpi"):
            kpis[row["building"]] = row
    return records, kpis


def projections(rows):
    for row in rows:
        if isinstance(row.get("figures"), dict) and isinstance(row.get("refs"), dict):
            for field in MONEY_FIELDS.intersection(row["figures"]):
                yield {"building": row.get("building"), "refs": row["refs"].get(field), field: row["figures"][field]}
        if isinstance(row.get("data"), dict):
            yield {**{k: v for k, v in row["data"].items() if k in MONEY_FIELDS}, **row}
        else:
            yield row


def money_facts(rows, cited, records, kpis):
    for row in projections(rows):
        refs = row_refs(row)
        if not refs and isinstance(row.get("ref"), str):
            match = {key for key in cited if key[1] == row["ref"]}
            if len(match) == 1:
                refs = match
        shown = refs & cited
        if not shown:
            continue
        kpi = kpis.get(row.get("building")) if isinstance(row.get("building"), str) else None
        for field in MONEY_FIELDS.intersection(row):
            try:
                value = Decimal(str(row[field])).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
            except (InvalidOperation, ValueError):
                continue
            if kpi and kpi["figures"].get(field) not in ("", None):
                actual_refs = row_refs({"refs": kpi["refs"].get(field)})
                if refs <= actual_refs and value == Decimal(str(kpi["figures"][field])):
                    yield value, shown
                    continue
            if refs != shown or len({s for s, _ in refs}) != 1:
                continue
            # A per-record field or the sum of that same field on all contributing records.
            common = set.intersection(*(set(records.get(ref, {})) for ref in refs))
            if any(value == sum(records[r][f] for r in refs) for f in common
                   if field in ("amount", "total_amount") or field == f):
                yield value, refs


def verified_money(url, answer, rows, citations, question):
    """None means at least one displayed amount could not be attributed unambiguously."""
    cited = {(c["source"], c["ref"]) for c in citations}
    facts = None
    verified = []
    for line in answer.splitlines():
        context = line.strip().strip("|").strip()
        context = re.sub(r"^(?:[-*•]|\d+[.)]|#{1,6})\s+", "", context)
        named = {(s, r) for s, r in cited if re.search(r"(?<![\w/#-])" + re.escape(r) + r"(?![\w/#-])", context)}
        for match in CLAIM.finditer(context):
            text = match[0]
            if match.lastgroup == "bare":
                if not MONEY_CONTEXT.search(context + " " + question) or NON_MONEY_UNIT.match(context[match.end():]):
                    continue
                if any(r == text for _, r in named):
                    continue
            if facts is None:
                records, kpis = trusted_values(url, cited)
                facts = list(money_facts(rows, cited, records, kpis))
            if SCALE.match(context[match.end():]) or re.search(r"[€£]|R\$|BRL|EUR|GBP|reais|euros?", text, re.I):
                return None
            amount = dollars(text)
            options = {frozenset(refs) for value, refs in facts if value == amount
                       and named <= refs}
            if len(options) != 1:
                return None
            refs = options.pop()
            verified.append({"text": text, "context": context,
                             "refs": [{"source": s, "ref": r} for s, r in sorted(refs)]})
    return None if not verified and ASKS_AMOUNT.search(question) else verified
