"""Generic Playwright worker, invoked as a standalone script locally or on Luxor."""

import base64
import json
import os
import re
import sys
from time import monotonic
from urllib.parse import urlsplit

from examples import EXAMPLES
from network import BrowserNetwork
from outcome import matches
from playwright.sync_api import Error, TimeoutError, sync_playwright

UNSUPPORTED = re.compile(
    r"\b(?:pay|purchase|place order|delete|destroy|send|subscribe|sign up|buy now|transfer|publish)\b",
    re.IGNORECASE,
)


class Unclear(Exception):
    pass


def control(page, label, clickable=False):
    # Reacquire after every action so client-rendered pages can replace nodes.
    name = re.compile(r"^\s*" + re.escape(label) + r"\s*$", re.IGNORECASE)
    if clickable:
        loc = (
            page.get_by_role("button", name=name)
            .or_(page.get_by_role("link", name=name))
            .or_(page.get_by_text(name))
        )
    else:
        loc = (
            page.get_by_label(name)
            .or_(page.get_by_placeholder(name))
            .or_(page.get_by_role("textbox", name=name))
        )
    loc = loc.filter(visible=True)
    if not loc.count():
        if clickable:
            loc = (
                page.get_by_text(label)
                .or_(page.get_by_role("button", name=label))
                .or_(page.get_by_role("link", name=label))
            )
        else:
            loc = (
                page.get_by_label(label)
                .or_(page.get_by_placeholder(label))
                .or_(page.get_by_role("textbox", name=label))
            )
        loc = loc.filter(visible=True)
    if clickable and loc.count() > 1:
        named = (
            page.get_by_role("button", name=name)
            .or_(page.get_by_role("link", name=name))
            .filter(visible=True)
        )
        if named.count() == 1:
            loc = named
    if loc.count() > 1:
        raise Unclear("More than one control matched. Use the full visible name.")
    # Do not fill hidden inputs or secret fields.
    if not clickable and loc.get_attribute("type") in ("password", "file", "hidden"):
        raise Unclear("This input type is unsupported.")
    return loc


def perform(page, step, downloads):
    op, name, value = step["action"], step["target"], step["value"]
    if op == "add":
        fields = page.get_by_role("textbox").filter(visible=True)
        if fields.count() != 1:
            fields = page.get_by_placeholder(
                re.compile(r"task|to-?do|item|needs to be done", re.IGNORECASE)
            ).filter(visible=True)
        if page.get_by_text(name, exact=True).filter(visible=True).count():
            raise Unclear("This text already exists. Use a unique test item.")
        fields.fill(name)
        add = page.get_by_role(
            "button",
            name=re.compile(
                r"^(add|create)( (new )?(task|item|todo))?$", re.IGNORECASE
            ),
        ).filter(visible=True)
        if add.count():
            add.click()
        else:
            fields.press("Enter")
    elif op == "click":
        loc = control(page, name, True)
        if UNSUPPORTED.search(
            name
            + " "
            + loc.inner_text()
            + " "
            + (loc.get_attribute("aria-label") or "")
        ):
            raise Unclear("Use a non-destructive test control.")
        loc.click()
    elif op == "fill":
        control(page, name).fill(value)
    elif op == "select":
        control(page, name).select_option(label=value)
    elif op in {"check", "uncheck"}:
        control(page, name).set_checked(op == "check")
    elif op == "press":
        page.keyboard.press(name)
    elif op == "search":
        loc = (
            page.locator("input[type=search]")
            .or_(page.get_by_role("searchbox"))
            .or_(page.get_by_placeholder(re.compile("search", re.IGNORECASE)))
            .filter(visible=True)
        )
        if not loc.count():
            loc = page.get_by_role("textbox")
        loc.fill(name)
        loc.press("Enter")
    elif op in {"visible", "absent"}:
        match = page.get_by_text(name).filter(visible=True).first
        if op == "absent":
            # Let delayed rendering settle before accepting absence.
            page.wait_for_timeout(350)
        try:
            match.wait_for(state="visible" if op == "visible" else "hidden")
        except TimeoutError:
            pass
        if not page.locator("body").inner_text().strip():
            raise Unclear("The page has no visible content.")
        if match.is_visible():
            match.scroll_into_view_if_needed()
            return "visible"
        return "absent"
    elif op == "download":
        if not downloads:
            try:
                page.wait_for_event("download")
            except TimeoutError:
                return ""
        if downloads and downloads[-1].failure() is None:
            return downloads[-1].suggested_filename
        return ""
    elif op in {"url", "title", "value"}:
        loc = control(page, name) if op == "value" else None
        deadline = monotonic() + 2
        while True:
            if op == "value":
                observed = loc.input_value()
                ok = observed == value
            else:
                observed = page.title() if op == "title" else page.url
                ok = name.casefold() in observed.casefold()
            if ok or monotonic() >= deadline:
                return observed[:2048]
            page.wait_for_timeout(100)
    else:
        raise Unclear("Unsupported operation.")
    return None


def run(job):
    net = BrowserNetwork(job["url"], os.getenv("PROOF_LOCAL_ORIGIN", ""), EXAMPLES)
    rows = []
    downloads = []
    with sync_playwright() as api:
        # A dead proxy prevents any browser request from bypassing interception.
        browser = api.chromium.launch(
            channel=os.getenv("BROWSER_CHANNEL") or None,
            proxy={"server": "http://127.0.0.1:1", "bypass": "<-loopback>"},
            args=[
                "--disable-quic",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ],
        )
        try:
            ctx = browser.new_context(
                viewport={"width": 1280, "height": 800}, service_workers="block"
            )
            ctx.route("**/*", net.route)
            ctx.route_web_socket("**/*", lambda ws: ws.close())
            page = ctx.new_page()
            page.set_default_timeout(2400)
            page.on("download", downloads.append)
            page.on("popup", lambda popup: popup.close())

            def photo():
                return page.screenshot(
                    type="jpeg", quality=80, timeout=1800, animations="disabled"
                )

            response = page.goto(
                job["url"], wait_until="domcontentloaded", timeout=7000
            )
            if (
                not response
                or not response.ok
                or urlsplit(page.url).scheme not in ("http", "https")
            ):
                raise Unclear("No successful HTTP page response.")
            before = photo()
            start = monotonic()
            for step in job["steps"]:
                row = {"observed": None, "error": ""}
                try:
                    if monotonic() - start > 10:
                        raise Unclear("Time limit reached. Try a shorter workflow.")
                    row["observed"] = perform(page, step, downloads)
                except Unclear as exc:
                    row["error"] = str(exc)
                except TimeoutError:
                    row["error"] = (
                        "Control unavailable or timed out. Check its visible label."
                    )
                except Error:
                    row["error"] = "The browser could not complete this step."
                row["ms"] = round((monotonic() - start) * 1000) - sum(
                    r["ms"] for r in rows
                )
                rows.append(row)
                if row["error"] or not matches(step, row["observed"]):
                    break
            return {
                "before.jpg": before,
                "after.jpg": photo(),
                "trace.json": json.dumps(rows).encode(),
            }
        finally:
            browser.close()
            net.pool.close()


if __name__ == "__main__":
    files = run(json.loads(sys.argv[1]))
    print(json.dumps({k: base64.b64encode(v).decode() for k, v in files.items()}))
