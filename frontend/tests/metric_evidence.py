"""Exercise KPI definitions, two operational rates, source drilldowns and contextual chat.
Run against a populated service month, using only GET, source lookup and a mocked chat
answer. --api can point to a separate read-only API while testing a local frontend.
"""
import argparse
import json
import re
from collections import Counter
from decimal import Decimal
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright


def check(base, api, channel):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=channel, headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        api = api.rstrip("/")
        def dataset(path):
            response = page.request.get(api + path)
            assert response.ok, response.status
            return response.json()
        buildings = dataset("/api/kpis")["buildings"]
        coverage = dataset("/api/coverage")
        catalog = dataset("/api/definitions")
        period = dataset("/api/run")["period"]
        messages = []
        page.on("pageerror", lambda error: messages.append(str(error)))
        def forward(route):
            req = route.request
            location = urlsplit(req.url)
            assert req.method == "GET" or (req.method == "POST" and location.path == "/api/sources/batch"), (req.method, location.path)
            url = api + location.path + ("?" + location.query if location.query else "")
            route.fulfill(response=route.fetch(url=url))
        page.route("**/api/**", forward)

        def close():
            page.keyboard.press("Escape")
        def guide(metric):
            guide_element = page.get_by_role("region", name="Metric methodology")
            definition = catalog["metrics"][metric]
            expect(guide_element).to_contain_text(definition["formula"])
            expect(guide_element).to_contain_text(definition["basis"])
            expect(guide_element.get_by_role("link", name=re.compile("Decision log"))).to_have_attribute("href", definition["decision_url"])
            if definition["official"]:
                official = guide_element.locator(".official-definition")
                body = definition["definition"]
                for formula in re.findall(r"```[^\n]*\n(.*?)\n```", body, re.DOTALL):
                    expect(official.locator("pre").filter(has_text=formula)).to_be_visible()
                if metric == "unbilled_coverage_dollars":
                    expect(official.locator("p").last).to_have_text(body.split("\n\n")[-1])
                if metric == "ar_aging" and "|" in body:
                    bands = [line for line in body.splitlines() if line.startswith("|")][2:]
                    rows = official.locator("tbody tr")
                    expect(rows).to_have_count(len(bands))
                    for i, band in enumerate(bands):
                        cells = [cell.strip().strip("`") for cell in band.strip("|").split("|")]
                        expect(rows.nth(i).get_by_role("cell")).to_have_text(cells)
        def ratio(rows, top, bottom):
            a = sum(b["figures"][top] for b in rows)
            b = sum(b["figures"][bottom] for b in rows)
            expect(page.locator(".op-formula strong")).to_have_text(f"{a / b * 100:.1f}%")
            expect(page.locator(".op-formula span")).to_contain_text(f"{a:,}")
            expect(page.locator(".op-formula span")).to_contain_text(f"{b:,}")
            return a, b

        page.goto(base + "/#/overview")
        page.get_by_title("View sources for Call-out rate").click()
        guide("callout_rate")
        top, _ = ratio(buildings, "callout_shifts", "scheduled_shifts")
        expect(page.locator(".op-count")).to_contain_text(f"{top:,} counted shifts")
        page.get_by_role("button", name=re.compile("^Original report ")).first.click()
        expect(page.locator("dialog[open]")).to_have_count(2)
        expect(page.locator(".source-toggle").first).to_be_visible()
        close()
        case = page.get_by_role("button", name=re.compile(r"^Case \d+$")).first
        case.click()
        expect(page.locator("dialog[open]")).to_have_count(2)
        close()
        # When one message covers more than one case, preserve each link and its shared source.
        matched = Counter((a["building"],a["source"],a["source_ref"]) for a in dataset("/api/absences"))
        repeated = 0
        for b in buildings:
            reports = Counter((r["source"],r["ref"]) for r in b["refs"]["callout_shifts"])
            for (source,ref),count in reports.items():
                cases = matched[b["building"],source,ref]
                repeated += cases > 0 and (count != 1 or cases != 1)
        ambiguous = page.locator("details.op-case-list")
        expect(ambiguous).to_have_count(repeated)
        if repeated:
            group = ambiguous.first
            group.locator("summary").click()
            group.get_by_role("button").first.click()
            expect(page.locator("dialog[open]")).to_have_count(2)
            close()
        page.get_by_role("button", name="Scheduled shifts", exact=True).click()
        roster = next(b for b in buildings if b["refs"]["scheduled_shifts"])
        page.get_by_label("Building", exact=True).select_option(roster["building"])
        expect(page.locator(".op-rosters")).to_contain_text(f'{roster["figures"]["scheduled_shifts"]:,} scheduled shifts')
        page.locator(".op-roster-row button").click()
        expect(page.locator(".source-status")).to_contain_text(str(len(roster["refs"]["scheduled_shifts"])))
        close()
        close()

        page.get_by_role("button", name=re.compile("^Dispatch fill rate")).click()
        ratio(buildings,"filled_postings","postings")
        close()
        page.goto(base + "/#/overview/kpis")
        page.get_by_role("button", name="All metrics", exact=True).click()
        site = next(b for b in buildings if b["refs"]["revenue"] and b["refs"]["fill_rate"])
        row = page.get_by_role("row").filter(has=page.get_by_role("button",name=re.compile("^" + re.escape(site["building"]))))
        labels = {"Contracted":"contracted_headcount","Active staff":"active_headcount","Staffing gap":"headcount_variance",
            "Scheduled":"scheduled_shifts","Call-outs":"callout_shifts","Call-out rate":"callout_rate","Dispatch fill":"fill_rate",
            "OT hours":"overtime_hours","OT wages":"overtime_dollars","Revenue":"revenue","Labor cost":"labor_cost",
            "Gross profit":"gross_margin","Margin":"gross_margin_pct","Unbilled shifts":"unbilled_coverage_count",
            "Unbilled value":"unbilled_coverage_dollars"}
        for label,metric in labels.items():
            row.get_by_role("button",name=re.compile("^" + re.escape(site["building"] + ", " + label + ","))).click()
            guide(metric)
            if metric == "fill_rate":
                ratio([site], "filled_postings", "postings")
                page.get_by_label("Building", exact=True).select_option("")
                filled, eligible = ratio(buildings,"filled_postings","postings")
                expect(page.locator(".op-count")).to_contain_text(f"{eligible} postings")
                page.get_by_role("button",name=f"Filled {filled}",exact=True).click()
                expect(page.locator(".op-count")).to_contain_text(f"{filled} postings")
                vacation = [p for p in coverage if p["status"] == "FILLED" and p["reason"] == "VACATION" and
                    any(p["posting_id"] in [ref["ref"] for ref in b["refs"]["fill_rate"]] for b in buildings)]
                if vacation:
                    page.get_by_label("Reason",exact=True).select_option("VACATION")
                    expect(page.locator(".op-records li")).to_have_count(len(vacation))
                    page.get_by_label("Search postings").fill(vacation[0]["posting_id"])
                    page.get_by_role("button",name="Open dispatch posting "+vacation[0]["posting_id"]).click()
                    expect(page.locator(".source-toggle")).to_contain_text(vacation[0]["posting_id"])
                    close()
                    page.get_by_label("Search postings").fill("")
                    page.get_by_label("Reason",exact=True).select_option("")
                page.get_by_role("button",name=f"Unfilled {eligible-filled}",exact=True).click()
                expect(page.locator(".op-records li")).to_have_count(eligible-filled)
                cancelled = [p for p in coverage if p["status"] == "CANCELLED" and p["date"].startswith(period) and p["building"] in {b["building"] for b in buildings}]
                page.get_by_role("button",name=f"Cancelled {len(cancelled)}",exact=True).click()
                expect(page.locator(".op-records li")).to_have_count(len(cancelled))
                expect(page.locator(".op-count")).to_contain_text("excluded from the rate")
            if metric == "revenue":
                expect(page.locator(".metric-calculation .metric-equation")).to_contain_text(f'\u0024{Decimal(site["figures"][metric]):,.2f}')
            close()
        row.get_by_role("button",name=re.compile("^" + re.escape(site["building"] + ", Revenue,"))).click()
        page.get_by_role("link",name="Ask about this number").click()
        q = page.get_by_label("Question about this screen",exact=True)
        expect(q).to_have_value(re.compile(re.escape(site["building"])))
        expect(q).to_have_value(re.compile(re.escape(period)))
        expect(page.locator("dialog[open]")).to_have_count(1)
        ref = site["refs"]["revenue"][0]
        source = page.request.post(api + "/api/sources/batch", data={"refs":[ref]}).json()[0]
        cash = f'\u0024{Decimal(str(source["data"]["amount"])):,.2f}'
        claim = f"The verified invoice amount is {cash}."
        answer = {"answerable":True,"answer":f'{claim}\nThe invoice line appears below.\n\n| Record | Invoice amount | Comparison |\n|---|---|---|\n| {ref["source"]}:{ref["ref"]} | {cash} | $987,654,321.99 |',
                  "citations":[ref],"rejected_citations":[],"queries":[],
                  "verified_values":[{"text":cash,"context":claim,"refs":[ref]}]}
        page.route("**/api/chat", lambda route: route.fulfill(json=answer))
        page.get_by_role("button",name="Send question",exact=True).click()
        expect(page.locator(".answer-prose p .answer-inline-source").filter(has_text=cash)).to_have_count(1)
        expect(page.locator("td .answer-inline-source").filter(has_text=re.compile("^" + re.escape(cash) + "$"))).to_have_count(1)
        expect(page.locator("td .answer-inline-source").filter(has_text="$987,654,321.99")).to_have_count(0)
        page.locator("td .answer-inline-source").filter(has_text=re.compile("^" + re.escape(cash) + "$")).click()
        expect(page.locator(".source-toggle")).to_contain_text(ref["ref"])
        close()
        page.goto(base + "/#/overview/financials")
        aging = page.get_by_role("heading", name="Receivables by age").locator("xpath=ancestor::section[1]")
        def usd(amount):
            return ("-" if amount < 0 else "") + f"${abs(amount):,.2f}"
        for index, bucket in enumerate(dataset("/api/kpis")["ar_aging"]):
            aging.get_by_role("row").nth(index).get_by_role("button").click()
            guide("ar_aging")
            if bucket["refs"]:
                docs = page.request.post(api + "/api/sources/batch", data={"refs": bucket["refs"]}).json()
                assert len(docs) == len(bucket["refs"])
                invoices = [d for d in docs if d["data"]["doc_type"] in ("INV", "DM")]
                gross = sum(Decimal(str(d["data"]["amount"])) for d in invoices)
                payments = gross - sum(Decimal(d["open_amount"]) for d in invoices)
                net = sum(Decimal(d["open_amount"]) for d in docs)
                assert net == Decimal(str(bucket["open_amount"]))
                equation = page.locator(".ar-calculation .metric-equation")
                expect(equation).to_contain_text(f"{usd(gross)} invoice and debit memo face amounts − {usd(payments)} applied payments")
                expect(equation).to_contain_text(f"{usd(net)} open")
                calc = page.locator(".ar-calculation")
                calc.locator("summary").click()
                calc.get_by_role("button",name=docs[0]["ref"],exact=True).click()
                expect(page.locator("dialog[open]").last.locator(".source-toggle")).to_contain_text(docs[0]["ref"])
                close()
            else:
                expect(page.locator(".metric-calculation")).to_contain_text("No open documents")
            close()
        page.set_viewport_size({"width":390,"height":844})
        page.goto(base + "/#/overview")
        page.get_by_title("View sources for Call-out rate").click()
        guide("callout_rate")
        assert page.locator("dialog[open]").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
        assert not messages, messages
        browser.close()
        print(f"Passed two operational drilldowns, {len(labels)} KPI definitions, contextual chat, verified citations and mobile drawer.")


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("base", nargs="?", default="http://127.0.0.1:3000")
    args.add_argument("--api")
    args.add_argument("--channel", default="msedge")
    parsed = args.parse_args()
    check(parsed.base.rstrip("/"), parsed.api or parsed.base, parsed.channel)
