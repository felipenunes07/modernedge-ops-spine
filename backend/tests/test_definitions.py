from app import definitions


def test_complete_official_prose_formula_and_bands(tmp_path, monkeypatch):
    monkeypatch.setenv("KPI_DOCS_DIR", str(tmp_path))
    coverage = "Filled billable shifts with no invoice.\n\nThe billable amount is:\n\n```\nhours × rate\n```\n\nRound each shift."
    aging = "Age each balance.\n\n| Bucket | Days |\n|---|---|\n| `current` | 0 or fewer |"
    text = f"**Unbilled coverage**\n{coverage}\n\n## Financials\n\n**AR aging**\n{aging}\n"
    (tmp_path / "kpi_definitions.md").write_text(text, encoding="utf-8")
    metrics = definitions.definitions()["metrics"]
    assert metrics["unbilled_coverage_count"]["definition"] == coverage
    assert metrics["unbilled_coverage_dollars"]["definition"] == coverage
    assert metrics["ar_aging"]["definition"] == aging
    assert metrics["ar_aging"]["official"]
    assert not metrics["fill_rate"]["official"]
