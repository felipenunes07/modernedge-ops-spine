## Standing decisions

These hold for any dataset with this structure. Each names the conflict or ambiguity, the call, and why.

### Identity and buildings
- **Building names.** Every output uses the Schedule B name. Other sources spell buildings with abbreviations, numerals and partial names; they are matched to it by token sets after expanding abbreviations. An alias that fits two buildings (a shared first word) is not matched. Why: the KPI definitions require the Schedule B name, and a wrong match silently moves money between buildings.
- **HR location codes** carry no building name in the roster. Each code is mapped by weighted evidence: the code with a name in a Personnel Action Form, the labor budget's building for the code's employees, and where those employees punch. A split vote is reported. Why: no single source is complete, and the budget is stale.
- **Departments.** A building's ledger department comes from the finance site map, and from the HR roster when the site map has no entry. The GL identifies the department. When several buildings share it, its lines stay at department level. Labor cost and gross margin stay blank for those buildings until an allocation is available. The portfolio includes the GL cost once.
- **Employees across systems.** HR id is the anchor. Payroll ids, badge numbers and dispatch `hr_employee_no` are accepted only when the name agrees; otherwise the record is matched by a unique full name or flagged. Why: login records are typed by hand and HR numbers on them can be wrong.
- **Home building over time.** The roster's home location, overridden by a Personnel Action Form only when all three approvals are signed, from its effective date. Before that date the form's "From" building applies. A form missing an approval has no effect, even if the chat says the move happened. Why: KPI definitions, "Home building".

### Call-outs

- **Model availability.** A missing key for an uncached input or a provider failure after the SDK's retries does not stop the run. Later uncached reads in that run fail at once instead of waiting out the retries again, and cached reads still work. The forms, amendments and messages it could not read become exception rows. Every absence is held and nothing is written to payroll that run, because sick and clinic balances and PAF roster changes depend on records that were not read. KPIs, AR aging, backup notes, exceptions and the decisions log are still published, so an outage costs the call-out figures, not the whole month. A single message declined by the model or still invalid after retries is not an outage: it stays in review with its original source reference and the others are written.
- **The model extracts, code decides.** The model reads each message (Spanish, Albanian, Serbian, voicemail transcripts) into a validated schema: who, which days as `TODAY`/`TOMORROW`/weekday/date, absence type, building, shift, any contact time the message states. Dates, identity, notice, entitlement and codes are deterministic code. Why: the brief requires deterministic rules, and the model must not invent a date.
- **When notice was received.** A phone call: the time reception logged it. A voicemail: the phone system's `VM Received` timestamp, not the next-morning transcription time. A manager's chat message: the time the manager says the worker texted them, when stated, because notice to an area manager counts under 14.2. A caller's own claim about the time is not evidence, except as a second reading for a voicemail with no phone-system timestamp; if the two readings give different codes, the absence is held for review.
- **"Tomorrow" after midnight.** A voicemail left between midnight and 5 a.m. saying "tomorrow" is ambiguous (to the caller it is still the evening before). The dispatch call-out posting for that employee decides between the two nights; with no posting it is held.
- **"On Monday" said on a Monday** means the following Monday.
- **Ambiguous names.** A partial name is accepted when only one employee carries it, or only one at the stated building. Two employees with the same name and shift and no stated building are told apart only by a dispatch call-out posting for one of them on that date; otherwise the absence is held.
- **Contact time after the message.** A chat message that says the worker made contact at a time later than the message itself is held, rather than guessing the day.
- **Unknown hire date.** Eligibility for paid leave cannot be checked, so that employee's absences are held.
- **Duplicates.** One absence per employee per date, whichever channel and however many reports. The earliest report is kept, because notice runs from the first time the employer heard. A confirmation call that names no day is merged into that employee's earlier report.
- **Not absences.** Running late, payroll questions and building chatter are excluded and listed. Planned vacation is not a call-out.
- **Jury duty before the summons is shown.** 14.6 pays jury service "on presentation of the summons"; callers say the paperwork will follow. The coding guide's JRY row has no summons condition and payroll is the system of record for the code, so JRY is written and the note says the summons is to be presented. Holding every jury absence until paperwork arrives would leave paid absences out of payroll.
- **Someone calling for another person.** The absent worker is who the message is about. On the reception log the caller column can complete a partial name only when it is the same person; a caller reporting for someone else never becomes the absentee, and the note records who called.
- **Call-outs nobody logged.** A dispatch CALLOUT posting with no matching call-out in the log or chat is an absence with no reason and no notice time, so nothing can be coded. It is listed in exceptions for a person to follow up, never written with a guessed code.
- **Multi-day messages** ("out tonight and Friday") are one absence per missed shift.

