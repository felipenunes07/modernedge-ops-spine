# Operations and financial spine

Leadership at a unionized building-services company cannot see who is in each building or what each building earns, and call-outs reach payroll and billing by hand. This system reads the client's files and its three systems, resolves one record per employee, building, department and client, and produces the KPI figures, AR aging, payroll writes, coverage backup notes, exceptions and decisions log that the package README defines. It also runs an interface over the same data.

## Run it

1. Start the client systems from the package: `cd mock_systems && docker compose up --build`.
2. Put the client files in `./data`, or set `DATA_DIR`.
3. Put `ANTHROPIC_API_KEY=...` in `.env` next to `docker-compose.yml`.
4. Run `docker compose up --build`.

If you use the extracted package in place, point Compose at its two directories in the root `.env`.

```dotenv
DATA_DIR=./package/ModernEdge_AI_Solutions_Engineer_Assessment/data
KPI_DOCS_DIR=./package/ModernEdge_AI_Solutions_Engineer_Assessment/docs
```

The `pipeline` service runs once and writes `./output`. Then the interface is at http://localhost:3000, and the API is at http://localhost:8000.

**Exploring the month.** In **Executive overview**, open an absence or dispatch rate to inspect the numerator, denominator, building contribution and underlying records. **All KPIs** connects the figures to their definition, calculation, sources and decisions. When the client supplies `kpi_definitions.md`, the UI shows the client's wording. With data alone it shows **Implementation methodology**. The workspace uses the finance entity name for a single-entity portfolio. Set `WORKSPACE_NAME` to name a multi-entity portfolio.

**Closing and rerunning.** **Month close** lists outstanding coverage, payroll holds, roster corrections and payroll setup follow-ups. Open a coverage note to print it, save a PDF or download the client's text. Recording a follow-up stores an operator note. Matching an invoice still requires an invoice line from the finance system. Payroll decisions go through the existing review queue.

**Run history** starts the same pipeline as the CLI with the configured payroll mode. It shows stages, detected files and formats, observed API/model retries, cache hits, payroll receipts and changes since the preceding comparable snapshot. A database lock prevents concurrent runs and conflicting reviews. Completed instrumented runs retain a downloadable ZIP with the six scored outputs, connector snapshot, write audit, timestamp, file hashes and backend code fingerprint. Older snapshots display only the details originally recorded. The ZIP contains client records and is intended for private use.

| Variable | Default | Meaning |
|---|---|---|
| `DATA_DIR` | `./data` | Client files |
| `KPI_DOCS_DIR` | Same as `DATA_DIR` in Compose | Existing host directory containing the optional `kpi_definitions.md`. When running Python directly, it also discovers a sibling `docs` directory. |
| `PAYROLL_URL`, `DISPATCH_URL`, `FINANCE_URL` | `http://host.docker.internal:8081` / `8082` / `8083` | The three client systems |
| `ANTHROPIC_API_KEY` | none | Anthropic credential for extraction and chat |
| `LLM_MODEL` | `claude-opus-5-5` | Anthropic model ID for extraction and chat. The model must support PDF inputs, structured outputs, medium effort and tool use on the standard Messages API. |
| `PAYROLL_MODE` | `live` | `dry-run` decides everything and writes nothing to payroll |
| `PERIOD` | derived from the time clock | Reporting month, `YYYY-MM` |

A fresh extraction needs a working model key. If the key is missing or the provider fails after the SDK's retries, the run still publishes every output file but writes nothing to payroll. Every absence is held with the reason, the outage is the first `model` row in `exceptions.csv`, and running again once the model is reachable writes them. Sick and clinic balances depend on every absence of the employee, so a partial write could spend the same day twice. That is why it writes none. An individual message that the model declines or cannot validate goes to review with its source reference, and the rest are written.

A review decision is stored with a fingerprint of the message text it was taken on. It is applied again only to that same message, so a decision taken on one dataset never reaches a different call that shares the row number, date and employee ID.

A run reads every input fresh. Running it again converges: it writes nothing new to payroll, and it rebuilds `./output` and the database from the sources.

## Outputs

