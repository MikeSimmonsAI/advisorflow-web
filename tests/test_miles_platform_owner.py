"""Miles for the owner's REGULAR login, set up the way production has it.

Production (checked 2026-12-16): platform@evosyspro.live is an org_admin whose
home org is EVO Integrated Solutions LLC (slug evo-integrated-solutions-llc,
the built-in Wholesale host) and who holds the named Wholesale seat
(product membership "wholesale"), plus org_admin seats on the customer
workspaces. That combination puts every request without a workspace header
under the Wholesale lock (program_experience.enforce), which refused
/jarvis/* with 403 "This workspace runs Wholesale" - so /jarvis showed
not-found even though /auth/my-contexts said jarvis: true.
"""

from app.models.models import Organization, User
from app.models.sales_models import Membership
from app.services.auth_service import create_access_token, hash_password

EVO_SLUG = "evo-integrated-solutions-llc"


def _org(db, name, slug):
    o = db.query(Organization).filter(Organization.slug == slug).first()
    if o is None:
        o = Organization(name=name, slug=slug, plan="standard")
        db.add(o)
        db.commit()
    return o


def _login(db, email, role, org, product_seats=(), customer_orgs=()):
    u = User(organization_id=org.id, email=email, password_hash=hash_password("Pass1234!"),
             full_name="Mike Simmons", role=role, must_change_password=False)
    db.add(u)
    db.commit()
    for p in product_seats:
        db.add(Membership(user_id=u.id, scope_type="product", scope_id=p, role="member", is_active=True))
    for o in customer_orgs:
        db.add(Membership(user_id=u.id, scope_type="customer_org", scope_id=o.id, role="org_admin", is_active=True))
    db.commit()
    return {"Authorization": "Bearer %s" % create_access_token(u, db)}


def _world(db):
    evo = _org(db, "EVO Integrated Solutions LLC", EVO_SLUG)
    restland = _org(db, "Restland Cemetery and Funeral Home", "restland-miles-test")
    return evo, restland


def test_regular_platform_login_opens_miles(client, db_session):
    evo, restland = _world(db_session)
    h = _login(db_session, "platform@evosyspro.live", "org_admin", evo,
               product_seats=("wholesale",), customer_orgs=(evo, restland))
    assert client.get("/auth/my-contexts", headers=h).json().get("jarvis") is True
    r = client.get("/jarvis/access", headers=h)
    assert r.status_code == 200, r.text            # was 403 "This workspace runs Wholesale"
    assert r.json()["allowed"] is True
    b = client.get("/jarvis/brief", headers=h)
    assert b.status_code == 200 and b.json()["text"]
    # Same answer while a customer workspace is selected (what the browser may send).
    hw = dict(h, **{"X-Workspace-Id": restland.id})
    assert client.get("/jarvis/access", headers=hw).status_code == 200


def test_wholesale_lock_still_holds_for_everything_else(client, db_session):
    """The fix exempts Miles only: other non-Wholesale screens stay locked."""
    evo, restland = _world(db_session)
    h = _login(db_session, "platform@evosyspro.live", "org_admin", evo,
               product_seats=("wholesale",), customer_orgs=(evo, restland))
    r = client.get("/leads/", headers=h)
    assert r.status_code == 403 and "Wholesale" in r.json().get("detail", "")


def test_other_wholesale_admin_still_denied(client, db_session):
    evo, restland = _world(db_session)
    h = _login(db_session, "wholesale-admin@example.test", "org_admin", evo,
               product_seats=("wholesale",), customer_orgs=(evo, restland))
    assert client.get("/auth/my-contexts", headers=h).json().get("jarvis") is False
    for method, path in (("get", "/jarvis/access"), ("get", "/jarvis/brief"),
                         ("post", "/jarvis/ask"), ("post", "/jarvis/avatar/session")):
        kw = {"json": {"message": "hi"}} if path == "/jarvis/ask" else {}
        assert getattr(client, method)(path, headers=h, **kw).status_code == 403, path


def test_unrelated_org_admin_still_denied(client, db_session):
    _, restland = _world(db_session)
    h = _login(db_session, "admin@restland.test", "org_admin", restland, customer_orgs=(restland,))
    assert client.get("/auth/my-contexts", headers=h).json().get("jarvis") is False
    assert client.get("/jarvis/access", headers=h).status_code == 403