### Payroll codes (Article 14 and the coding guide)
- Order is eligibility, then notice, then balance, as the guide states. So an eligible employee with no sick days left who also called late is `LTN`, not `SKU`.
- **Eligibility.** Bargaining unit means union member and not a temp. Paid sick leave also needs 90 calendar days from hire on the absence date. The clinic day needs bargaining unit only (14.4 has no probation).
- **Balances** are consumed in date order. A late-notice (`LTN`) absence does not consume a sick day. A held absence never consumes one, so the codes written do not depend on a decision still pending.
- **Clinic day already used:** `PER` (unpaid personal), as the guide codes a clinic visit without a clinic day.
- **Bereavement** beyond three days is held for a person to code.
- **Exactly 4 hours** before the shift is enough notice ("at least four hours").
- Night shifts start at 16:00 and belong to the date they start.
- Absences for employees who are not `ACTIVE` in payroll are held: payroll would reject them.

### Writing to payroll

- **Existing absences.** An external payroll entry must match the employee, date, code and eight-hour shift. A partial shift needs review even when the code matches. The same check applies after an uncertain POST result.
- Payroll has no idempotency key and accepts duplicates, and a 503 can still create the submission (observed on the running service). Every submission carries a key in its note. After any non-202 response the writer looks the employee and date up before posting again. A final reconciliation leaves exactly one live submission per absence and voids any other submission of ours. A re-run finds its earlier submissions and writes nothing new; a corrected code voids the old one and writes the new one.
- `final_status` is read back from payroll after processing, not assumed.
- `PAYROLL_MODE=dry-run` writes nothing and records what it would have written.

### Output formats the README leaves open
- **`source_ref` for the reception log** is the spreadsheet row number as Excel shows it (the header is row 1, the first call row 2), so a reader can open the file and go to that row.
- **`source_ref` for the chat** is the message timestamp normalised to `YYYY-MM-DD HH:MM:SS` (the export writes `[MM/DD/YY, H:MM:SS AM]`, which sorts and parses badly).
- **`code` on a held row** is the code the rules would give, so the reviewer starts from it; `decision`, `submission_id` and `final_status` show it was not written.

### Attendance and entities
- **Punches nobody was rostered for** (after termination, before hire, at a building that is neither home nor a covered posting) are listed in exceptions and shown in the building view as "unexpected punch". They do not change scheduled shifts, which the KPI definition bases on employment and home building.
- **Clients** are one record each: the agreement's client, the legal entity that signed it (matched to the ERP's entities), and every ERP customer record it is invoiced as. An invoiced customer missing from the customer master, inactive, billed by a different entity, or a client with a second customer record never invoiced, is listed.
- **Departments** are one record each: ledger code, building, the entities whose GL carries it, and its GL total.

### Review queue and the building view
- **Review decisions persist.** A reviewer's approve or reject is stored apart from the run's tables and re-applied by every later run, so an approved absence stays written (adopted from payroll, never posted twice) and a rejected one stays held with the reviewer's note.
- **A reviewer can choose a different code than the rules propose** only with a note saying why; the note goes to payroll and the audit log. Held absences exist precisely where the rules cannot decide (an unverifiable voicemail time, a payroll record not yet active), so a person must be able to choose.
- **Call-outs known only to dispatch** are listed in exceptions and the review queue, not in `payroll_submissions.csv`, whose `source` the README limits to the reception log and the chat.
- **"Live" building view** means the view as of the latest run, which reads every source fresh. Re-running from the interface is not offered because a run writes to payroll; running `docker compose up` again refreshes it and converges without duplicate writes.

### Time and dates (edge cases)
- **Holidays.** The agreements staff posts Monday to Friday "excluding holidays observed by the Building", but no source lists those holidays. Scheduled shifts follow kpi_definitions.md (every weekday); an absence on a weekday is coded like any other. Why: inventing a holiday calendar would change the KPI and payroll without evidence; a client's holiday list, once given, belongs in the building record.
- **Which day a message means.** "Today", "tonight" and "tomorrow" are the speaker's words: the caller's for a call or voicemail (from the voicemail stamp), the manager's in the chat (from the message time). A weekday named on that same weekday is today, and is held unless a dispatch posting confirms it; "I missed Monday" is the past Monday; "yesterday" exists. A contact time stated in the chat can carry its own day ("texted me yesterday at 06:30").
- **Voicemail stamps.** A stamp later than the transcription is impossible and is treated like a missing stamp. A stamp without a year is the latest such moment before the transcription (a few minutes of phone-clock skew are not a year). A missing stamp is bounded by the last time reception closed (17:30 the previous working day); the absence is held when that window changes the day or the code.
- **The shift.** The roster's shift decides the start time. When the message names the other shift, the absence is held: notice depends on which shift was missed.
- **Time zones.** Punches exported with a UTC offset are read on the wall clock of the building they were made at (its dispatch time zone); punches exported as local time are already on it. Daylight saving cannot move a 4-hour notice window, because shifts run Monday to Friday and clocks change at 02:00 on Sunday.
- **Wage rates by date.** The CBA says a rate takes effect on the first day of the first full payroll week on or after the date shown; payroll weeks run Monday to Sunday, as the GL's weeks do. Each shift is costed at the rate in force on its date.
- **Period.** PERIOD may be set in any common spelling; otherwise it is the month most punches fall in (a tie goes to the later month), then the call log's month.