| File | What it holds |
|---|---|
| `output/kpis_by_building.csv` | One row per building, named as in its Schedule B, with the columns and formats of the package README |
| `output/ar_aging.csv` | Open receivables as of the period end, by bucket, both legal entities |
| `output/payroll_submissions.csv` | One row per absence decided: written or held for review, with the status payroll reports |
| `output/backup_notes/<posting_id>.txt` | One note per filled coverage shift at a building whose agreement makes coverage billable, in the template its Exhibit C requires |
| `output/exceptions.csv` | Every record that could not be resolved or was flagged, with the action taken and a confidence |
| `output/decisions_log.md` | The standing interpretation decisions, then this run's conflicts, held absences and tie-outs |
| `output/payroll_audit.jsonl` | Every payroll request and response |

## Architecture

```
data/ files ─┐                          ┌─ output/*.csv, notes, decisions log
             ├─ collect ─ process ──────┤
3 APIs ──────┘   (raw      (resolve,    └─ Postgres ─ API ─ React interface
                 snapshot)  decide,                    └─ chatbot (read-only SQL)
                            write payroll)
```

`backend/app` holds the Python, organised by job:

- **`pipeline.py`** runs one pass. `collect()` reads the three systems into a raw snapshot. `process()` does everything after that, and takes the model reader as a parameter, so tests run the whole decision path on hand-written extractions.
- **`sources.py`, `contracts.py` and `finance_reports.py`** read the files, the PDFs and the ERP's print reports. These parsers are deterministic.
- **`resolve.py` and `names.py`** resolve buildings, departments and employees across sources by evidence. Nothing about this dataset is hard-coded. A test renames every HR location code and requires identical KPIs.
- **`extraction.py` and `llm.py`** hold what the model is asked to read. That covers call-out messages in four languages, scanned Personnel Action Forms, and amendment clauses the regex does not recognise. Every answer is validated against a schema and cached.
- **`callouts.py` and `absence_rules.py`** decide the absences. They work out which day a message means, who the worker is, when notice was received, and the payroll code under Article 14. All of it is deterministic code.
- **`payroll_writer.py`** writes each absence to payroll exactly once (see below).
- **`coverage.py` and `kpis.py`** handle coverage, overtime, billable amounts, invoice matching, the KPIs and AR aging.
- **`store.py`, `api.py` and `chat.py`** cover Postgres, the HTTP API and the chatbot.

The React and TypeScript workspace opens on **Portfolio overview**. Select a building in the performance table to inspect a shift or select a figure to inspect its source records. Call-out journey keeps the portfolio totals in view and summarizes the month’s reported absences, payroll decisions, dispatch coverage and invoicing. The searchable register below opens the original message, payroll outcome, linked postings and invoice evidence for a single case. Filtering that register leaves the monthly totals intact. Workforce compares staffing, Financials compares invoice revenue and ledger labor, and All KPIs exposes every building measure. In Buildings, select a short shift or a date and shift to see who was scheduled, who appeared, and who provided cover.

Coverage billing compares a posting's contract amount to its matched invoice and backup note. The payroll register traces each absence from the original message to the union rule and submission receipt. The review queue shows the evidence beside the decision. Data quality opens the two sides of a reconciliation or the action taken on a flagged record. Ask the data opens each cited source independently. Use **Ctrl+K** (**⌘K** on Mac) to find a page, building, employee absence, posting or invoice.

Select the circled **i** beside a KPI to inspect its definition, calculation, sources and applicable decisions. **Ask this screen**, in the lower-right corner, opens a conversation beside the current page or evidence panel. Expand **Current view** to check the selection. A new question uses the active building, filters and record. Following up on a previous answer uses that answer’s original selection. When a register search is active, the context includes its match count and up to twelve record IDs. Two suggested questions read directly from stored data: unbilled shifts in the selected billing view and payroll receipts for a selected execution. Those answers are labelled **From the records**. Free-form questions use the configured model and read-only queries.

The Playwright scripts in `frontend/tests` run against a running workspace. Use `screen_assistant.py` for context changes, follow-ups and keyboard behaviour, `screen_lookups.py` for the two database-backed questions and their citations, and `kpi_info.py` for the information controls. Run a script with `python frontend/tests/<script>.py http://localhost:3000`. The translation, drilldown, metric and workflow scripts cover the underlying screens.

