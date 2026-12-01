"""Test persistent metric information, its real source drawers, keyboard and touch.
Run with python frontend/tests/kpi_info.py http://127.0.0.1:3000 --channel msedge.
Uses a populated reporting month and read-only source lookups.
"""
import argparse
import re
from playwright.sync_api import expect, sync_playwright


def check(base, channel):
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=channel, headless=True)
        def scenario(mobile):
            context = browser.new_context(viewport={"width":390 if mobile else 1360,"height":844 if mobile else 900},has_touch=mobile)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            def readonly(route):
                req = route.request
                assert (req.method == "GET" or (req.method == "POST" and req.url.endswith("/api/sources/batch"))), (req.method, req.url)
                route.continue_()
            context.route("**/api/**",readonly)
            def page_at(path):
                page.goto(base + "/#/" + path)
            def check_icons(scope, expected=None):
                marks = scope.locator(".metric-info-mark")
                expect(marks.first).to_be_visible()
                if expected is not None:
                    expect(marks).to_have_count(expected)
                for icon in marks.all():
                    expect(icon).to_be_visible()
                    assert icon.evaluate("""el=>{
                        const svg=el.querySelector('svg'),box=svg.getBoundingClientRect();
                        const b=el.closest('button'),style=getComputedStyle(el);
                        return box.width>=14 && box.height>=14 && style.opacity>0 && b && b.getAttribute('aria-haspopup')==='dialog'
                    }""")
                return marks
            def separated_labels(scope):
                for card in scope.locator(".metric-with-help").all():
                    assert card.evaluate("""el=>{
                        const help=el.querySelector('.metric-info-action').getBoundingClientRect();
                        const label=el.firstElementChild.querySelector('span,small');
                        const text=document.createRange(); text.selectNodeContents(label);
                        return ![...text.getClientRects()].some(r=>r.width && r.height && r.right>help.left && r.left<help.right && r.bottom>help.top && r.top<help.bottom)
                    }"""), "An information button overlaps its metric label"
            def activate(mark):
                button=mark.locator("xpath=ancestor::button[1]")
                if mobile:
                    mark.tap()
                else:
                    button.focus()
                    page.keyboard.press("Enter")
                expect(page.get_by_role("dialog").last).to_be_visible()
                return button
            def close():
                if mobile:
                    page.get_by_role("dialog").last.get_by_role("button",name="Close",exact=True).click()
                else:
                    page.keyboard.press("Escape")
            page_at("overview")
            tiles = page.locator(".portfolio-metrics")
            marks = check_icons(tiles,4)
            for mark in marks.all():
                origin=activate(mark)
                expect(page.get_by_role("region",name="Metric methodology")).to_be_visible()
                expect(page.get_by_role("link",name=re.compile("Decision log"))).to_be_visible()
                close()
                if not mobile:
                    expect(origin).to_be_focused()
            check_icons(page.locator(".exec-position"),4)
            page_at("overview/kpis")
            page.get_by_role("button",name="All metrics",exact=True).click()
            row=page.locator(".exec-scorecard tbody tr").first
            marks=check_icons(row,15)
            origin=activate(marks.nth(1))
            expect(page.get_by_role("heading",name="Active headcount calculation")).to_be_visible()
            close()
            page_at("overview/financials")
            check_icons(page.locator(".exec-finance-row").first,3)
            check_icons(page.get_by_role("heading",name="Receivables by age").locator("xpath=ancestor::section[1]"))
            page_at("overview/workforce")
            check_icons(page.get_by_role("heading",name="Staffing by building").locator("xpath=ancestor::section[1]").locator("tbody tr").first,4)
            page_at("overview/journey")
            check_icons(page.locator(".journey-summary-grid"),5)
            separated_labels(page.locator(".journey-summary-grid"))
            page_at("buildings")
            page.get_by_text("Monthly figures",exact=True).wait_for(state="attached")
            check_icons(page.locator(".ledger-rows"),8)
            for label,key in (("Gross margin","gross_margin_pct"),("Call-out rate","callout_rate")):
                origin=page.locator(".ledger-rows button").filter(has_text=label)
                activate(origin.locator(".metric-info-mark"))
                definition=page.request.get(base+"/api/definitions").json()["metrics"][key]
                expect(page.get_by_role("region",name="Metric methodology")).to_contain_text(definition["formula"])
                close()
            page_at("absences")
            check_icons(page.locator(".pay-metrics"),5)
            separated_labels(page.locator(".pay-metrics"))
            posted=page.get_by_role("button",name="How Posted is calculated",exact=True)
            activate(posted.locator(".metric-info-mark"))
            expect(page.get_by_role("dialog")).to_contain_text("final POSTED status")
            close()
            primary=page.locator(".pay-metric-primary").filter(has_text="Confirmed by payroll")
            expect(primary).to_have_attribute("aria-pressed","false")
            primary.click()
            expect(primary).to_have_attribute("aria-pressed","true")
            page_at("billing")
            check_icons(page.locator(".report-lead"),3)
            separated_labels(page.locator(".report-lead"))
            activate(page.get_by_role("button",name="How On matched invoices is calculated").locator(".metric-info-mark"))
            expect(page.get_by_role("dialog")).to_contain_text("matched coverage postings")
            close()
            assert not errors, errors
            context.close()
        scenario(False)
        scenario(True)
        browser.close()
        print("Passed visible information controls, per-building methodology, keyboard focus restoration, separate filter actions and touch controls.")

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("base",nargs="?",default="http://127.0.0.1:3000")
    parser.add_argument("--channel",default="msedge")
    args=parser.parse_args()
    check(args.base.rstrip("/"),args.channel)