### Balances and holds
- **A held absence never consumes a balance, and never lets a later one consume it first.** When an earlier sick or clinic absence of the same employee is held, a later one whose code depends on the balance is held too, so approving the earlier one can never pay more days than the balance.
- **A code payroll does not accept** is held at coding time, before it could consume anything.
- **Floaters and temps** have no roster schedule; their absence is held unless dispatch shows them assigned that day or a call-out posting for them.

### Payroll submissions
- **The key in the note is a 15-character hash** of source, ref, date and employee. The payroll service keeps only the first 40 characters of a note (observed), and two chat messages can share a timestamp; a longer key was cut and two absences could share one.
- **Review decisions** are keyed by source, ref, date and employee for the same reason, plus a fingerprint of the message text. The database outlives a dataset, and a second dataset can reuse row 31, the same date and the same employee ID for a different call; without the text, a rejection taken on the first would silently hold the second. Decisions recorded before the fingerprint existed are not applied. A rejected absence is not counted as a call-out.

### Documents worded differently
- **Contracts.** The parser reads the template; a Schedule B it cannot read is read by the model, and every row the model supplies is listed in exceptions to verify against the PDF. Every amendment is read by both: the parser's post changes win, the model's pricing changes are applied by effective date, and anything else is listed for a person. Amendments apply in effective-date order.
- **ERP reports.** Headers are matched by name ignoring case, spaces, quotes and a byte-order mark; service periods are normalised to YYYY-MM and an unrecognised one is flagged; GL rows that look like data but cannot be read are listed; subtotal rows are not counted. Debit memos are owed by a due date like invoices; a payment printed positive is still cash received.

### Coverage, billing and finance
- **Assignment.** The covering worker is the last `ASSIGNED` not followed by `UNASSIGNED`. A `FILLED` posting with nobody assigned is flagged.
- **Base rate of the covering employee** is their own classification's rate: CBA 2026 for bargaining unit, the rate card for non-union and temps. Why: the KPI definitions say base rate and burden belong to the covering employee, and the client's own coverage invoices reproduce to the cent with that rule. The CBA says floaters are paid at the covered post's class with a Cleaner floor; that conflicts with the KPI definition, which governs these figures.
- **Billable amount** is 8 h x base x 1.5 if overtime x (1 + burden) x (1 + markup), rounded to the cent per shift. The markup in force on the shift date applies.
- **Already invoiced.** Match the dispatch ID printed on the invoice, including IDs with a different prefix. If a line omits the ID, compare the building, date, shift, replacement name and amount. The invoice key is the combination of issuing entity, invoice number and line. Merge the two register extracts on this key, then use service period for revenue. A late invoice can both explain a covered shift and contribute to the original month's revenue.
- **Unpriced coverage.** A filled shift with a missing contractual markup or unknown fill type still counts toward coverage. Its charge stays pending. The building and portfolio totals stay pending wherever they would include that unknown charge. An explicit contractual markup of zero is a valid input.
- **Backup notes** are written for every filled coverage shift at a building whose agreement makes coverage billable, billed or not, in the template its Exhibit C requires: full names and time on site, or no names. The absent employee's name and the reason are never written.
- **Revenue** is every invoice line with service period in the month, both legal entities, any invoice date, credits included. **Labor cost** is every GL labor line of the building's department, both entities.
- **AR aging** is as of the last day of the period across both entities. An invoice is open at its amount less the payments applied to it. A credit memo is open at its own amount, aged from its document date. Documents dated after the as-of date are excluded.
- **The labor budget** is not a source of truth (prior-year rates, a temp listed as permanent). It is used only as weak evidence for location codes, and its disagreements are listed.
- **Excel formula cells.** Use the numeric result saved in the workbook. Record the cell address if the result is unavailable and retain the remaining fields and rows for reconciliation.

## Review and answer verification

