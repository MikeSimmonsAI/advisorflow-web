"""Restland Family File Review texts, each ONE text (owner, Dec 7 2026).

WHY. Twilio bills every 160 characters as its own text. In November the File
Review texts averaged about 390 characters - 3 billed texts each - and texting
was 85% of a $315 Twilio bill. The owner approved:

  * the sender line "Mike Simmons with Restland" in place of the 51-character
    sign-off "- Mike Simmons, Restland Cemetery and Funeral Home"
    (stored as booking_policy_json["sms_short_identity"]; identity.with_signoff
    then adds no sign-off on top of it),
  * first name only ("Hi Christina") instead of the full name,
  * the short time offer "Friday at 10am or 1pm?" ({short_offer}: the same two
    verified open times as {tomorrow_offer}),
  * texts 1, 3 and 5 carry the family's own pick-a-time link; 2 and 4 offer
    two times.

Measured with an 11-letter first name, a full booking link and the longest
offer wording: 137-155 characters, plain characters only (no emoji or curly
quotes, which would cut a text to 70 characters).

apply() replaces a text ONLY where it still holds the exact wording below -
anything a person has edited since is left alone and reported. Idempotent.
"""
import json
import logging
from datetime import datetime
from typing import Dict

from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

FAMILY_KEY = "restland_family_file_review"
SHORT_IDENTITY = "Mike Simmons with Restland"
EDITOR = "Owner (Dec 7): one text each"

NEW: Dict[int, str] = {
    1: ("Hi {first_name}, Mike Simmons with Restland. Time for your file review and Planning Guide: "
        "{booking_link} Reply STOP to opt out."),
    2: ("Hi {first_name}, Mike Simmons with Restland again. We still need your file review and Planning "
        "Guide. {short_offer} Reply STOP to opt out."),
    3: ("Hi {first_name}, Mike Simmons with Restland. 45 min at our office, or I'll come to you: "
        "{booking_link} Reply STOP to opt out."),
    4: ("Hi {first_name}, Mike Simmons with Restland. Your file review and access form are still open. "
        "{short_offer} Reply STOP to opt out."),
    5: ("Hi {first_name}, Mike Simmons with Restland. Let's get your file review done: {booking_link} "
        "Reply STOP to opt out."),
}

# The wording saved in production on Dec 7 2026 (text 1 from the Restland
# setup, texts 2-5 as Mike edited them on Nov 18).
OLD: Dict[int, str] = {
    1: ("Hi {full_name}, this is Mike with Restland Cemetery and Funeral Home. The reason for my text is that we "
        "have a few things that must be taken care of with every family here at Restland. We need to review your "
        "file, get you your Personal Planning Guide and have you fill out your Permission to Access form. "
        "{tomorrow_offer} Reply STOP to opt out."),
    2: ("Hi {full_name}, it's Mike with Restland again. We still need to get your file reviewed, get you your "
        "Personal Planning Guide and have you fill out your Permission to Access form. {tomorrow_offer} "
        "Reply STOP to opt out."),
    3: ("{full_name}, this is Mike at Restland. It takes about 45 minutes at our office on Greenville Ave to "
        "review your file, get you your Personal Planning Guide and fill out your Permission to Access form. "
        "If coming in is hard, I'll come to you. {tomorrow_offer} Reply STOP to opt out."),
    4: ("Hi {full_name}, Mike at Restland. These are things we take care of with every family here, and I still "
        "need to get yours done: your file review, your Personal Planning Guide and your Permission to Access "
        "form. {tomorrow_offer} Reply STOP to opt out."),
    5: ("Hi {full_name}, it's Mike at Restland. I still need to take care of your file with you, get you your "
        "Personal Planning Guide and your Permission to Access form. {tomorrow_offer} If another day is better, "
        "just reply with it. Reply STOP to opt out."),
}


def _norm(s) -> str:
    return " ".join((s or "").split())


def apply(db: Session) -> Dict:
    """Swap every Restland File Review text that still holds the old wording,
    and record the approved short sender line on its program."""
    from app.models.program_models import CampaignFamily, OutreachProgram
    out = {"changed": 0, "kept_edited": [], "identity_set": 0}
    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    for fam in db.query(CampaignFamily).filter(CampaignFamily.key == FAMILY_KEY).all():
        try:
            copy = json.loads(fam.touch_copy_json or "{}") or {}
        except ValueError:
            out["kept_edited"].append("%s: copy unreadable" % fam.organization_id)
            continue
        sms = copy.setdefault("sms", {})
        meta = copy.setdefault("meta", {})
        changed = False
        for n, new in NEW.items():
            cur = fam.sms_template if n == 1 else sms.get(str(n))
            if _norm(cur) == _norm(new):
                continue                                   # already done
            if _norm(cur) != _norm(OLD[n]):
                out["kept_edited"].append("text %d" % n)   # a person changed it - leave it
                continue
            if n == 1:
                fam.sms_template = new
            else:
                sms[str(n)] = new
            m = meta.get("sms:%d" % n) or {}
            meta["sms:%d" % n] = {"updated_at": now, "updated_by": EDITOR,
                                  "revision": int(m.get("revision") or 0) + 1}
            changed = True
            out["changed"] += 1
        if changed:
            copy["last_saved_at"], copy["last_saved_by"] = now, EDITOR
            fam.touch_copy_json = json.dumps(copy)
            fam.updated_at = datetime.utcnow()
        prog = db.query(OutreachProgram).filter(OutreachProgram.organization_id == fam.organization_id).first()
        if prog is not None:
            try:
                pol = json.loads(prog.booking_policy_json or "{}") or {}
            except ValueError:
                pol = None
            if pol is not None and pol.get("sms_short_identity") != SHORT_IDENTITY:
                pol["sms_short_identity"] = SHORT_IDENTITY
                prog.booking_policy_json = json.dumps(pol)
                out["identity_set"] += 1
    db.commit()
    if out["changed"] or out["identity_set"] or out["kept_edited"]:
        log.warning("restland one-text copy: %s", out)
    return out
