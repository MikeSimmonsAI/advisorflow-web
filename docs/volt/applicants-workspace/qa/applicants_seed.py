"""Local-only synthetic people for the Applicants workspace screenshots.
Every person uses an @example.test address. Drives the real API.
usage: DATABASE_URL=... python3 applicants_seed.py http://127.0.0.1:8011"""
import json
import sys
import uuid
from datetime import datetime, timedelta

import requests

API = sys.argv[1].rstrip("/")
SLUG = "volt-marketing"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
HIRING = {"city": "Dallas", "state": "TX", "zip_code": "75201", "preferred_regions": "North Texas",
          "earliest_start": "2026-12-08", "availability": {"types": ["full_time"], "notes": ""},
          "work_history": [{"employer": "Example Retail", "title": "Sales associate", "start": "2023-01", "end": "",
                            "current": True, "summary": "Opened accounts."}],
          "no_experience": False, "relevant_experience": "Community outreach.", "additional_info": ""}
ANS = {"aca": {"outreach_experience": "yes", "relevant_experience": "Customer service", "comfortable_explaining": "yes",
               "languages": "English"},
       "fiber": {"earliest_departure": "2026-12-08", "time_away": "1_3_months", "drivers_license": "yes",
                 "transportation": "yes", "smartphone": "yes", "d2d_experience": "yes", "products_sold": "Fiber",
                 "d2d_duration": "1_2y", "recent_company": "Example Door Co", "results": "30 sales in 6 weeks",
                 "motivation": "Measurable goals.", "persistence": "Kept knocking.", "coaching_response": "Try it next door.",
                 "homeowner_comfort": "very", "commitment": "yes"}}


def staff_headers():
    from app.deps import SessionLocal
    from app.models.models import User
    from app.services.auth_service import create_access_token
    db = SessionLocal()
    u = db.query(User).filter(User.email == "volt.staff@example.test").one()
    h = {"Authorization": "Bearer " + create_access_token(u, db)}
    org = db.execute(__import__("sqlalchemy").text("select organization_id from volt_programs where slug='volt-marketing'")).scalar()
    db.close()
    return h, org, u.id


H, ORG, STAFF_ID = staff_headers()
OPS = "%s/volt/ops/%s" % (API, ORG)


def ok(r):
    assert r.status_code == 200, (r.status_code, r.text[:400])
    return r.json()


def register(first, last, phone, project="aca"):
    body = {"first_name": first, "last_name": last, "email": "%s.%s.%s@example.test" % (first.lower(), last.lower(), uuid.uuid4().hex[:4]),
            "phone": phone, "date_of_birth": "1992-04-11", "password": "Volt-Local-2026!", "project_key": project}
    out = ok(requests.post("%s/volt/public/%s/register" % (API, SLUG), json=body))
    return {"tok": {"Authorization": "Bearer " + out["access_token"]}, "serial": out["rep"]["rep_id"], "app": out["application_id"], "project": project}


def fill(p, app=None, project=None):
    app, project = app or p["app"], project or p["project"]
    ok(requests.put("%s/volt/rep/%s/hiring-profile" % (API, SLUG), headers=p["tok"], json=HIRING))
    ok(requests.put("%s/volt/rep/%s/applications/%s/answers" % (API, SLUG, app), headers=p["tok"], json={"answers": ANS[project]}))


def upload(p, app=None):
    ok(requests.post("%s/volt/rep/%s/documents" % (API, SLUG), headers=p["tok"],
                     data={"doc_key": "experience_summary", "upload_key": uuid.uuid4().hex, "application_id": app or p["app"]},
                     files={"file": ("experience.pdf", PDF, "application/pdf")}))


def submit(p, app=None):
    ok(requests.post("%s/volt/rep/%s/applications/%s/submit" % (API, SLUG, app or p["app"]), headers=p["tok"]))


def docs_accept(serial):
    from app.deps import SessionLocal
    from app.models.volt_models import VoltDocument
    db = SessionLocal()
    ids = [d.id for d in db.query(VoltDocument).filter(VoltDocument.rep_serial == serial).all()]
    db.close()
    for i in ids:
        ok(requests.post("%s/documents/%s/review" % (OPS, i), headers=H, json={"status": "accepted"}))


def approve(app):
    ok(requests.post("%s/applications/%s/status" % (OPS, app), headers=H, json={"status": "approved"}))


def work(serial, **kw):
    ok(requests.patch("%s/applicants/%d/work" % (OPS, serial), headers=H, json=kw))


def due(days):
    return (datetime.utcnow() + timedelta(days=days)).date().isoformat()


