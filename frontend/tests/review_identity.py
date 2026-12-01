"""Verify shift-specific journeys, eligible dispatch totals and version-bound review.
Run against a populated month with one held case and one roster-linked call-out.
The test intercepts every decision POST locally. No payroll changes reach the server.
"""
import argparse
from collections import defaultdict
from urllib.parse import quote
from playwright.sync_api import expect, sync_playwright


def check(base, channel):
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=channel,headless=True)
        context=browser.new_context()
        page=context.new_page()
        decisions=[]
        def forward_reads(route):
            req=route.request
            if req.method=="GET" or (req.method=="POST" and req.url.endswith("/api/sources/batch")):
                route.continue_()
            else:
                route.abort()
                raise AssertionError("Unexpected write: "+req.method)
        context.route("**/api/**",forward_reads)
        def data(path):
            response=context.request.get(base+"/api/"+path)
            assert response.ok,(path,response.status)
            return response.json()
        def fresh(path):
            page.goto(base+"/#/"+path)
            page.reload()
        cases=data("absences")
        groups=defaultdict(list)
        for a in cases:
            groups[(a["source"],a["source_ref"])].append(a)
        pair=next((group for group in groups.values() if len(group)>1 and len({c["date"] for c in group})>1 and
            all(c["building"] and c["shift"] in {"DAY","NIGHT"} and c["employee_id"] for c in group)),None)
        if pair is None:
            case=next(a for a in cases if a["employee_id"] and a["building"] and a["date"] and a["shift"] in {"DAY","NIGHT"})
            from datetime import date, timedelta
            other={**case,"id":max(c["id"] for c in cases)+1,"date":str(date.fromisoformat(case["date"])+timedelta(days=1))}
            page.route("**/api/absences",lambda route:route.fulfill(json=[*cases,other]))
            pair=[case]
        def roster(a):
            fresh("buildings/"+quote(a["building"],safe=""))
            page.get_by_label("Roster date",exact=True).select_option(a["date"])
            page.get_by_role("group",name="Roster shift").get_by_role("button",name=a["shift"].title(),exact=True).click()
            selected=page.locator(".roster-person").filter(has_text=a["employee_name"]).locator("xpath=ancestor::tr")
            return selected
        for case in pair:
            row=roster(case)
            row.get_by_role("button",name="Journey",exact=True).click()
            expect(page.get_by_role("dialog").locator(".eyebrow").first).to_contain_text("Case "+str(case["id"]))
            page.keyboard.press("Escape")
        case=pair[0]
        duplicate={**case,"id":max(a["id"] for a in cases)+10}
        page.route("**/api/absences",lambda route:route.fulfill(json=[*cases,duplicate]))
        row=roster(case)
        expect(row.get_by_role("button",name="Sources",exact=True)).to_be_visible()
        expect(row.get_by_role("button",name="Journey",exact=True)).to_have_count(0)
        page.unroute("**/api/absences")
        print("Shift journeys resolve the employee, source, building, day and shift. Ambiguous matches keep their original source link.")

        buildings=data("kpis")["buildings"]
        eligible=sum(r["figures"]["postings"] for r in buildings)
        filled=sum(r["figures"]["filled_postings"] for r in buildings)
        rows = data("coverage")
        clone = {**rows[0], "posting_id":"LOCAL-QA-UNASSIGNED", "building":None,
                 "status":"FILLED", "invoice_ref":None, "billable":None}
        def add_unassigned(route):
            route.fulfill(json=[*rows,clone])
        page.route("**/api/coverage",add_unassigned)
        fresh("overview/journey")
        coverage=page.get_by_role("button",name="Dispatch coverage calculation and sources")
        expect(coverage.locator("strong")).to_have_text(f"{filled} / {eligible}")
        coverage.click()
        expect(page.locator(".op-formula span")).to_have_text(f"{filled:,} filled postings ÷ {eligible:,} eligible postings")
        page.keyboard.press("Escape")
        page.unroute("**/api/coverage")
        print("Journey headline and its drilldown use the same eligible dispatch population.")

        held=next(a for a in data("review")["absences"] if a["decision"]=="held_for_review")
        view_model={**held,"code":"SKP","payroll_id":held["payroll_id"] or 100,"date":held["date"] or "2026-10-01"}
        stale_detail="This review has changed. Reload the queue before submitting a decision."
        balance_detail="No paid sick days remain after other written absences."
        current={"token":None,"conflict":stale_detail}
        def queue(route):
            model=dict(view_model)
            model.pop("review_token",None)
            if current["token"]: model["review_token"]=current["token"]
            route.fulfill(json={"absences":[model],"low_confidence_exceptions":[]})
        def decision(route):
            assert route.request.method=="POST"
            decisions.append(route.request.post_data_json)
            if current["conflict"]:
                route.fulfill(status=409,json={"detail":current["conflict"]})
            else:
                route.fulfill(json={"result":"written","submission_id":"DRY-RUN","final_status":None})
        page.route("**/api/review",queue)
        page.route("**/api/review/"+str(held["id"]),decision)
        fresh("review/"+str(held["id"]))
        def decision_tab():
            page.get_by_role("button",name="Decision",exact=True).click()
        decision_tab()
        expect(page.get_by_role("alert")).to_contain_text("missing its review version")
        expect(page.get_by_role("button",name="Review approval")).to_be_disabled()
        expect(page.get_by_role("button",name="Review rejection")).to_be_disabled()
        assert not decisions
        current["token"]="version-seen-1"
        page.get_by_role("button",name="Reload queue").click()
        decision_tab()
        page.get_by_label("Decision note").fill("fixture note for first version")
        page.get_by_role("button",name="Review rejection").click()
        current["token"]="version-seen-2"
        page.get_by_role("button",name="Confirm rejection").click()
        expect(page.get_by_role("alert").locator("p")).to_have_text(stale_detail)
        expect(page.get_by_role("button",name="Review rejection")).to_be_disabled()
        assert decisions==[{"action":"reject","code":None,"note":"fixture note for first version","review_token":"version-seen-1"}]
        page.get_by_role("button",name="Refresh case status").click()
        decision_tab()
        expect(page.get_by_label("Decision note")).to_have_value("")
        current["conflict"]=balance_detail
        page.get_by_role("button",name="Review approval").click()
        page.get_by_role("button",name="Confirm approval").click()
        expect(page.get_by_role("alert").locator("p")).to_have_text(balance_detail)
        expect(page.locator(".pay-receipt")).to_have_count(0)
        assert len(decisions)==2 and decisions[-1]["review_token"]=="version-seen-2"
        page.get_by_role("button",name="Refresh case status").click()
        decision_tab()
        current["conflict"]=None
        page.get_by_role("button",name="Review approval").click()
        page.get_by_role("button",name="Confirm approval").click()
        expect(page.locator(".pay-receipt")).to_be_visible()
        assert len(decisions)==3 and decisions[-1]=={"action":"approve","code":view_model["code"],"note":"","review_token":"version-seen-2"}
        print("Passed missing version, stale rejection and reload guidance, exact leave-balance detail, and approval for the displayed version. All decisions were locally intercepted.")
        browser.close()


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("base",nargs="?",default="http://127.0.0.1:3000")
    args.add_argument("--channel",default="msedge")
    target=args.parse_args()
    check(target.base.rstrip("/"),target.channel)
