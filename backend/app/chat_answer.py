"""Render answers from selected database fields. Model prose never enters the response."""
from decimal import Decimal, InvalidOperation
from typing import Literal

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from .chat_evidence import at_path, match_fact, same_scalar


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row: int = Field(strict=True, ge=1)
    field: str = Field(min_length=1, max_length=120, pattern=r"^[a-zA-Z][a-zA-Z_0-9]*(\.[a-zA-Z][a-zA-Z_0-9]*)*$")
    value: str = Field(min_length=1, max_length=8000)


class AnswerPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answerable: bool
    language: Literal["en", "pt"]
    facts: list[Selection] = Field(max_length=40)


USD_FIELDS = {"amount", "open_amount", "billable", "invoiced_amount", "fixed_fee", "base_rate", "rate",
              "revenue", "labor_cost", "gross_margin", "unbilled_coverage_dollars", "overtime_dollars", "gl_total"}
RATE_FIELDS = {"callout_rate", "fill_rate", "gross_margin_pct"}
PT_LABELS = {"reason":"Motivo", "kind":"Tipo de ausência", "date":"Data", "shift":"Turno", "building":"Edifício",
             "name":"Nome", "employee_name":"Funcionário", "status":"Situação", "final_status":"Situação na folha",
             "decision":"Decisão", "code":"Código", "rule":"Regra", "message":"Mensagem", "text":"Texto",
             "amount":"Valor", "open_amount":"Saldo em aberto", "billable":"Valor faturável", "revenue":"Receita",
             "invoiced_amount":"Valor faturado", "unbilled_coverage_dollars":"Cobertura não faturada",
             "labor_cost":"Custo de mão de obra", "gross_margin":"Margem bruta", "record_count":"Registros"}


def _number(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _display(field, value, portuguese):
    leaf = field.split(".")[-1]
    base = leaf.removeprefix("total_")
    label = leaf.replace("_", " ").capitalize()
    if portuguese:
        name = PT_LABELS.get(base, base.replace("_", " ").capitalize())
        label = "Total · " + name if leaf != base else name
    if isinstance(value, bool):
        return label, (("Sim" if value else "Não") if portuguese else ("Yes" if value else "No"))
    if base in USD_FIELDS | RATE_FIELDS and (amount := _number(value)) is not None:
        formatted = f"{amount:,.2f}" if base in USD_FIELDS else f"{amount:.2%}"
        if portuguese:
            formatted = formatted.translate(str.maketrans({".": ",", ",": "."}))
        if base in USD_FIELDS:
            formatted = ("US$ " if portuguese else "$") + formatted
        return label, formatted
    return label, " ".join(str(value).split())


def render_answer(url, plan, rows, observed_run):
    if not plan.answerable or not plan.facts:
        return None
    portuguese = plan.language == "pt"
    headings = ["Registro", "Campo", "Valor"] if portuguese else ["Record", "Field", "Value"]
    lines = ["| " + " | ".join(headings) + " |", "| --- | --- | --- |"]
    citations, links = {}, []
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL ROLE spine_reader")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        for fact in plan.facts:
            if fact.row > len(rows):
                return None
            row = rows[fact.row - 1]
            if not same_scalar(at_path(row, fact.field), fact.value):
                return None
            matched = match_fact(conn, row, fact.field, observed_run=observed_run if row is observed_run else None)
            if not matched:
                return None
            value, keys, subject = matched
            if not keys:
                return None
            refs = []
            for source, ref in sorted(keys):
                refs.append(citations.setdefault((source, ref), {"source": source, "ref": ref}))
            if not subject:
                subject = (refs[0]["source"] + ":" + refs[0]["ref"] if len(refs) == 1
                           else f"{len(refs)} " + ("registros" if portuguese else "records"))
            label, text = _display(fact.field, value, portuguese)
            cells = [" ".join(str(subject).split()), label, text]
            if len(plan.facts) == 1:
                context = f"**{label}** · {text} ({cells[0]})"
                lines = [context]
            else:
                context = " | ".join(cells)
                lines.append("| " + " | ".join(c.replace("|", r"\|") for c in cells) + " |")
            links.append({"text": text, "context": context, "refs": refs})
    return {"answerable": True, "answer": "\n".join(lines), "citations": list(citations.values()),
            "verified_values": links, "rejected_citations": []}
