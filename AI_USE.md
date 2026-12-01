# Note on AI tool use

## Candidate review

Felipe reviewed the running interface and reported that the building selector was not changing the view, that the executive overview was hard to find and that the KPI explanations were not visible. His feedback led to a translation regression test, clearer navigation, visible information controls and a chat that keeps the current screen in context. The engineering checks below were performed with AI tools.

## Where AI tools were used

- **Coding assistant.** Claude Code (model Claude Opus 5.5) wrote much of the initial code, tests and documentation. The commit history shows the order of the work.
- **AI-assisted reviews.** Separate AI review passes compared the implementation with the package specification and checked the code. The decisions log records the interpretation choices.
- **Codex.** Codex reviewed the backend against the brief, reproduced payroll, cost allocation and chatbot defects, implemented the fixes and added regression tests. It also exercised the missing-key startup path and the payroll retry path on isolated local services.
- **Inside the product.** At runtime the system calls Claude for three reading tasks:
  - reading call-out messages, many of them in Spanish, Albanian or Serbian;
  - reading the scanned Personnel Action Forms;
  - reading amendment clauses the parser does not recognise.

  It also powers the chatbot. In every case the model only extracts or retrieves facts. Dates, identity, notice, entitlement, payroll codes and all money figures are deterministic code.

## What was verified, and how

- **Reference results.** The golden tests compare all 52 absence decisions with expected identities, dates, payroll codes and dispositions. They also check each building’s KPIs and the receivables buckets against reference values.
- **Money against the client's own documents.** The billable-amount formula reproduces the client's coverage invoice amounts to the cent. Building revenue and labor cost tie to the invoice-register totals and the GL entity totals.
- **Payroll behaviour on the local client service.** API checks observed a duplicate being accepted and a submission surviving a 503 response. The writer looks up a submission before retrying. Repeat-run checks on the supplied service verified the receipt IDs and counted POST attempts.
- **One-command startup from a fresh clone.** `docker compose up --build` produced all output files and served the interface.
- **The interface, checked in a browser on real data.** Clicking a figure opens its source records. The building view showed people on vacation as "no punch"; that was a bug, and it was found and fixed this way.

## Live provider validation

Codex ran the application against the supplied sample with an empty extraction cache, a fresh Postgres database and an empty instance of the assessment payroll service. The pipeline made 75 live Anthropic extraction calls. All 52 decisions matched the reference by source, employee, date, code and disposition. Payroll confirmed 50 eight-hour submissions as POSTED, with matching IDs and zero duplicates. Two absences stayed in review. A second run reused the extraction cache and sent zero model requests and zero payroll submissions. The building KPI and AR aging CSVs and all 31 backup notes matched the reference outputs.

The chatbot identified the largest filled coverage shift awaiting an invoice as P-1020-040 at $558.84. The coverage record confirmed the amount and the cited dispatch record opened successfully. Asked for the outdoor temperature at that building at a specific time, the chatbot reported that the records could not answer.

## Interface design

Codex implemented the React and TypeScript redesign, including building comparisons, review categories and keyboard navigation for source records. An earlier design used an ImageGen architectural illustration. The current workspace gives that space to the data. Its building view uses recorded staffing gaps, a weekly roster and a portfolio directory. Browser checks used the local application API for KPIs, source records, staffing and the review queue. The redesign check used a simulated chatbot reply to exercise its citation control. Live provider validation is documented above.

Codex also redesigned the billing, payroll, review, data quality and question workflows. A browser test reproduced a building selector that used translated option text as its record identifier. The regression check rewrites the displayed labels and verifies the canonical route, building selection and shift data for every site.

Codex implemented the current portfolio scorecard, attendance investigation, billing reconciliation, review workspace, evidence explorer, and workspace search. Design references included [Stripe Dashboard search](https://docs.stripe.com/dashboard/search) and [Linear Triage](https://linear.app/docs/triage). Browser checks exercised the local API, including the path from an unbilled shift to its dispatch record. The assistant rendering checks used a controlled reply. The review workflow checks used fixture cases for actions that would otherwise change payroll.

## Recording preflight on December 1, 2026

Codex tested the assistant from the browser served by Docker Compose. The production chat endpoint made a new Anthropic request, ran four read-only queries and returned dispatch posting P-1020-040 at Corlett Building for $558.84. The citation opened the matching source record. The payroll pipeline reused 75 cached model extractions from the earlier live run. After a confirmed reset to zero in the local assessment payroll, it ran in live mode. All 50 posted receipts matched the payroll simulator by ID, employee, date and code. Two cases remained held for review.

The evidence panel reconciled Corlett’s two outstanding shifts to $858.66 and linked each charge to its dispatch record and effective contract terms. The wage variance check opened the approved October 19 transfer and the two departments’ weekly ledger entries. Those entries establish a departmental difference. Confirming which employee’s wages remained in a department would require employee-level payroll allocations.

Codex implemented the month-close follow-ups, execution history and audit packages, the two rate drilldowns, KPI methodology, contextual questions, printable client notes and read-only notice previews. Codex produced a private screen recording of the local system with locally synthesized English narration. The narration is not Felipe's voice. Browser checks for citation formatting use a controlled answer and database records. Live provider checks are identified separately above.

Codex added the floating screen assistant, visible KPI information controls and preservation of the client's full KPI definitions. Browser checks used controlled replies for open-ended questions so they could assert the context of each request and reproduce retry behaviour. The guided billing and payroll questions use local, read-only records and were checked against the running application.

For release verification, Codex used a clean checkout, a fresh database, and a separate instance of the three client simulators. The model key was disabled and 75 previously collected extractions were reused. Starting with an empty payroll, the first live run produced 50 distinct posted receipts and held two cases. A second run started from the browser matched those 50 receipts with zero POST attempts. Codex checked employee, date, code and final status against the payroll API and verified the hashes of all 41 files listed in the audit manifest. The backend suite passed 345 tests. Browser checks also exercised the KPI denominators, case links, month-close tasks, source citations, note export and notice simulation.

The walkthrough labels its chat answer as an earlier verified recording. The attempt made during recording did not display the expected citation within 150 seconds. A subsequent external request was blocked by automatic approval review and was not sent.

Codex reproduced and corrected review, finance, spreadsheet and case-navigation defects found in a pre-submission audit. Regression tests use isolated PostgreSQL databases and synthetic inputs, including two issuers with the same invoice number and a workbook containing formulas with and without saved results. Open-ended chat tests inject a model response while executing the SQL and checking monetary values against PostgreSQL. The tests cover an incorrect amount accompanied by a valid invoice citation. The browser review tests intercept decisions locally.

In a subsequent check, the chat accepted an incorrect absence reason alongside a valid citation. Codex changed the response format so the model selects fields from retrieved rows and the server renders each verified value and its sources. Tests use PostgreSQL and a local model transport to exercise the SDK exchange, the question endpoint and its source link. The README includes the snapshot export required to run the golden suite from a new checkout.
