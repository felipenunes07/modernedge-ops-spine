# How I used AI

## What I checked personally

I reviewed the running interface from the perspective of someone investigating a building or a payroll decision. I reported that the building selector did not change the view, that I could not find the executive overview, and that the KPI explanations were hard to see. In the absence register, the receipt column left so much empty space that it was difficult to follow a row across to its evidence. I asked for those problems to be fixed.

## Where I used the tools

I used Claude Code to write much of the initial pipeline, tests and documentation. I used Codex to review and change the backend and React interface, reproduce defects, run the checks below and help edit this note. Examples include fixing how the chatbot ties a claim to a retrieved field and how a payroll retry handles an accepted submission after a 503. The commit history records those changes.

The application also uses Claude at runtime. It reads attendance messages, scanned personnel forms and agreement clauses that the parser cannot interpret. It can query the reporting data for the chatbot. Python resolves identities and dates, applies Article 14, calculates charges and controls payroll writes.

## Checks I asked the tools to run

- **A payroll decision from the original report.** Codex checked two reception records against Article 14 and the published payroll CSV. Row 2 reported a sick child and was posted as family emergency (FEM). In row 7, the voicemail arrived at 04:34 for a 07:00 shift. The eligible worker gave 2 hours 26 minutes of notice and was posted as late notice (LTN).
- **A financial figure from the source records.** Codex followed Corlett Building's two unbilled shifts through dispatch, the covering workers' roster classifications and the contract rates. The overtime supervisor shift came to $558.84 and the standard porter shift to $299.82. Their $858.66 total matched the two backup notes, the building KPI CSV and the figure displayed in Coverage billing.
- **Live and repeat runs.** In an earlier clean run, the pipeline made 75 live Anthropic extraction calls. The client payroll API confirmed 50 distinct submissions and two cases stayed in review. A repeat run reused the extractions and made no new payroll submissions. Codex also tested a free-form chatbot answer and its source link with the provider. Automated regression tests use recorded or controlled model responses so these checks can run offline.
- **What the fixtures establish.** The 52 sample decisions were checked against a reference prepared for this project. The renamed 2037 dataset keeps the business facts the same. Separate tests use invented source records and hand-calculated outcomes to change the portfolio structure, contract terms and financial transactions. ModernEdge holds the second assessment dataset.
- **New language check.** I asked for a fresh extraction of two invented French attendance messages. The local credential returned HTTP 401 on the first request, before the model read either example. The README includes the command to repeat this check with a working key.

## Walkthrough

I used Fish Audio to generate the English narration from a clone of my own voice. Codex helped edit the audio and add captions in English and Brazilian Portuguese. The chat segment is labelled as an earlier verified interaction. During recording, the new request did not display a citation within the recording window.
