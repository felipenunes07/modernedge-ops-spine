from app import definitions


def test_data_only_and_package_definitions_and_explicit_override(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.delenv("KPI_DOCS_DIR", raising=False)
    assert definitions.definitions()["document"] == "Implementation methodology"

    (data / "kpi_definitions.md").write_text("**Fill rate**\nFrom data")
    assert definitions.definitions()["metrics"]["fill_rate"]["definition"] == "From data"

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "kpi_definitions.md").write_text("**Fill rate**\nFrom package docs")
    assert definitions.definitions()["metrics"]["fill_rate"]["definition"] == "From package docs"

    monkeypatch.setenv("KPI_DOCS_DIR", str(data))
    assert definitions.definitions()["metrics"]["fill_rate"]["definition"] == "From data"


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
