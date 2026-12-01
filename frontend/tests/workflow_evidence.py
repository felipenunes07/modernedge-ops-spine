"""Read-only browser checks against a populated run and its month-close records.
Use --section casework to check close items, print notes and simulation independently of execution history.
The browser request guard prevents pipeline starts, decisions and checklist writes.
"""
import argparse
from collections import Counter
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright


def check(base, api, channel, section):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=channel, headless=True)
        context = browser.new_context(viewport={"width": 1360, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        def read(path):
            response = context.request.get(api + path)
            assert response.ok, (path, response.status)
            return response.json()
        def forward(route):
            req = route.request
            parts = urlsplit(req.url)
            assert req.method == "GET" or (req.method == "POST" and parts.path == "/api/sources/batch"), (req.method, parts.path)
            response = route.fetch(url=api + parts.path + ("?" + parts.query if parts.query else ""))
            route.fulfill(response=response)
        context.route("**/api/**",forward)
        if section in ("all","casework"):
            items = read("/api/close")["items"]
            item = next(i for i in items if i["kind"] == "Coverage billing" and i["document"])
            posting_id = item["refs"][0]["ref"]
            posting = next(c for c in read("/api/coverage") if c["posting_id"] == posting_id)
            assert posting["backup_note"]
            page.goto(base + "/#/close")
            page.get_by_role("button",name="All tasks",exact=True).click()
            article = page.locator("article.close-item").filter(has_text=item["detail"])
            opener = article.get_by_role("button",name="Record follow-up" if item["state"]=="open" else "Reopen follow-up")
            opener.click()
            field = article.get_by_role("textbox")
            field.fill("Unsaved keyboard check")
            page.keyboard.press("Escape")
            expect(field).to_have_count(0)
            expect(opener).to_be_focused()
            article.get_by_role("button",name="sources").click()
            expect(page.locator(".source-toggle")).to_contain_text(posting_id)
            page.keyboard.press("Escape")
            expect(page.get_by_role("dialog")).to_have_count(0)
            with context.expect_page() as note_popup:
                article.get_by_role("link",name="Client note").click()
            note = note_popup.value
            note.wait_for_load_state()
            expect(note.locator("main pre")).to_have_text(posting["backup_note"])
            expect(note.get_by_role("button",name="Print / Save PDF")).to_be_visible()
            note.emulate_media(media="print")
            expect(note.locator("nav")).to_be_hidden()
            expect(note.locator("main")).to_be_visible()
            download = context.request.get(api + item["document"] + "?download=true")
            assert download.ok and "attachment" in download.headers["content-disposition"]
            assert download.text() == posting["backup_note"]
            note.close()
            article.get_by_role("link",name="Open billing").click()
            expect(page.get_by_label("Billing building")).to_have_value(posting["building"])
            page.get_by_role("row").filter(has_text=posting_id).get_by_role("button",name="note").click()
            expect(page.get_by_role("link",name="Print / export note")).to_have_attribute("href",item["document"])
            page.keyboard.press("Escape")
            rows = read("/api/absences")
            identity = lambda a: (a["employee_name"], a["date"], a["building"])
            identities = Counter(map(identity,rows))
            event = next(a for a in rows if a.get("notice_scenarios") and all(identity(a)) and identities[identity(a)] == 1
                         and a["notice_scenarios"]["on_time"]["code"] != a["notice_scenarios"]["late"]["code"])
            page.goto(base + "/#/absences")
            page.get_by_label("Absence date").fill(event["date"])
            page.get_by_label("Building",exact=True).select_option(event["building"])
            candidate = page.get_by_role("row").filter(has_text=event["employee_name"])
            candidate.get_by_role("button",name="View journey").click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_contain_text("Case " + str(event["id"]))
            dialog.get_by_text("Test the notice threshold",exact=True).click()
            picker = dialog.get_by_label("Simulated notice",exact=True)
            for option in ("on_time","late","on_time"):
                picker.select_option(option)
                scenario = event["notice_scenarios"][option]
                result = dialog.locator(".pay-disclosure p[aria-live=polite]")
                expect(result).to_contain_text(scenario["rule"])
                expect(result).to_contain_text(scenario["code"])
            page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            assert next(a for a in read("/api/absences") if a["id"] == event["id"])["code"] == event["code"]
            print("Passed close task navigation, unsaved follow-up Escape/focus, source record, printable and downloadable client note, and reversible notice preview.")

        if section in ("all","runs"):
            history = read("/api/runs")
            assert history["runs"]
            run = next((r for r in history["runs"] if r["inputs"]),history["runs"][0])
            page.goto(base + "/#/runs")
            picker = page.get_by_label("Execution",exact=True)
            picker.select_option(run["id"])
            expect(picker.locator("option:checked")).to_contain_text(run["id"])
            expect(page.get_by_role("heading",name="Files read")).to_be_visible()
            if run["inputs"]:
                expect(page.locator("tbody tr").first).to_contain_text(run["inputs"][0]["name"])
            page.get_by_role("button",name="Stages",exact=True).click()
            expect(page.locator(".run-stages li")).to_have_count(len(run["stages"]))
            for label,key in (("API and model","counters"),("Payroll audit","payroll")):
                page.get_by_role("button",name=label,exact=True).click()
                expect(page.locator(".run-counts dt")).to_have_count(len(run[key]))
            page.get_by_role("button",name="Changes",exact=True).click()
            expect(page.get_by_role("heading",name="Compared with the previous execution")).to_be_visible()
            if run["audit_url"]:
                expect(page.get_by_role("link",name="Download audit ZIP")).to_have_attribute("href",run["audit_url"])
            if len(history["runs"])>1:
                other = next(r for r in history["runs"] if r["id"] != run["id"])
                picker.select_option(other["id"])
                expect(picker).to_have_value(other["id"])
            print("Passed execution selection, file observations, stage timeline, counters, payroll audit, changes and archive link.")
        assert not errors,errors
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base",nargs="?",default="http://127.0.0.1:3000")
    parser.add_argument("--api")
    parser.add_argument("--channel",default="msedge")
    parser.add_argument("--section",choices=["all","runs","casework"],default="all")
    args = parser.parse_args()
    check(args.base.rstrip("/"), (args.api or args.base).rstrip("/"), args.channel,args.section)
