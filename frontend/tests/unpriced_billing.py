"""Exercise missing contract pricing throughout the built UI with in-memory local API fixtures."""
import argparse
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def check(base, channel):
    origin = urlsplit(base)
    if origin.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Use a local assessment app")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel)
        page = browser.new_page(viewport={"width": 1320, "height": 900})
        kpis = page.request.get(base + "/api/kpis").json()
        rows = page.request.get(base + "/api/coverage").json()
        chosen = next(row for row in rows if row["billable"] is not None and row["building"] and row["status"] == "FILLED")
        site = chosen["building"]
        chosen.update(billable=None, fill_type=None, invoice_ref=None, invoiced_amount=None, backup_note=None,
                      coverage_billable=True, calculation={})
        building = next(b for b in kpis["buildings"] if b["building"] == site)
        building["figures"].update(revenue="0.00", unbilled_coverage_count=1, unbilled_coverage_dollars="")
        posting_ref = [{"source":"dispatch_posting","ref":chosen["posting_id"]}]
        building["refs"].update(unbilled_coverage_count=posting_ref, unbilled_coverage_dollars=posting_ref, revenue=[])
        kpis["buildings"] = [building]
        faults = []
        page.on("pageerror", lambda e: faults.append(str(e)))

        def local(route):
            req = route.request
            url = urlsplit(req.url)
            if url.netloc != origin.netloc:
                route.abort()
            elif req.method == "GET" and url.path == "/api/coverage":
                route.fulfill(json=[chosen])
            elif req.method == "GET" and url.path == "/api/kpis":
                route.fulfill(json=kpis)
            elif req.method == "GET" or (req.method == "POST" and url.path == "/api/sources/batch"):
                route.continue_()
            else:
                faults.append(req.method + " " + url.path)
                route.abort()

        page.route("**/*", local)
        page.goto(base + "/#/overview")
        revenue = page.get_by_title("View sources for Revenue")
        balance = page.get_by_title("View sources for Unbilled coverage")
        expect(revenue).to_contain_text("$0")
        expect(balance).to_contain_text("Pending pricing")
        balance.click()
        expect(page.locator(".financial-lead strong")).to_have_text("Unavailable")
        expect(page.locator(".financial-proof")).to_contain_text("complete reconciliation is unavailable")
        page.keyboard.press("Escape")
        page.goto(base + "/#/billing")
        page.get_by_label("Billing building").select_option(site)
        expect(page.locator(".report-lead .lead-value")).to_have_text("Pending pricing")
        expect(page.get_by_role("button", name="Awaiting invoice 1")).to_be_visible()
        posting = page.get_by_role("row").filter(has_text=chosen["posting_id"])
        expect(posting).to_contain_text("Unavailable")
        expect(posting).to_contain_text("Fill type unknown")
        posting.get_by_role("button", name="note").click()
        expect(page.get_by_role("dialog")).to_contain_text("The stored inputs are incomplete")
        expect(page.get_by_role("dialog").get_by_role("link", name="Print / export note")).to_have_count(0)
        assert not faults, faults
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:3000")
    parser.add_argument("--channel", default="msedge")
    args = parser.parse_args()
    check(args.base.rstrip("/"), args.channel)
    print("Passed actual zero revenue, unpriced portfolio and building totals, outstanding posting and incomplete detail.")
