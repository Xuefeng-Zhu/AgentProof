"""Run against a local development server with PROOF_WEB_RUNS=1."""

import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright

load_dotenv()

out = Path("data")
out.mkdir(exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(channel=os.getenv("BROWSER_CHANNEL") or None)
    page = browser.new_page(viewport={"width": 1360, "height": 920})
    page.goto("http://127.0.0.1:8765/")
    page.screenshot(path=out / "home.png", full_page=True)
    assert 2 <= page.locator("article").count() <= 3
    page.get_by_role("button", name="Translation", exact=True).click()
    expect(page.locator("#need")).to_have_value(
        "Translate English customer messages into Spanish"
    )
    with page.expect_download() as download:
        page.get_by_text("Evidence ZIP").click()
    assert download.value.path().stat().st_size > 1000
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=out / "home-mobile.png", full_page=True)
    page.set_viewport_size({"width": 1360, "height": 920})
    # Exercise the live button using a recorded redirect, without contacting agents.
    report_url = page.get_by_role("link", name="Permalink").get_attribute("href")
    if page.get_by_role("button", name="Find & test agents").count():

        def replay(route):
            assert (
                route.request.method == "POST" and "preview=false" in route.request.url
            )
            assert (
                route.request.post_data_json["need"]
                == "Translate English customer messages into Spanish"
            )
            route.fulfill(json={"url": report_url})

        page.route("**/comparisons*", replay)
        page.get_by_role("button", name="Find & test agents").click()
        expect(page).to_have_url("http://127.0.0.1:8765" + report_url)
        expect(page.get_by_role("link", name="New comparison")).to_be_visible()
        page.unroute("**/comparisons*", replay)
    page.get_by_role("link", name="Browser checks").click()
    expect(page).to_have_url("http://127.0.0.1:8765/browser")
    for demo, verdict in [("Task list", "PASS"), ("Failed check", "FAIL")]:
        page.get_by_role("button", name=demo).click()
        previous = page.url
        page.get_by_role("button", name="Run workflow").click()
        expect(page).not_to_have_url(previous, timeout=24000)
        expect(page.locator(".badge")).to_contain_text(verdict, timeout=24000)
        page.wait_for_load_state()
        print(page.url, verdict)
        assert page.locator(".capture img").count() == 2
        with page.expect_download() as download:
            page.get_by_text("Download evidence").click()
        assert download.value.path().stat().st_size > 1000
        page.screenshot(path=out / ("flow-" + verdict + ".png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=out / ("flow-mobile-" + verdict + ".png"), full_page=True)
        page.set_viewport_size({"width": 1360, "height": 920})
    page.get_by_text("Invoice PDF checks").click()
    for target, verdict in [("broken", "FAIL"), ("sample", "PASS")]:
        page.get_by_label("Target").select_option(target)
        previous = page.url
        page.get_by_role("button", name="Run check").click()
        expect(page).not_to_have_url(previous, timeout=24000)
        expect(page.locator(".badge")).to_contain_text(verdict, timeout=20000)
        page.wait_for_load_state()
        print(page.url, verdict)
        page.screenshot(path=out / (target + ".png"), full_page=True)
        with page.expect_download() as download:
            page.get_by_text("Download evidence").click()
        assert download.value.path().stat().st_size > 1000
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=out / (target + "-mobile.png"), full_page=True)
        page.set_viewport_size({"width": 1360, "height": 920})
    browser.close()
