"""VOLT Instagram outreach: browser checks + screenshots (local, synthetic data).
usage: python3 -I ig_shots.py <frontend> <org_id> <token_file> <shots_dir>"""
import json
import sys

from playwright.sync_api import sync_playwright

FE, ORG, TOKF, SHOTS = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3], sys.argv[4].rstrip("/")
TOK = open(TOKF).read().strip()
R = []


def check(label, ok, detail=""):
    R.append((label, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else "  -- %s" % str(detail)[:300]), flush=True)


INIT = """try { localStorage.setItem('af_token', %s); localStorage.setItem('af_user', JSON.stringify({full_name: 'Owner (local)', role: 'god_admin', must_change_password: false})); } catch (e) {}""" % json.dumps(TOK)
BASE = "%s/volt-ops/%s" % (FE, ORG)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1440, "height": 1000})
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=FE)
    ctx.add_init_script(INIT)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(BASE)
    pg.wait_for_selector("[data-tab=instagram]")
    check("owner sees the Instagram outreach tab", pg.locator("[data-tab=instagram]").count() == 1)
    pg.click("[data-tab=instagram]")
    pg.wait_for_selector("[data-ig-card]")
    cards = pg.locator("[data-ig-card]").count()
    check("batch shows the default 10 people", cards == 10, cards)
    first = pg.locator("[data-ig-card]").first
    txt = first.locator("textarea").input_value()
    check("message has the first name filled in", txt.startswith("Hey Kyle!"), txt)
    pg.screenshot(path=SHOTS + "/01-work-a-batch.png", full_page=True)
    with ctx.expect_page() as newp:
        first.locator("[data-ig-open]").click()
    popup = newp.value
    # The sandbox can't reach Instagram, so check where the new tab was sent.
    asked = []
    popup.on("request", lambda r: asked.append(r.url))
    popup.wait_for_timeout(800)
    target = popup.evaluate("() => (performance.getEntriesByType('navigation')[0] || {}).name || location.href")
    check("Copy & open chat opens the person's Instagram chat", any("ig.me/m/fiber_rep_demo1" in u for u in asked + [target, popup.url]), [target, popup.url] + asked)
    popup.close()
    pg.bring_to_front()
    pg.wait_for_timeout(400)
    clip = pg.evaluate("navigator.clipboard.readText()")
    check("message is on the clipboard", clip.startswith("Hey Kyle!"), clip)
    check("card shows chat opened", "chat opened" in first.inner_text().lower())
    first.locator("[data-ig-sent]").click()
    pg.wait_for_timeout(700)
    check("marked person leaves the batch", pg.locator("[data-ig-card=fiber_rep_demo1]").count() == 0)
    check("sent counter went up", "1" in pg.inner_text("[data-ig-counts]"))
    pg.click("[data-ig-view=add]")
    pg.fill("[data-ig-import-text]", "@new_person_demo, New Person\nfiber_rep_demo1\n!!!")
    pg.click("[data-ig-import]")
    pg.wait_for_selector("[data-ig-import-result]")
    res = pg.inner_text("[data-ig-import-result]")
    check("import reports added / already / unreadable", "Added 1" in res and "Already on the list: 1" in res and "!!!" in res, res)
    pg.screenshot(path=SHOTS + "/02-add-handles.png", full_page=True)
    pg.click("[data-ig-view=all]")
    pg.wait_for_selector("[data-table=ig-outreach] tbody tr")
    pg.wait_for_timeout(500)
    check("all handles lists everyone (13)", "13 people" in pg.inner_text("main"))
    pg.screenshot(path=SHOTS + "/03-all-handles.png", full_page=True)
    pg.click("[data-ig-view=message]")
    pg.wait_for_selector("[data-ig-template]")
    pg.screenshot(path=SHOTS + "/04-message-settings.png", full_page=True)
    # phone
    m = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, device_scale_factor=2)
    m.add_init_script(INIT)
    mp = m.new_page()
    mp.goto(BASE + "/instagram")
    mp.wait_for_selector("[data-ig-card]")
    mp.screenshot(path=SHOTS + "/05-batch-phone.png")
    check("no page errors", not errors, errors)
    b.close()

print("%d/%d passed" % (sum(1 for _, ok in R if ok), len(R)))
sys.exit(0 if all(ok for _, ok in R) else 1)
