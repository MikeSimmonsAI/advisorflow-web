"""End-to-end check of My Day + Front Desk Walk-In on the REAL BookIT backend (FastAPI app,
routers, services, database) and the REAL built frontend - nothing mocked.
Runs locally on a throwaway SQLite database with synthetic families; it is not
production. Opt-in: WALKIN_E2E=1 (needs the frontend built and Playwright)."""
import json
import os
import socket
import subprocess
import threading
import time
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("WALKIN_E2E") != "1", reason="opt-in end-to-end run")

from tests.test_outreach_program import program  # noqa: F401,E402
from tests.test_restland_bookit import _team  # noqa: E402
from tests.test_sci_appointment_setter import setter  # noqa: F401,E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.environ.get("WALKIN_E2E_OUT", "/tmp/walkin_e2e")
API, WEB = 8766, 4186
LATER = (date.today() + timedelta(days=21)).isoformat()


def _free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0



def _serve(db_session):
    import anyio
    import uvicorn
    from sqlalchemy.orm import sessionmaker
    from app.deps import get_db
    from app.main import app
    Session = sessionmaker(bind=db_session.get_bind())

    def _db():
        s = Session()
        try:
            yield s
        finally:
            s.close()
    app.dependency_overrides[get_db] = _db

    @app.on_event("startup")
    async def _one_at_a_time():
        anyio.to_thread.current_default_thread_limiter().total_tokens = 1
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=API, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    web = subprocess.Popen(["npx", "vite", "preview", "--port", str(WEB), "--strictPort"], cwd=ROOT + "/frontend",
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if not _free(API) and not _free(WEB):
            break
        time.sleep(0.5)
    return app, server, th, web


def test_walk_in_against_the_real_backend(setter, sample_advisor, db_session):
    from playwright.sync_api import sync_playwright
    from app.services.auth_service import hash_password
    from app.models.bookit_models import BookitLovedOne, BookitWalkIn
    from app.models.models import Lead, User
    from app.models.program_models import HandoffSheetRow, ProgramConversation, ProgramTeamMember
    from app.services.auth_service import create_access_token

    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    admin = setter["admin"]
    pol = json.loads(prog.booking_policy_json)
    pol["bookit"] = {"live": True}
    prog.booking_policy_json = json.dumps(pol)
    ann_user = User(organization_id=org.id, email="ann.fsa@example.com", password_hash=hash_password("x-Test-123!"),
                    full_name="Ann Testadvisor", role="advisor", must_change_password=False)
    db.add(ann_user)
    db.flush()
    db.query(ProgramTeamMember).filter_by(organization_id=org.id, name="Ann").one().user_id = ann_user.id
    db.commit()
    tokens = {"mgr": (create_access_token(admin, db), admin), "ann": (create_access_token(ann_user, db), ann_user)}
    assert _free(API) and _free(WEB)
    app, server, th, web = _serve(db_session)
    os.makedirs(OUT, exist_ok=True)
    log = []

    def to_local(route):
        url = route.request.url
        for host in ("https://advisorflow-backend.onrender.com", "https://api.evosyspro.live"):
            if url.startswith(host):
                url = "http://127.0.0.1:%d" % API + url[len(host):]
        r = route.fetch(url=url)
        route.fulfill(response=r, headers={**r.headers, "access-control-allow-origin": "*"})

    def page(b, who, vw):
        tok, u = tokens[who]
        pg = b.new_page(viewport=vw)
        pg.add_init_script("localStorage.setItem('af_token', %r); localStorage.setItem('af_user', %r);"
                           % (tok, json.dumps({"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role,
                                               "organization_id": org.id})))
        pg.route("**/advisorflow-backend.onrender.com/**", to_local)
        pg.route("**/api.evosyspro.live/**", to_local)
        return pg

    base = "http://localhost:%d/program/restland-bookit" % WEB
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            # ── 1. an FSA (advisor login, not owner/admin) records a visit ──────────
            pg = page(b, "ann", {"width": 1500, "height": 950})
            pg.goto(base + "/")
            pg.wait_for_selector(".bk-md-grid", timeout=20000)
            pg.screenshot(path=OUT + "/myday-empty-desktop.png")
            log.append(("empty state", pg.locator(".bk-md-walk").inner_text()))
            pg.get_by_role("button", name="Front Desk Walk-In").click()
            pg.wait_for_selector("#wi-first_name")
            log.append(("focus on open", pg.evaluate("document.activeElement.id")))
            pg.screenshot(path=OUT + "/walkin-form-empty-desktop.png")
            # invalid phone -> feedback, values kept
            pg.keyboard.type("Angela")
            pg.keyboard.press("Tab"); pg.keyboard.type("Testvisitor")
            pg.keyboard.press("Tab"); pg.keyboard.type("214-55")
            pg.fill("#wi-dn-0", "Robert Testvisitor")
            pg.select_option("#wi-rel-0", "Daughter")
            pg.fill("#wi-g-0", "Garden of Faith")
            pg.fill("#wi-section-0", "12"); pg.fill("#wi-lot-0", "84"); pg.fill("#wi-space-0", "2")
            pg.get_by_role("button", name="Save Customer & Visit").click()
            pg.wait_for_selector("#wi-e-mobile", timeout=10000)
            log.append(("invalid phone", pg.locator("#wi-e-mobile").inner_text(), pg.input_value("#wi-dn-0")))
            pg.screenshot(path=OUT + "/walkin-invalid-phone.png")
            pg.fill("#wi-mobile", "(214) 555-0148")
            pg.get_by_role("button", name="Add another loved one").click()
            pg.fill("#wi-dn-1", "Mary Testvisitor"); pg.select_option("#wi-rel-1", "Grandchild"); pg.fill("#wi-g-1", "Garden of Peace")
            pg.select_option("#wi-other_spaces", "unsure")
            pg.select_option("#wi-nearby_interest", "maybe_later")
            pg.fill("#wi-notes", "Asked where her father rests.")
            log.append(("assigned locked for FSA", pg.locator("#wi-assigned_advisor").is_disabled(), pg.input_value("#wi-assigned_advisor")))
            pg.screenshot(path=OUT + "/walkin-form-filled-desktop.png", full_page=True)
            # a real double click: two clicks in the same instant
            pg.evaluate("(() => { const b=[...document.querySelectorAll('.bk-wi-foot button')].find(x => x.innerText.includes('Save Customer')); b.click(); b.click() })()")
            pg.wait_for_selector(".bk-flashbar", timeout=15000)
            log.append(("confirmation", pg.locator(".bk-flashbar").inner_text()))
            pg.wait_for_selector(".bk-walklist li", timeout=10000)
            pg.screenshot(path=OUT + "/myday-after-save-desktop.png")
            pg.reload()
            pg.wait_for_selector(".bk-walklist li", timeout=20000)
            log.append(("recent after refresh", pg.locator(".bk-walklist").inner_text()))
            pg.locator(".bk-walklist button").first.click()
            pg.wait_for_selector(".bk-visit", timeout=15000)
            log.append(("family visits", pg.locator(".bk-visit").first.inner_text()))
            pg.screenshot(path=OUT + "/family-visits.png")
            pg.goto(base + "/families")
            pg.wait_for_selector(".bk-fam", timeout=20000)
            pg.select_option("select[aria-label='Garden']", "Garden of Peace")
            pg.wait_for_timeout(800)
            log.append(("families filtered by garden", pg.locator(".bk-fam tbody").inner_text()))
            pg.screenshot(path=OUT + "/families-garden-filter.png")
            # repeat visit by mobile links to the same family
            pg.goto(base + "/walk-in")
            pg.wait_for_selector("#wi-first_name")
            pg.fill("#wi-first_name", "Angela"); pg.fill("#wi-last_name", "Testvisitor"); pg.fill("#wi-mobile", "2145550148")
            pg.fill("#wi-g-0", "Garden of Faith")
            pg.get_by_role("button", name="Save Customer & Visit").click()
            pg.wait_for_selector(".bk-flashbar", timeout=15000)
            log.append(("repeat visit", pg.locator(".bk-flashbar").inner_text()))
            # cancel with typed data asks first; dismiss keeps the form
            pg.goto(base + "/walk-in")
            pg.wait_for_selector("#wi-first_name")
            pg.fill("#wi-first_name", "Draft")
            pg.once("dialog", lambda d: (log.append(("cancel prompt", d.message)), d.dismiss()))
            pg.get_by_role("button", name="Cancel").click()
            pg.wait_for_timeout(300)
            log.append(("still on form after dismiss", pg.input_value("#wi-first_name")))
            # mobile
            pm = page(b, "ann", {"width": 390, "height": 844})
            pm.goto(base + "/")
            pm.wait_for_selector(".bk-md-grid", timeout=20000)
            pm.screenshot(path=OUT + "/myday-mobile.png")
            pm.screenshot(path=OUT + "/myday-mobile-full.png", full_page=True)
            log.append(("mobile width", pm.evaluate("[document.documentElement.scrollWidth, innerWidth]")))
            pm.goto(base + "/walk-in")
            pm.wait_for_selector("#wi-first_name")
            pm.screenshot(path=OUT + "/walkin-form-mobile.png")
            pm.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            pm.wait_for_timeout(300)
            pm.screenshot(path=OUT + "/walkin-form-mobile-bottom.png")
            log.append(("mobile form", pm.evaluate("(() => { const f=document.querySelector('.bk-wi-foot').getBoundingClientRect(); const nav=document.querySelector('.bk-bottom')?.getBoundingClientRect(); const last=document.querySelector('.bk-wi-when').getBoundingClientRect(); return {footTop: Math.round(f.top), footBottom: Math.round(f.bottom), navTop: nav ? Math.round(nav.top) : null, lastBottom: Math.round(last.bottom), width: [document.documentElement.scrollWidth, innerWidth]} })()")))
            # ── 2. management: Save & Create Follow-Up for a chosen advisor ─────────
            pk = page(b, "mgr", {"width": 1500, "height": 950})
            pk.goto(base + "/walk-in")
            pk.wait_for_selector("#wi-first_name", timeout=20000)
            pk.fill("#wi-first_name", "Lee"); pk.fill("#wi-last_name", "Testfamily")
            pk.check("text=Visitor declined to share a mobile or email")
            pk.fill("#wi-dn-0", "Pat Testfamily")
            pk.select_option("#wi-assigned_advisor", "Bob")
            pk.fill("#wi-follow_up_on", (date.today() + timedelta(days=5)).isoformat())
            pk.get_by_role("button", name="Save & Create Follow-Up").click()
            pk.wait_for_selector(".bk-flashbar", timeout=15000)
            log.append(("follow-up confirmation", pk.locator(".bk-flashbar").inner_text()))
            pk.screenshot(path=OUT + "/myday-manager-after-followup.png")
            b.close()
    finally:
        web.terminate()
        server.should_exit = True
        th.join(timeout=10)
        app.dependency_overrides.clear()

    db.expire_all()
    ang = db.query(Lead).filter(Lead.organization_id == org.id, Lead.phone == "+12145550148").all()
    visits = db.query(BookitWalkIn).filter_by(organization_id=org.id).order_by(BookitWalkIn.created_at).all()
    lee = db.query(Lead).filter_by(organization_id=org.id, first_name="Lee", last_name="Testfamily").one()
    fu = db.query(HandoffSheetRow).filter(HandoffSheetRow.row_id.like("FU-%"), HandoffSheetRow.lead_id == lee.id).all()
    facts = {"angela leads": len(ang), "visits": [(v.lead_id == ang[0].id, v.assisted_by, v.assigned_advisor, v.match_status,
                                                   v.other_spaces, v.nearby_interest, v.permission_status) for v in visits],
             "loved ones": [(l.deceased_name, l.relationship, l.garden, l.section, l.lot, l.space)
                            for l in db.query(BookitLovedOne).order_by(BookitLovedOne.created_at, BookitLovedOne.position)],
             "angela permissions": (ang[0].allow_sms, ang[0].allow_email, ang[0].allow_voice),
             "lee phone": lee.phone, "lee follow-ups": [(r.row_id, r.assigned_to) for r in fu],
             "lee conversations": db.query(ProgramConversation).filter_by(lead_id=lee.id).count()}
    with open(OUT + "/e2e-results.json", "w") as f:
        json.dump({"ui": log, "db": facts}, f, indent=2, default=str)
    print(json.dumps({"ui": log, "db": facts}, indent=2, default=str))
    assert len(ang) == 1
    assert len([v for v in visits if v.lead_id == ang[0].id]) == 2                     # double click = 1, repeat = +1
    assert facts["angela permissions"] == (None, None, None)
    assert lee.phone is None and len(fu) == 1 and fu[0].assigned_to == "Bob" and facts["lee conversations"] == 1
