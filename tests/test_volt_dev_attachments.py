# -*- coding: utf-8 -*-
"""VOLT development requests can carry files (photos, logos, screenshots,
documents) that reach Claude with the job (DEV-7)."""
import base64
import hashlib
import importlib.util
import json
import os

from app.models.volt_models import VoltDevAttachment, VoltDevJob
from tests.test_volt_dev_relay import H, _base, _next, _submit, dev  # noqa: F401  (fixture import)
from tests.test_volt_recruiting import volt  # noqa: F401  (fixture import)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def _files(*pairs):
    return [("files", (name, data, "application/octet-stream")) for name, data in pairs]


def test_submit_with_files_attaches_before_the_runner_can_start(dev):
    c, db = dev["c"], dev["db"]
    r = c.post(_base(dev) + "/jobs/with-files", headers=H(db, dev["staff"]),
               data={"title": "Hero photo", "request": "Use the attached photo as the VOLT home page hero image."},
               files=_files(("Team Photo (1).JPG", JPG), ("logo.png", PNG)))
    assert r.status_code == 200, r.text
    j = r.json()
    assert [a["filename"] for a in j["attachments"]] == ["team-photo-1.jpg", "logo.png"]
    assert {a["content_type"] for a in j["attachments"]} == {"image/jpeg", "image/png"}
    # The runner receives the files, intact, with the job.
    w = _next(dev).json()
    assert w["action"] == "code"
    got = {a["filename"]: base64.b64decode(a["data_b64"]) for a in w["job"]["attachments"]}
    assert got == {"team-photo-1.jpg": JPG, "logo.png": PNG}
    assert all(hashlib.sha256(got[a["filename"]]).hexdigest() == a["sha256"] for a in w["job"]["attachments"])
    # While Claude works on it, files can't change.
    r = c.post(_base(dev) + "/jobs/%s/files" % j["ref"], headers=H(db, dev["staff"]), files=_files(("x.png", PNG)))
    assert r.status_code == 409


def test_files_on_a_failed_request_then_retry(dev):
    c, db = dev["c"], dev["db"]
    j = _submit(dev, dev["staff"]).json()
    _next(dev)
    job = db.query(VoltDevJob).filter_by(id=j["id"]).one()
    job.status, job.lease_run_id = "failed", None
    db.commit()
    r = c.post(_base(dev) + "/jobs/%s/files" % j["ref"], headers=H(db, dev["collab"]), files=_files(("shot.png", PNG)))
    assert r.status_code == 200 and r.json()["can"]["attach"] is True
    fid = r.json()["attachments"][0]["id"]
    d = c.get(_base(dev) + "/jobs/%s/files/%s" % (j["ref"], fid), headers=H(db, dev["collab"]))
    assert d.status_code == 200 and d.content == PNG and d.headers["x-content-type-options"] == "nosniff"
    assert c.delete(_base(dev) + "/jobs/%s/files/%s" % (j["ref"], fid), headers=H(db, dev["collab"])).json()["attachments"] == []


def test_only_real_supported_files_within_limits(dev):
    c, db = dev["c"], dev["db"]
    j = _submit(dev, dev["staff"]).json()
    url = _base(dev) + "/jobs/%s/files" % j["ref"]
    assert c.post(url, headers=H(db, dev["staff"]), files=_files(("evil.png", b"<script>alert(1)</script>"))).status_code == 415
    assert c.post(url, headers=H(db, dev["staff"]), files=_files(("page.html", b"<html></html>"))).status_code == 415
    assert c.post(url, headers=H(db, dev["staff"]), files=_files(("notes.txt", "Use red, not orange.".encode()))).status_code == 200
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (8 * 1024 * 1024)
    assert c.post(url, headers=H(db, dev["staff"]), files=_files(("big.png", big))).status_code == 413
    assert c.post(url, headers=H(db, dev["staff"]), files=_files(*[("p%d.png" % i, PNG) for i in range(10)])).status_code == 413
    assert db.query(VoltDevAttachment).count() == 1


def test_people_outside_volt_development_cannot_see_or_add_files(dev):
    c, db = dev["c"], dev["db"]
    j = _submit(dev, dev["staff"]).json()
    from tests.test_volt_recruiting import _user
    other = _user(db, "advisor", dev["org"], "spectator")
    assert c.post(_base(dev) + "/jobs/%s/files" % j["ref"], headers=H(db, other), files=_files(("a.png", PNG))).status_code in (401, 403)
    assert c.post(_base(dev) + "/jobs/with-files", headers=H(db, other),
                  data={"title": "x", "request": "xxxxxxxxxxxx"}, files=_files(("a.png", PNG))).status_code in (401, 403)


def test_runner_writes_files_outside_the_repo_and_lists_them(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    spec = importlib.util.spec_from_file_location("volt_dev_runner", os.path.join("scripts", "volt_dev", "runner.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    text = m.save_attachments({"ref": "DEV-7", "attachments": [
        {"filename": "../../hero.png", "content_type": "image/png", "size": len(PNG),
         "sha256": hashlib.sha256(PNG).hexdigest(), "data_b64": base64.b64encode(PNG).decode()}]})
    saved = tmp_path / "volt-dev-attachments" / "hero.png"
    assert saved.read_bytes() == PNG
    assert "ATTACHED FILES (1)" in text and str(saved) in text
    assert "frontend/public/brands/volt/uploads/dev-7/" in text
    assert m.save_attachments({"ref": "DEV-8"}) == ""
