"""Local-only seed for the Instagram outreach screenshots (synthetic handles).
usage: DATABASE_URL=sqlite:////tmp/igqa.db JWT_SECRET=... python3 ig_seed.py <token_out>"""
import sys

import app.main  # noqa: F401  (registers every model)

from app.deps import SessionLocal
from app.models.models import Base, User
from app.services.auth_service import create_access_token, hash_password
from app.services.volt import ig_outreach as IG
from app.services.volt import seed

db = SessionLocal()
Base.metadata.create_all(bind=db.get_bind())
res = seed.ensure(db)
db.commit()
org_id = res["organization_id"]
u = db.query(User).filter(User.email == "owner-local@example.test").first()
if u is None:
    u = User(organization_id=None, email="owner-local@example.test", full_name="Owner (local)",
             password_hash=hash_password("Pass12345!"), role="god_admin", is_active=True, must_change_password=False)
    db.add(u)
    db.commit()
IG.import_handles(db, org_id, u.id, "\n".join([
    "fiber_rep_demo1, Kyle Demo", "@d2d.closer.demo, Arda Example", "https://www.instagram.com/knock_demo_3/",
    "summer_sales_demo, Isabel Sample", "doorpro_demo5", "fiberking_demo6, Marcus Test", "canvass_demo7",
    "solar_knocker_demo8, Jordan Example", "travelcrew_demo9", "roofrep_demo10, Nick Sample",
    "blitz_demo11", "teamlead_demo12, Sean Example"]), "Sample list (local)")
db.commit()
print(org_id)
open(sys.argv[1], "w").write(create_access_token(u, db))