- A review applies to the version displayed when the queue was opened. Publishing another run invalidates an open form. Decisions on the same employee's paid leave are serialized. Written commitments reserve the balance before additional absences are coded. An unknown opening entitlement holds a decision that depends on it.
- A human rejection persists across reruns for the same source, date and employee. The scored payroll CSV uses `held_for_review` with the rejection reason. The application records the rejection separately from cases awaiting a decision.
- In open-ended chat, the model selects a field and its value from a numbered result retrieved for the question. The server rereads the source or business record, checks that field and renders the answer with its citations. A sum must reproduce from the contributing records. An official KPI must match its building and sources. If any selected fact cannot be verified, the assistant withholds the entire answer.

## Model reading

- **How the model's reading was measured without an API key.** `scripts/blind_read/capture_requests.py` runs the pipeline through the production reader and saves every request it would send (system prompt, message text or scanned form, JSON schema): 70 messages, 4 forms, 1 amendment. Three separate Claude Opus 5.5 agents (the production model) answered them blind, seeing only each request, never the golden extractions or the code. `scripts/blind_read/compare.py` runs the whole pipeline on those answers. Result: all 52 absence decisions (employee, code, written or held) and every KPI match the hand-built golden run; a deliberately altered answer shows up as a difference, so the match is not vacuous. The answers are kept in `tests/blind_read/` and `tests/test_blind_read.py` replays them. A second round reworded all 70 messages with the same facts (slang, typos, abbreviations; Serbian, Polish, Spanish, Portuguese, Albanian), written by another agent, then read blind again: the same 52 decisions and KPIs (`tests/blind_read_rewritten/`). A third round rewrote only the time wording (tonite, this eve, tmrw, mañana, nesër, sutra, Fri, martes, 7pm, 11ish in the a.m., PM shift, turno de noche): again the same 52 decisions and KPIs (`tests/blind_read_time/`). A subsequent empty-cache run exercised the provider's structured output on the sample. Its 52 decisions matched the reference. A second empty-cache run made 75 calls in 203 seconds. All 52 decisions and every KPI matched again; the only differences were the model's wording of two "not an absence" summaries in exceptions.csv. The live checks are recorded in AI_USE.md.

## Unseen data

- **How the pipeline was run on data it had never seen.** `scripts/new_world/gen.py` rebuilds the sample as another world: the year 2037, whose calendar matches 2026 (same weekdays, the same DST change on November 1, the same holidays). Every person, building, company, ID, site code and file name is renamed, using names of the same length because the GL report is fixed width. The roster is written with `;` and day-first dates, the punch columns are reordered, the contract PDFs are rewritten, and the API snapshot is renamed the same way. No business fact changes, so the right answer is the golden run renamed. `tests/test_new_world.py` checks that the 52 decisions, the KPIs and the 32 exception rows come out identical. A control world rewrites every file with no renaming, which proves the generator, PDFs included, changes nothing. If the roster reader is forced back to commas, the new world fails while the control still passes.
- **The same world, end to end over HTTP.** `fakeapis.py` serves the three client systems from their API.md files, with expiring tokens, pagination, one 429, one 503 and one failed GL job. `prefill.py` writes into the production LLM cache what a correct reader answers. `python -m app run`, given no PERIOD, then derived 2037-10 on its own, made 0 model calls (the cache key is stable across runs) and wrote 50 absences. A second run left payroll at 50, with no duplicates. `cmpout.py` found the KPI, AR aging and backup-note files identical to the golden run renamed. With no key the run stops before payroll and publication, with a clear message. With a wrong key it stops at the first 401 and exits with code 1.

## Investigating the operating figures

- **Rate denominators.** The portfolio divides summed numerators by summed denominators across the selected buildings. Rates are never averaged. A zero denominator is identified in the evidence view. Dispatch source records distinguish cancelled postings from eligible open shifts.
- **Follow-up and source truth.** Completing a billing or master-data follow-up records the operator's action for this period. The underlying amount stays outstanding until the upstream system supplies the corresponding record. Payroll holds can only be resolved in the review workflow.
- **Rule previews.** The notice comparison replays the same Article 14 function at four hours and one minute below, holding the employee's earlier settled absences and eligibility fixed. Its result is explanatory. It never changes an actual absence, a balance or a payroll receipt.

- The executive scorecard opens the selected building from its name and the supporting source records from its figures. The ledger shows invoice revenue and labor expense on a common scale. For departments shared by several sites, the portfolio uses the ledger total and leaves unallocated site margins pending.
- Coverage billing keeps the contract calculation, matched invoice amount and unmatched postings distinct. The default register opens on unbilled shifts when present. A missing invoice amount is displayed as unavailable.
- Payroll status comes from the recorded decision and submission response. A simulated write, a request awaiting a receipt and a posted absence have distinct labels. A human override needs an explanation. The current review case is checked again before a decision is sent.
- The search and evidence panels retain the caller's investigation context. Building filters and mobile navigation use canonical identifiers so browser translation of a label does not change the selected record.
