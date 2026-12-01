"""Verify the assistant's two guided questions against stored data, through the production UI."""
import argparse
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def check(base, screenshots=None):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1440, "height": 920})
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        def verify_request(route):
            body = route.request.post_data_json
            if body.get("lookup") not in ("unbilled_postings", "payroll_receipts"):
                errors.append("Expected a local record lookup")
                route.abort()
            else:
                route.continue_()

        page.route("**/api/chat", verify_request)
        rows = page.request.get(base + "/api/coverage").json()
        priced = [r for r in rows if r["billable"] is not None and not r["invoice_ref"]]
        site = max(priced, key=lambda r: r["billable"])["building"]
        subset = [r for r in priced if r["building"] == site]
        total = f'${sum(Decimal(str(r["billable"])) for r in subset):,.2f}'

        def ask_suggestion():
            page.get_by_role("button", name="Ask about this screen").click()
            panel = page.get_by_role("region", name="Screen assistant")
            panel.locator(".screen-starter button").click()
            with page.expect_response(lambda r: urlsplit(r.url).path == "/api/chat") as response:
                panel.get_by_role("button", name="Send question").click()
            assert response.value.ok, response.value.status
            result = response.value.json()
            assert result.get("method") == "record_lookup" and result["answerable"]
            expect(panel.get_by_text("From the records", exact=True)).to_be_visible()
            return panel, result

        page.goto(base + "/#/billing")
        page.get_by_label("Billing building").select_option(site)
        page.get_by_role("navigation", name="Invoice status").get_by_role("button", name="Awaiting invoice").click()
        panel, result = ask_suggestion()
        assert total in result["answer"]
        expected = sorted(subset, key=lambda r: (-r["billable"], r["posting_id"]))[:15]
        assert {r["ref"] for r in result["citations"]} == {r["posting_id"] for r in expected}
        if screenshots:
            screenshots.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=screenshots/"assistant-billing.png")
        if len(subset) <= 15:
            panel.locator("p .answer-inline-source").filter(has_text=total).first.click()
            for row in subset:
                expect(page.locator(".source-toggle").filter(has_text=row["posting_id"])).to_be_visible()
            page.keyboard.press("Escape")

        history = page.request.get(base + "/api/runs").json()["runs"]
        recorded = next(r for r in history if r["status"]=="succeeded" and "confirmed_posted" in r["payroll"])
        page.goto(base + "/#/runs/payroll")
        page.reload()
        page.get_by_label("Execution", exact=True).select_option(recorded["id"])
        panel, result = ask_suggestion()
        assert result["citations"] == [{"source":"pipeline_run","ref":recorded["id"]}]
        receipt = str(recorded["payroll"]["confirmed_posted"]) + " posted receipts"
        panel.get_by_role("button",name=f"Inspect pipeline_run {recorded['id']} for {receipt}",exact=True).click()
        expect(page.locator(".source-toggle")).to_contain_text(recorded["id"])
        assert not errors, errors
        browser.close()
        print(f"Verified {len(subset)} unbilled postings ({total}) and execution {recorded['id']} through the assistant.")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base",nargs="?",default="http://localhost:3000")
    parser.add_argument("--screenshots",type=Path)
    args=parser.parse_args()
    check(args.base.rstrip("/"),args.screenshots)
