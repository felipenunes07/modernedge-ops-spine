# Note on AI tool use

> Draft for Felipe to review and rewrite in his own words before submitting. The brief asks what *you* verified yourself; only you can state that.

## Where AI tools were used

- **Coding assistant.** Claude Code (model Claude Opus 5.5) wrote most of the code, tests and documents in this repository, working from my instructions in one long session. The commit history shows the order of the work.
- **Independent reviews.** I had separate AI reviewers read the code against the package spec. One audit gave 20 findings. A two-axis review (spec and code standards) gave 21 more. Each finding was accepted, fixed with a failing-first test, or declined with a reason. The reasons are in the decisions log.
- **Codex.** Codex reviewed the backend against the brief, reproduced payroll, cost allocation and chatbot defects, implemented the fixes and added regression tests. It also exercised the missing-key startup path and the payroll retry path on isolated local services.
- **Inside the product.** At runtime the system calls Claude for three reading tasks:
  - reading call-out messages, many of them in Spanish, Albanian or Serbian;
  - reading the scanned Personnel Action Forms;
  - reading amendment clauses the parser does not recognise.

  It also powers the chatbot. In every case the model only extracts or retrieves facts. Dates, identity, notice, entitlement, payroll codes and all money figures are deterministic code.

## What was verified, and how

- **Expected results derived by hand from the sources.** I took the 52 absences from the reception log and the managers' chat, and the Article 14 rules, and worked out who was absent, on which date, with which code, and whether to write or hold. I also hand-counted the KPI figures per building and the AR buckets. The golden test compares the system's output with these values. A deliberate mutation of one expected value makes the test fail, which shows the test can detect a difference.
- **Money against the client's own documents.** The billable-amount formula reproduces the client's coverage invoice amounts to the cent. Building revenue and labor cost tie to the invoice-register totals and the GL entity totals.
- **Payroll behaviour on the real service.** I probed the payroll API by hand and found two things: it accepts duplicates, and a 503 can still create the submission. That finding drove the writer's design. The idempotency script ran repeatedly against the local payroll service. Every run ended with zero duplicates, and every second run sent no posts.
- **One-command startup from a fresh clone.** `docker compose up --build` produced all output files and served the interface.
- **The interface, checked in a browser on real data.** Clicking a figure opens its source records. The building view showed people on vacation as "no punch"; that was a bug, and it was found and fixed this way.

## Not verified at the time of writing

- **Model extraction of the real messages.** A fresh provider-backed run is still pending. Its decisions can be checked by comparing `output/payroll_submissions.csv` with `backend/tests/golden/expected_absences.csv`, mapping payroll IDs to HR IDs first.
- **Chatbot answers on the real data.** These need the API key too.