**Traceability.** Every input record is stored in `source_record(source, ref, data)`: roster row, punch, call-out, chat message, model extraction, dispatch posting, invoice line, GL line, AR document and contract building. Each KPI figure, roster line and chatbot answer carries the `(source, ref)` keys behind it.

## How the money figures are calculated

The KPI definitions in the package govern every figure. Where they and the data disagree, the definition wins and the conflict goes to the decisions log.

- **Revenue** is the sum of every invoice line whose service period is the month, for the building. Contract, coverage, sundry and credit lines are all included, from both legal entities, whatever the invoice date. Example: Corlett includes a coverage invoice dated November 2 that covers October.
- **Labor cost** is every GL labor line of the building's ledger department, across all accounts and both entities.
- **Gross margin** is revenue minus labor cost. **Gross margin %** is gross margin divided by revenue.
- **Unbilled coverage** applies only at buildings whose agreement makes coverage billable (cost-plus). It counts every filled coverage posting, call-out or vacation, that has no matching coverage line on any invoice.
  - **Matching.** An invoice line is matched by the `ref P-...` it cites. Without a citation, it is matched by building, date, shift, the replacement's name and finally the amount. The next period's invoice register is checked too, so coverage invoiced late is not counted.
  - **Billable amount per shift.** `8 h × base rate × 1.5 if on overtime × (1 + burden) × (1 + markup)`, rounded to the cent. The base rate and burden are the covering employee's own: the CBA 2026 rate and 32% for the bargaining unit, the rate card and 18% for non-union and temps. The markup is the one in force on the shift date.
  - **Check against the client's invoices.** This rule reproduces the client's own coverage invoices to the cent.
- **Overtime dollars** are 8 hours × the covering employee's base rate × 1.5 for each coverage shift filled on overtime, wages only.
- **AR aging** is as of the period end. An invoice is open at its amount less the payments applied to it. A credit memo is open at its own amount, aged from its document date. Items are bucketed by days past due.

**Tie-outs.** Each run checks that building revenue sums to the invoice registers and building labor cost to the GL, to the cent. It also compares GL straight-time wages with the scheduled shifts at the wage schedule. That comparison is an estimate, and a gap above 5% is shown.

## Call-outs to payroll

1. **The model reads the message.** It reports who, which days (as today, tomorrow, a weekday or a date), the reason, the building and the shift, and any contact time the message states. It never sets a date or a code.
2. **Code decides when notice was received.**
   - A phone call counts from the time reception logged it.
   - A voicemail counts from the phone system's timestamp, not the next-morning transcription.
   - A manager's chat message counts from the time the manager says the worker texted.
   - A voicemail with no timestamp is bounded by the last reception close. It is held if that uncertainty changes the code or the day.
3. **Code identifies the worker** by name, building and shift. A dispatch call-out posting breaks a tie between two people with the same name, or settles "tomorrow" in a voicemail left after midnight. A tie that no posting settles is held.
4. **One absence per employee per date.** The earliest report wins, because notice runs from it.
5. **Article 14 applies in date order:** eligibility, then notice, then balance. Late notice does not use a sick day. A held absence never uses a balance.

**Exactly once.** The payroll API has no idempotency key and accepts duplicates, and a 503 can still create the submission (observed on the running service). Each submission carries a key in its note, and the writer follows these rules:
- After any response other than 202, it looks the absence up before posting again.
- After writing, it voids duplicates of absences written in this run.
- It never voids a submission for an absence it did not re-decide in this run. That case is reported instead.
- An entry made outside this system is adopted if it agrees and held if it does not.
- `final_status` is read back from payroll.

`backend/scripts/verify_payroll_idempotency.py` proves this against a local payroll service (it refuses to reset anything not on localhost). It resets payroll, runs twice and checks the result. The last run sent 69 posts for 50 absences and met 22 transient errors. It found 3 cases where a 503 had written anyway and did not post them again. It ended with 0 duplicates and 50 POSTED, and the second run sent no posts.

**Review queue.** Held absences go to the review queue in the interface. Approving one writes it through the same writer and logs the decision.

## Tests

The full backend suite needs the original assessment data, an API snapshot from the same sample, and PostgreSQL. After the Compose pipeline has finished and the API is running, open a terminal at the **repository root**. Keep the same `DATA_DIR` setting you used to start the app. For example, if you extracted the package under `./package`, set `DATA_DIR=./package/ModernEdge_AI_Solutions_Engineer_Assessment/data` in the root `.env`. The default is `./data`.

