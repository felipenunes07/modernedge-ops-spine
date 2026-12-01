"""Check the screen assistant with a local chat fixture and real, read-only workspace data.

python frontend/tests/screen_assistant.py http://127.0.0.1:3000 --channel msedge
Use a populated local reporting period with a dispatch posting and a held payroll case.
"""
import argparse
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def check(base, channel):
    origin = urlsplit(base)
    if origin.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Use a local workspace URL")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel)
        context = browser.new_context(viewport={"width": 1340, "height": 900}, service_workers="block")
        page = context.new_page()
        errors, calls, unexpected = [], [], []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def dataset(name):
            response = context.request.get(base + "/api/" + name)
            assert response.ok, (name, response.status)
            return response.json()

        period = dataset("run")["period"]
        posting = next(row for row in dataset("coverage") if row["building"] and row["posting_id"])
        held = dataset("review")["absences"]
        assert held, "A held payroll case is required to test case-specific context"
        case = held[0]
        ref = {"source": "dispatch_posting", "ref": posting["posting_id"]}

        def intercept(route):
            request = route.request
            target = urlsplit(request.url)
            if (target.scheme, target.netloc) != (origin.scheme, origin.netloc):
                unexpected.append("external request")
                route.abort()
            elif request.method == "POST" and target.path == "/api/chat":
                calls.append(request.post_data_json)
                if len(calls) == 1:
                    route.fulfill(status=503, json={"detail": "Temporary local fixture failure"})
                elif len(calls) <= 3:
                    route.fulfill(json={"answerable": True, "answer": "Fixture evidence for " + ref["ref"] + ".",
                                        "citations": [ref], "queries": [], "rejected_citations": []})
                else:
                    route.fulfill(json={"answerable": False, "answer": "These records do not contain that information.",
                                        "citations": [], "queries": [], "rejected_citations": []})
            elif request.method == "GET" or (request.method == "POST" and target.path == "/api/sources/batch"):
                route.continue_()
            else:
                unexpected.append(request.method + " " + target.path)
                route.abort()

        context.route("**/*", intercept)
        page.goto(base + "/#/billing")
        page.get_by_label("Billing building").select_option(posting["building"])
        launch = page.get_by_role("button", name="Ask about this screen", exact=True)
        launch.click()
        panel = page.get_by_role("region", name="Screen assistant")
        question = panel.get_by_label("Question about this screen", exact=True)
        send = panel.get_by_role("button", name="Send question", exact=True)
        expect(question).to_be_visible()
        expect(send).to_be_disabled()
        original = "Which records support this selection?"
        question.fill(original)
        send.click()
        expect(panel.get_by_role("alert")).to_contain_text("Could not complete")
        assert len(calls) == 1
        first = calls[0]
        assert first["question"] == original
        assert first["screen"]["page"] == "Coverage billing"
        assert first["screen"]["period"] == period
        assert first["screen"]["scope"]["billing"]["building"] == posting["building"]

        panel.get_by_role("button", name="Minimize assistant").click()
        expect(panel).to_be_hidden()
        # A hash navigation keeps the assistant's conversation alive across page changes.
        page.evaluate("(id) => { location.hash = '/review/' + id }", case["id"])
        expect(page.get_by_role("heading", name="Original message")).to_be_visible()
        launch.click()
        panel.get_by_role("button", name="Retry question").click()
        citation = panel.locator(".citation").filter(has_text=ref["ref"])
        expect(citation).to_be_visible()
        assert calls[1] == first, "Retry must keep the exact original screen and question"
        citation.click()
        expect(page.locator(".source-toggle")).to_contain_text(ref["ref"])
        page.keyboard.press("Escape")
        if not panel.is_visible():
            launch.click()
        panel.get_by_role("button", name="Ask a follow-up").click()
        follow_up = "Which record should I inspect?"
        question.fill(follow_up)
        send.click()
        expect(panel.get_by_role("button", name="Ask a follow-up")).to_have_count(2)
        assert calls[2]["screen"] == first["screen"]
        assert calls[2]["question"].startswith(follow_up) and original in calls[2]["question"]

        question.fill("Can these records support that claim on this page?")
        send.click()
        expect(panel.get_by_text("The data cannot answer this", exact=True)).to_be_visible()
        assert len(calls) == 4
        current = calls[-1]["screen"]
        assert current["page"] == "Review queue" and current["period"] == period
        assert current["scope"]["review_case"]["case_id"] == case["id"]
        assert "billing" not in current["scope"]

        page.set_viewport_size({"width": 390, "height": 844})
        box = panel.bounding_box()
        assert box and box["x"] >= -1 and box["x"] + box["width"] <= 391
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        panel.get_by_role("button", name="Minimize assistant").click()
        expect(panel).to_be_hidden()
        expect(launch).to_be_visible()
        assert not errors, errors
        assert not unexpected, unexpected
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:3000")
    parser.add_argument("--channel", default="msedge")
    args = parser.parse_args()
    check(args.base.rstrip("/"), args.channel)
    print("Passed contextual chat scope, original-context retry/follow-up, clickable evidence, abstention, mobile and minimization.")
