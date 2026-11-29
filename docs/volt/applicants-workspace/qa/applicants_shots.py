"""VOLT Applicants workspace: browser checks + screenshots (local, synthetic data).
usage: python3 -I applicants_shots.py <frontend> <org_id> <token_file> <shots_dir>"""
import json
import sys

from playwright.sync_api import sync_playwright

FE, ORG, TOKF, SHOTS = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3], sys.argv[4].rstrip("/")
TOK = open(TOKF).read().strip()
R = []


def check(label, ok, detail=""):
    R.append((label, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else "  -- %s" % str(detail)[:300]), flush=True)


INIT = """try { localStorage.setItem('af_token', %s); localStorage.setItem('af_user', JSON.stringify({full_name: 'VOLT Staff (local)', role: 'advisor', must_change_password: false})); } catch (e) {}""" % json.dumps(TOK)
BASE = "%s/volt-ops/%s" % (FE, ORG)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    # ── desktop ──
    ctx = b.new_context(viewport={"width": 1440, "height": 1000})
    ctx.add_init_script(INIT)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(BASE + "/applicants")
    pg.wait_for_selector("[data-table=applicants] [data-row]")
    pg.wait_for_timeout(500)
    rows = pg.locator("[data-row]").count()
    total = pg.locator("[data-view=all]").inner_text()
    check("desktop: list shows one row per person (%d) and All count matches" % rows, ("(%d)" % rows) in total, total)
    check("desktop: tabs keep Recruiter directory separate", pg.locator("text=Recruiter directory").count() == 1)
    pg.screenshot(path=SHOTS + "/01-applicants-desktop.png", full_page=True)
    # search by REP ID
    pg.fill("[data-search]", "REP-1087"); pg.keyboard.press("Enter"); pg.wait_for_timeout(700)
    check("desktop: search by REP ID finds exactly that person", pg.locator("[data-row]").count() == 1 and "Jordan" in pg.inner_text("[data-row]"))
    pg.goto(BASE + "/applicants"); pg.wait_for_selector("[data-row]")
    # saved view
    pg.click("[data-view=missing_documents]"); pg.wait_for_timeout(700)
    check("desktop: Missing documents view lists the person with a replacement requested", "Jordan Lee" in pg.inner_text("[data-table=applicants]"))
    pg.click("[data-view=all]"); pg.wait_for_timeout(700)
    # selection + bulk bar
    for n in ("Alex Taylor", "Jordan Lee", "Morgan Rivera"):
        pg.locator("[data-row]", has_text=n).locator("input[type=checkbox]").check()
    check("desktop: bulk bar shows the exact selected count", pg.inner_text("[data-selected-count]").startswith("3 selected"))
    pg.locator("[data-row]", has_text="Alex Taylor").scroll_into_view_if_needed()
    pg.screenshot(path=SHOTS + "/02-selection-bulk-bar.png")
    pg.click("[data-bulk-assign]"); pg.wait_for_selector("[data-affected]")
    check("desktop: bulk dialog states who it affects", pg.inner_text("[data-affected]") == "3 people")
    pg.keyboard.press("Escape")
    # filter change clears the selection
    pg.click("[data-view=new]"); pg.wait_for_timeout(700)
    check("desktop: changing the view clears the selection", pg.locator("[data-bulk]").count() == 0)
    pg.click("[data-view=all]"); pg.wait_for_timeout(700)
    # drawer
    pg.click("text=Alex Taylor"); pg.wait_for_selector("[data-applicant-drawer] [data-save-next]")
    d = pg.inner_text("[data-applicant-drawer]")
    check("desktop: drawer shows REP ID, contact, owner and next step", "REP-1086" in d and "(555) 204-8891" in d and "Next step" in d)
    check("desktop: Text shows as unavailable with the reason", "no text-message sender" in d.lower())
    pg.screenshot(path=SHOTS + "/03-person-drawer.png")
    pg.select_option("[data-next-action]", "request_documents")
    pg.click("[data-save-next]"); pg.wait_for_timeout(800)
    check("desktop: saving the next step is recorded in Activity", "Next step set" in pg.inner_text("[data-applicant-drawer]"))
    pg.keyboard.press("Escape"); pg.wait_for_timeout(500)
    # a person with two applications
    pg.click("text=Taylor Kim"); pg.wait_for_selector("[data-applicant-drawer] [data-app=fiber]")
    check("desktop: one person, two applications in the drawer", pg.locator("[data-applicant-drawer] [data-app]").count() == 2)
    pg.screenshot(path=SHOTS + "/04-drawer-two-applications.png", full_page=False)
    pg.keyboard.press("Escape"); pg.wait_for_timeout(400)
    # onboarding person
    pg.click("text=Riley Brooks"); pg.wait_for_selector("[data-applicant-drawer] [data-start]")
    check("desktop: Mark Started stays off until onboarding is done", pg.locator("[data-start]").is_disabled())
    pg.locator("[data-app=aca]").scroll_into_view_if_needed()
    pg.screenshot(path=SHOTS + "/05-drawer-onboarding.png")
    pg.keyboard.press("Escape")
    # campaign composer from a selection
    pg.goto(BASE + "/applicants?view=new"); pg.wait_for_selector("[data-row]")
    pg.check("[data-select-page]")
    pg.click("[data-bulk-campaign]"); pg.wait_for_selector("[data-purpose]")
    pg.select_option("[data-purpose]", "welcome")
    pg.click("[data-review]"); pg.wait_for_selector("[data-audience-count]")
    cnt = pg.get_attribute("[data-audience-count]", "data-audience-count")
    check("desktop: composer shows the deduplicated audience count (%s)" % cnt, cnt == "3", cnt)
    pg.wait_for_timeout(600)
    pg.screenshot(path=SHOTS + "/06-campaign-composer.png", full_page=True)
    # launch screen (local: no mailbox is connected, so nothing can be emailed)
    disabled = pg.locator("[data-launch]").is_disabled()
    check("desktop: Launch is blocked while the support mailbox isn't connected (local)", disabled)
    check("desktop: no page errors", not errors, errors)
    ctx.close()

    # ── phone ──
    ctx = b.new_context(**p.devices["iPhone 13"])
    ctx.add_init_script(INIT)
    pg = ctx.new_page()
    pg.goto(BASE + "/applicants"); pg.wait_for_selector("[data-row]"); pg.wait_for_timeout(500)
    check("phone: no sideways scrolling", pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"),
          pg.evaluate("[document.documentElement.scrollWidth, window.innerWidth]"))
    pg.screenshot(path=SHOTS + "/07-applicants-phone.png", full_page=True)
    pg.click("text=Jordan Lee"); pg.wait_for_selector("[data-applicant-drawer] [data-save-next]")
    pg.screenshot(path=SHOTS + "/08-drawer-phone.png")
    check("phone: action buttons are at least 44px tall", pg.evaluate(
        "[...document.querySelectorAll('.va-act')].every(e => e.getBoundingClientRect().height >= 44)"))
    ctx.close()
    b.close()

print(json.dumps({"passed": sum(1 for _, ok in R if ok), "failed": [l for l, ok in R if not ok]}))
