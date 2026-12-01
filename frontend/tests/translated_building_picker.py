"""Browser regression check against a running application and a multi-building service period.

python frontend/tests/translated_building_picker.py http://localhost:3000 [--channel msedge]
Requires the Python Playwright package and a locally installed Chromium browser.
"""
import argparse
import json
from urllib.parse import quote, unquote
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright


def check(base, channel):
    with urlopen(base + "/api/kpis") as response:
        buildings = json.load(response)["buildings"]
    if len(buildings) < 2:
        raise ValueError("The selection test needs at least two buildings")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel)
        page = browser.new_page()
        page.goto(base + "/#/buildings")
        picker = page.locator(".site-select select")
        expect(picker.locator("option")).to_have_count(len(buildings))
        # A browser translator can replace option text nodes after React renders.
        picker.locator("option").evaluate_all(
            "(options) => options.forEach((o, i) => { o.textContent = 'Prédio ' + i; })"
        )
        for index in list(range(1, len(buildings))) + [0]:
            building = buildings[index]
            name = building["building"]
            with page.expect_response(lambda res: res.url.split("?")[0].endswith("/days")
                                      and "/" + name + "/" in unquote(res.url)) as result:
                picker.select_option(index=index)
            days = result.value.json()
            expect(page.locator(".site-header h1")).to_have_text(name)
            assert unquote(page.url).endswith("/buildings/" + name)
            expect(page.locator(".directory [aria-pressed=true]")).to_have_text(name)
            if days:
                short = sum(row["contracted"] > row["on_post"] for row in days)
                expect(page.locator(".shift-finding strong")).to_have_text(str(short))
                expect(page.locator(".roster-panel")).to_be_visible()
        page.go_back()
        expect(page.locator(".site-header h1")).to_have_text(buildings[-1]["building"])
        page.goto(base + "/#/buildings/" + quote("Unknown translated building"))
        expect(page.get_by_role("heading", name="Building not found")).to_be_visible()
        picker.select_option(value=buildings[0]["building"])
        expect(page.locator(".site-header h1")).to_have_text(buildings[0]["building"])
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    parser.add_argument("--channel")
    args = parser.parse_args()
    check(args.base_url.rstrip("/"), args.channel)
    print("Passed translated selections, browser history and invalid-link recovery.")
