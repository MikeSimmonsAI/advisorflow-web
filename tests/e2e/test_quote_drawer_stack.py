"""End-to-end check of the quote drawer on the REAL BookIT backend (FastAPI app,
routers, services, database) and the REAL built frontend - nothing mocked.
Runs locally on a throwaway SQLite database with synthetic families; it is not
production. Opt-in: QUOTE_E2E=1 (needs the frontend built and Playwright)."""
import json
import os
import socket
import subprocess
import threading
import time
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("QUOTE_E2E") != "1", reason="opt-in end-to-end run")

from tests.test_outreach_program import program  # noqa: F401,E402
from tests.test_restland_bookit import _team  # noqa: E402
from tests.test_sci_appointment_setter import setter  # noqa: F401,E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.environ.get("QUOTE_E2E_OUT", "/tmp/quote_e2e")
API, WEB = 8765, 4185
LATER = (date.today() + timedelta(days=21)).isoformat()


def _free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def test_quote_drawer_against_the_real_backend(setter, sample_advisor, db_session):
    import anyio
    import uvicorn
    from playwright.sync_api import sync_playwright
    from sqlalchemy.orm import sessionmaker
    from app.deps import get_db
    from app.main import app
    from app.models.bookit_models import BookitAudit, BookitQuote, BookitSale
    from app.models.program_models import HandoffSheetRow, ProgramConversation
    from app.services.auth_service import create_access_token

    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    admin = setter["admin"]
    pol = json.loads(prog.booking_policy_json)
    pol["bookit"] = {"live": True}
    prog.booking_policy_json = json.dumps(pol)
    db.commit()
    owner_of = {r.row_id: r.assigned_to for r in db.query(HandoffSheetRow).filter_by(organization_id=org.id)}
    appt = other                                               # the past visit: no visit booked ahead
    pick = "Ann" if owner_of[appt.id] != "Ann" else "Bob"      # NOT the appointment's advisor
    token = create_access_token(admin, db)

    Session = sessionmaker(bind=db_session.get_bind())

    def _db():
        s = Session()
        try:
            yield s
        finally:
            s.close()
    app.dependency_overrides[get_db] = _db

    @app.on_event("startup")
    async def _one_at_a_time():                               # one SQLite connection: serialize requests
        anyio.to_thread.current_default_thread_limiter().total_tokens = 1

    assert _free(API) and _free(WEB)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=API, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    web = subprocess.Popen(["npx", "vite", "preview", "--port", str(WEB), "--strictPort"], cwd=ROOT + "/frontend",
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.makedirs(OUT, exist_ok=True)
    log = []
    try:
        for _ in range(60):
            if not _free(API) and not _free(WEB):
                break
            time.sleep(0.5)

        def to_local(route):
            url = route.request.url
            for host in ("https://advisorflow-backend.onrender.com", "https://api.evosyspro.live"):
                if url.startswith(host):
                    url = "http://127.0.0.1:%d" % API + url[len(host):]
            r = route.fetch(url=url)
            route.fulfill(response=r, headers={**r.headers, "access-control-allow-origin": "*"})

        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1500, "height": 950})
            pg.add_init_script("localStorage.setItem('af_token', %r); localStorage.setItem('af_user', %r);"
                               % (token, json.dumps({"id": admin.id, "email": admin.email, "full_name": admin.full_name,
                                                     "role": admin.role, "organization_id": org.id})))
            pg.route("**/advisorflow-backend.onrender.com/**", to_local)
            pg.route("**/api.evosyspro.live/**", to_local)
            url = "http://localhost:%d/program/restland-bookit/appointments?open=%s" % (WEB, appt.id)
            pg.goto(url)
            pg.wait_for_selector(".bk-havenee", timeout=20000)
            pg.locator(".bk-panel .pb").evaluate("e => e.scrollTop = document.querySelector('.bk-havenee').offsetTop - 10")

            def drawer(item_label):
                pg.get_by_label("Details for " + item_label).click()
                pg.wait_for_selector(".bk-qd")

            def save():
                pg.locator(".bk-qd footer button:has-text('Save details')").click()
                pg.wait_for_selector(".bk-qd .bk-saveres", timeout=15000)
                pg.wait_for_timeout(300)
                return pg.locator(".bk-qd .bk-saveres").inner_text()

            def close():
                pg.once("dialog", lambda d: d.accept())
                pg.locator(".bk-qd .bk-x").click()
                pg.wait_for_timeout(300)

            # 1. Vault: offered, not sold, assigned to someone other than the appointment's advisor
            drawer("Vault")
            pg.locator(".bk-qd .bk-qd-q label:has-text('No')").first.click()          # staged ownership
            pg.locator(".bk-seg2").nth(0).locator("button:has-text('Yes')").click()
            pg.fill("#q-offer_name", "E2E standard vault")
            pg.fill("#q-quoted_amount", "2,495.00")
            pg.locator(".bk-seg2").nth(1).locator("button:has-text('No')").click()
            pg.select_option("#q-reason", "Price / budget")
            pg.fill("#q-target_amount", "2100")
            pg.fill("#q-follow_up_on", LATER)
            pg.select_option("#q-assigned_advisor", pick)
            log.append(("vault save", save()))
            pg.screenshot(path=OUT + "/e2e-vault-saved.png")
            # 2. reprice: a new revision, original kept
            pg.fill("#q-quoted_amount", "2,295.00")
            log.append(("vault reprice", save()))
            close()
            # 3. Memorial: sold
            drawer("Memorial / marker")
            pg.locator(".bk-seg2").nth(0).locator("button:has-text('Yes')").click()
            pg.fill("#q-offer_name", "E2E bronze marker")
            pg.fill("#q-quoted_amount", "3000")
            pg.locator(".bk-seg2").nth(1).locator("button:has-text('Yes')").click()
            pg.fill("#q-final_amount", "2850")
            pg.fill("#q-sale_date", date.today().isoformat())
            log.append(("memorial sold", save()))
            log.append(("memorial saved again", save()))                               # retry / double click
            pg.screenshot(path=OUT + "/e2e-memorial-sold.png")
            close()
            # 4. refresh: everything comes back from the database
            pg.reload()
            pg.wait_for_selector(".bk-havenee", timeout=20000)
            pg.locator(".bk-panel .pb").evaluate("e => e.scrollTop = document.querySelector('.bk-havenee').offsetTop - 10")
            rows = pg.evaluate("[...document.querySelectorAll('.bk-hn tbody tr')].map(r => [r.cells[0].innerText, r.cells[2].innerText.replace(/\\n/g,' '), (r.querySelector('input:checked')?.parentElement.innerText)||''])")
            log.append(("after refresh", rows))
            pg.screenshot(path=OUT + "/e2e-after-refresh.png")
            drawer("Vault")
            hist = pg.locator(".bk-qh-btn").all_inner_texts()
            log.append(("vault history after refresh", hist))
            pg.locator(".bk-qd-body").evaluate("e => e.scrollTop = e.scrollHeight")
            pg.screenshot(path=OUT + "/e2e-vault-history-after-refresh.png")
            close()
            # 5. Sales & Revenue shows the sale once, with the final amount
            pg.goto("http://localhost:%d/program/restland-bookit/sales" % WEB)
            pg.wait_for_selector(".bk-table, .bk-empty", timeout=20000)
            pg.wait_for_timeout(800)
            sales_ui = pg.evaluate("[...document.querySelectorAll('.bk-table tbody tr')].map(r => r.innerText.replace(/\\t/g,' | '))")
            log.append(("sales page rows", sales_ui))
            log.append(("sales page headline", pg.locator(".bk-hero h2").first.inner_text()))
            pg.screenshot(path=OUT + "/e2e-sales.png")
            b.close()
    finally:
        web.terminate()
        server.should_exit = True
        th.join(timeout=10)
        app.dependency_overrides.clear()

    # ── what is actually in the database ─────────────────────────────────────
    db.expire_all()
    vault = db.query(BookitQuote).filter_by(appointment_id=appt.id, item="vault").order_by(BookitQuote.revision).all()
    memo = db.query(BookitQuote).filter_by(appointment_id=appt.id, item="memorial").all()
    sales_rows = db.query(BookitSale).filter_by(appointment_id=appt.id).all()
    fu_rows = db.query(HandoffSheetRow).filter(HandoffSheetRow.organization_id == org.id,
                                               HandoffSheetRow.row_id.like("FU-%"),
                                               HandoffSheetRow.lead_id == appt.lead_id).all()
    convs = db.query(ProgramConversation).filter_by(lead_id=appt.lead_id).all()
    facts = {"vault revisions": [(q.revision, q.quoted_cents, q.current, q.state) for q in vault],
             "memorial": [(q.revision, q.quoted_cents, q.final_cents, q.sale_id) for q in memo],
             "sales": [(s.id, s.net_cents, s.status) for s in sales_rows],
             "follow-up rows": [(r.row_id, r.assigned_to) for r in fu_rows], "conversations": len(convs),
             "picked advisor": pick, "appointment advisor": owner_of[appt.id],
             "quote audit rows": db.query(BookitAudit).filter_by(entity="quote").count()}
    with open(OUT + "/e2e-results.json", "w") as f:
        json.dump({"ui": log, "db": facts}, f, indent=2, default=str)
    print(json.dumps({"ui": log, "db": facts}, indent=2, default=str))
    assert [(r[1], r[2]) for r in facts["vault revisions"]] == [(249500, False), (229500, True)]
    assert len(sales_rows) == 1 and sales_rows[0].net_cents == 285000
    assert memo and memo[-1].quoted_cents == 300000 and memo[-1].final_cents == 285000
    assert len(fu_rows) == 1 and fu_rows[0].assigned_to == pick
    assert len(convs) == 1
    # the chosen advisor (not the appointment's advisor) has it on their own list
    from app.services.bookit import core
    from app.services.programs import team_board as TB
    mine_fu = [f["id"] for f in TB.work(db, prog, person=pick)["follow_ups"]]
    theirs = [f["id"] for f in TB.work(db, prog, person=owner_of[appt.id])["follow_ups"]]
    assert fu_rows[0].row_id in mine_fu and fu_rows[0].row_id not in theirs
    ui = dict(log)
    assert sum("$2,850" in r for r in ui["sales page rows"]) == 1 and len(ui["sales page rows"]) == 1