# The project required documents (staff configured) - make sure one exists locally.
from app.deps import SessionLocal  # noqa: E402
from app.models.volt_models import VoltProject  # noqa: E402
db = SessionLocal()
for pr in db.query(VoltProject).filter(VoltProject.organization_id == ORG, VoltProject.key.in_(["aca", "fiber"])).all():
    if not json.loads(pr.required_docs or "[]"):
        pr.required_docs = json.dumps([{"key": "experience_summary", "label": "Experience summary"}])
db.commit()
db.close()

people = {}
a = register("Alex", "Taylor", "(555) 204-8891"); people["alex"] = a
work(a["serial"], assigned_user_id=STAFF_ID, next_action="complete_application", next_action_due=due(0))
j = register("Jordan", "Lee", "(555) 318-7764", "fiber"); fill(j); upload(j); submit(j); people["jordan"] = j
from app.models.volt_models import VoltDocument  # noqa: E402
db = SessionLocal(); d = db.query(VoltDocument).filter(VoltDocument.rep_serial == j["serial"]).first(); did = d.id; db.close()
ok(requests.post("%s/documents/%s/review" % (OPS, did), headers=H, json={"status": "replace", "reason": "Page 2 is missing"}))
work(j["serial"], assigned_user_id=STAFF_ID, next_action="request_documents", next_action_due=due(-1), log_contact="call", contact_note="Asked for page 2")
m = register("Morgan", "Rivera", "(555) 721-4590"); fill(m); upload(m); submit(m); docs_accept(m["serial"]); approve(m["app"]); people["morgan"] = m
work(m["serial"], next_action="invite_interview", next_action_due=due(1))
c = register("Casey", "Brown", "(555) 609-3347", "fiber"); fill(c); upload(c); submit(c); docs_accept(c["serial"]); approve(c["app"]); people["casey"] = c
ok(requests.post("%s/applications/%s/scheduling" % (OPS, c["app"]), headers=H, json={"stage": "interview"}))
start = (datetime.utcnow() + timedelta(days=3)).date().isoformat() + "T11:00"
fiber_id = None
db = SessionLocal(); fiber_id = db.query(VoltProject).filter_by(organization_id=ORG, key="fiber").one().id; aca_id = db.query(VoltProject).filter_by(organization_id=ORG, key="aca").one().id; db.close()
s = ok(requests.post("%s/sessions" % OPS, headers=H, json={"kind": "interview", "project_id": fiber_id, "starts_local": start,
                                                             "timezone": "America/Chicago", "duration_minutes": 30,
                                                             "join_url": "https://us02web.zoom.us/j/81234567890?pwd=abc",
                                                             "capacity": 4, "booking_open": True, "title": "Fiber interview"}))
ok(requests.post("%s/volt/rep/%s/applications/%s/zoom-booking" % (API, SLUG, c["app"]), headers=c["tok"], json={"session_id": s["id"]}))
work(c["serial"], assigned_user_id=STAFF_ID, next_action="conduct_interview", next_action_due=due(3))
r = register("Riley", "Brooks", "(555) 447-9912"); fill(r); upload(r); submit(r); docs_accept(r["serial"]); approve(r["app"]); people["riley"] = r
ok(requests.post("%s/applicants/%d/applications/%s/outcome" % (OPS, r["serial"], r["app"]), headers=H,
                 json={"outcome": "move_forward", "note": "Great interview"}))
work(r["serial"], assigned_user_id=STAFF_ID, next_action="onboarding", next_action_due=due(2))
# One person with BOTH applications.
t = register("Taylor", "Kim", "(555) 830-1177"); fill(t); upload(t); submit(t); people["taylor"] = t
t2 = ok(requests.post("%s/volt/rep/%s/applications" % (API, SLUG), headers=t["tok"], json={"project_key": "fiber"}))
fill(t, t2["id"], "fiber")
q = register("Quinn", "Ortiz", "(555) 112-0456"); fill(q); people["quinn"] = q
work(q["serial"], next_action="follow_up", next_action_due=due(-3))
for first, last, ph in (("Sam", "Nguyen", "(555) 300-1201"), ("Drew", "Patel", "(555) 300-1202")):
    people[first.lower()] = register(first, last, ph)

# These local synthetic people stand in for real applicants on screen.
db = SessionLocal()
from app.models.volt_models import VoltRep  # noqa: E402
for rep in db.query(VoltRep).filter(VoltRep.serial.in_([p["serial"] for p in people.values()])).all():
    rep.is_test = False
db.commit(); db.close()
print(json.dumps({k: v["serial"] for k, v in people.items()}))