Create the host snapshot directory with `mkdir -p backend/.cache/raw` (macOS/Linux) or `New-Item -ItemType Directory -Force backend/.cache/raw` (PowerShell). Export the snapshot from the running app's named cache volume.

```
docker compose cp api:/cache/raw/api_snapshot.json ./backend/.cache/raw/api_snapshot.json
```

Start a disposable PostgreSQL instance in a separate Compose project, then run the tests with the backend image. The test container mounts the checkout's backend, including the exported snapshot. The link from `/workspace/data` to `/data` gives the golden tests the package files from your configured `DATA_DIR`. The suite uses fixture model responses and fake payroll clients.

```
docker compose -p modernedge-tests up -d --wait db
docker compose -p modernedge-tests run --build --rm --no-deps -e ANTHROPIC_API_KEY= -v ./backend:/workspace/backend:ro -w /workspace/backend api sh -ec 'ln -s /data /workspace/data && python -m pytest -q -rs -p no:cacheprovider'
```

Check the final pytest summary for **zero failures and zero skips**. `-rs` prints the reason for each skip. A missing sample or snapshot skips golden and pipeline coverage. A missing `DATABASE_URL` skips database-backed checks such as chat and review. When finished, remove the disposable test project and its volumes with `docker compose -p modernedge-tests down -v`.

- **`test_golden.py`** runs the whole decision path on the sample data using fixed extractions. It checks all 52 absences (who, date, code, written or held), the KPI counts for every building, AR buckets, revenue and labor tie-outs, backup-note privacy and a renamed-location-codes variant. It is skipped when the sample data is absent.
- **`test_absence_rules.py`** covers Article 14 edge cases.
- **`test_small_portfolio.py`** builds a February 2028 close for one building and three legal entities. Its expected payroll decisions, margin, receivables and shift charges are calculated from the invented source records. It exercises fixed-fee coverage, both note formats and an unidentified Exhibit C. **`test_unseen_paf.py`** covers new-hire legibility and forms that require manual review.
- **`test_payroll_writer.py`** covers a fake payroll that fails like the real one.
- **`test_finance_reports.py`** covers the report parsers.
- **`test_calculations.py`** covers billable amounts against the client's invoices, AR, dates and punches.
- **`test_names.py`** covers name and building matching.
- **`test_chat.py` and `test_chat_evidence.py`** check that every displayed fact belongs to a record retrieved for that question. They exercise the HTTP question and source endpoints, mismatched absence reasons, unrelated citations and monetary claims. The SDK exchange uses a local test transport.

For an optional live language check, run the command below from the repository root with a working provider key. It sends two invented French messages through the production reader using a temporary cache. One reports a sick child for tomorrow's night shift. The other confirms attendance and asks when to arrive. The script has no payroll client.

```
docker compose run --build --rm --no-deps -v ./backend/scripts/check_french_callouts.py:/app/check_french_callouts.py:ro api python /app/check_french_callouts.py
```

## Decisions

Every interpretation call and its reason is in [`backend/docs/decisions.md`](backend/docs/decisions.md), which is copied into `output/decisions_log.md` with the run's own conflicts.

## Deferred and known limits

- **Time zones.** Time-clock punches with an offset use the dispatch site's time zone. Sites without a known zone use America/New_York.
- **Amendments.** Pricing amendments are extracted by the model and applied by effective date. Only post-count amendments occur in the sample, so the pricing path is untested on real data.
- **Shared ledger departments.** The GL retains the total for each department. When several buildings share one, their labor and margin fields stay blank until the allocation is known. Each affected GL line appears in the exceptions file.
- **Labor variance found by the tie-out.** Meridian Plaza's GL wages run about 11% above the roster estimate, and Meridian One's about 2% below. The weekly pattern suggests wages for the employee who transferred on 10/19 stayed on the old department. Labor cost follows the GL as the KPI definition requires; the variance is reported, not corrected.
- **Interface access.** The interface has no login. The review queue's approve button writes to payroll, so it should sit behind authentication before anyone outside the team can reach it.
- **Chatbot scope.** The chatbot answers from one run's tables. It does not compare months.
