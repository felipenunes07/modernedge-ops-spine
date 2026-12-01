"""Exercise the production navigation and financial evidence using the running API.

python frontend/tests/workspace_drilldowns.py http://localhost:3000 [--channel msedge]
Use a reporting period with at least one billable coverage posting and a building.
The script reads records and never posts a payroll decision or calls a model.
"""
import argparse
import re
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


def money(value):
    return f"${Decimal(str(value)):,.2f}"


def check(base, channel, screenshots=None):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel)
        page = browser.new_page(viewport={"width": 1440, "height": 960}, reduced_motion="reduce")
        page.set_default_timeout(8000)
        faults = []
        page.on("pageerror", lambda error: faults.append(str(error)))
        page.route("**/api/review/*", lambda route: route.abort() if route.request.method == "POST" else route.continue_())

        def get(path):
            response = page.request.get(base + "/api/" + path)
            assert response.ok, (path, response.status)
            return response.json()

        def snapshot(name):
            if screenshots:
                screenshots.mkdir(exist_ok=True, parents=True)
                page.screenshot(path=screenshots / (name + ".png"))

        rows = get("coverage")
        eligible = [row for row in rows if row["billable"] is not None]
        assert eligible, "This check needs a billable posting"
        target = max([row for row in eligible if not row["invoice_ref"]] or eligible,
                     key=lambda row: row["billable"])
        posting, building = target["posting_id"], target["building"]
        pending = [row for row in eligible if row["building"] == building and not row["invoice_ref"]]
        page.goto(base + "/#/billing")
        page.get_by_label("Billing building").select_option(value=building)
        expect(page.locator(".report-lead .lead-value")).to_have_text(money(sum(Decimal(str(r["billable"])) for r in pending)))
        page.get_by_label("Search coverage records").fill(posting)
        page.get_by_role("button", name="All shifts", exact=False).click()
        expect(page.locator(".task-register tbody tr")).to_have_count(1)
        page.get_by_role("button", name="note", exact=True).click()
        expect(page.get_by_role("dialog")).to_contain_text(money(target["billable"]))
        expect(page.get_by_role("dialog")).to_contain_text(target["invoice_ref"] or "Unbilled")
        snapshot("billing-detail")
        if target["calculation"]["computed"] is not None:
            expect(page.locator(".financial-calculation .financial-equation")).to_contain_text(money(target["calculation"]["computed"]))
        page.get_by_role("button", name="Service-date contract terms", exact=True).click()
        source_ids = page.locator(".source-toggle b.mono")
        expect(source_ids.filter(has_text=re.compile("^" + re.escape(building) + "$"))).to_be_visible()
        document = target["calculation"].get("document")
        if document:
            expect(source_ids.filter(has_text=re.compile("^" + re.escape(document) + "$"))).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog")).to_have_count(1)
        page.get_by_role("button", name="Dispatch posting", exact=False).click()
        page.get_by_label("Search source records").fill(posting)
        expect(page.locator(".source-toggle")).to_have_count(1)
        expect(page.locator(".source-toggle")).to_contain_text(posting)
        if page.locator(".source-toggle").get_attribute("aria-expanded") != "true":
            page.locator(".source-toggle").click()
        snapshot("source-evidence")
        page.keyboard.press("Escape")
        expect(page.locator(".source-explorer")).to_have_count(0)
        expect(page.locator("dialog[open]")).to_have_count(1)
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog")).to_have_count(0)

        page.keyboard.press("Control+k")
        page.get_by_label("Search pages and records").fill(posting)
        page.locator(".search-result").filter(has_text=posting).first.click()
        expect(page.locator(".source-toggle").filter(has_text=posting)).to_be_visible()
        page.keyboard.press("Escape")

        page.goto(base + "/#/quality")
        failed = [check for check in get("run")["ties"] if not check["ok"]]
        page.get_by_label("Outside tolerance only").check()
        expect(page.locator(".task-register tbody .text-action")).to_have_count(len(failed))
        if failed:
            page.locator(".task-register tbody .text-action").first.click()
            expect(page.get_by_role("dialog")).to_contain_text("Acceptance rule")
            page.keyboard.press("Escape")

        # Selected evidence must follow the active case, including after a browser reload.
        cases = sorted(get("absences"), key=lambda a: (a["date"] or "", a["id"]), reverse=True)
        page.goto(base + "/#/overview/journey")
        expect(page.get_by_role("heading", name="Portfolio overview")).to_be_visible()
        overview = page.get_by_role("region", name="Call-out overview")
        reported = overview.get_by_role("link", name="Reported absences", exact=False).locator("strong")
        expect(reported).to_have_text(str(len(cases)))
        if cases:
            for index, case in enumerate(cases[:2]):
                page.locator(".case-result").nth(index).click()
                expect(page.locator(".case-meta")).to_have_text("Case " + str(case["id"]))
                expect(page.locator(".case-ledger")).to_be_visible()
                expect(page.locator(".case-sheet h3")).to_have_text(case["employee_name"] or "Unidentified employee")
                # Optional source links must never move the value column, even for nested postings.
                starts = page.locator(".case-reading").evaluate_all(
                    "(cells) => cells.map(cell => cell.getBoundingClientRect().left)"
                )
                assert starts and max(starts) - min(starts) <= 1, starts
            page.get_by_label("Search call-outs").fill("no such case or building here")
            expect(page.get_by_role("heading", name="No matching call-outs")).to_be_visible()
            expect(reported).to_have_text(str(len(cases)))
        page.reload()
        expect(page.get_by_role("heading", name="Call-out investigation")).to_be_visible()

        # Exercise the answer renderer without sending business data to a model.
        page.route("**/api/chat", lambda route: route.fulfill(json={
            "answerable": True,
            "answer": "| Posting | Contract value |\n| --- | --- |\n| " + posting + " | " + money(target["billable"]) + " |",
            "citations": [{"source": "dispatch_posting", "ref": posting}],
            "queries": [], "rejected_citations": [],
        }))
        page.goto(base + "/#/ask")
        page.get_by_label("Question", exact=True).fill("Show the contract amount for " + posting)
        page.get_by_role("button", name="Ask", exact=True).click()
        expect(page.get_by_role("region", name="Answer table")).to_contain_text(money(target["billable"]))
        page.locator(".citation").filter(has_text=posting).click()
        expect(page.locator(".source-toggle").filter(has_text=posting)).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(0)

        page.set_viewport_size({"width": 390, "height": 844})
        selector = page.get_by_label("Open workspace page")
        for name in ("overview", "buildings", "absences", "review", "ask", "quality", "billing"):
            selector.select_option(value=name)
            expect(page.locator("main h1").first).to_be_visible()
            assert urlparse(page.url).fragment == "/" + name
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        assert not faults, faults
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    parser.add_argument("--channel")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    check(args.base_url.rstrip("/"), args.channel, args.screenshots)
    print("Passed billing scopes, nested evidence, keyboard search, reconciliation, assistant citations and mobile navigation.")
