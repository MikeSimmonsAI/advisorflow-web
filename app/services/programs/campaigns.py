"""SCI campaigns that are not one of the original ten families (#385).

CENTRAL ALABAMA 2025–2026 MS - its own campaign, never routed to Veteran
Planning Guide, Veteran Official, General Survey, Re-engagement or any other
family because nothing else matched.

What the source data establishes (all 473 rows, Oct 25):
  * Campaign Channel = "Direct Mail" on every row;
  * the source designation "Central Alabama 2025–2026 MS" ("MS" is NOT
    expanded - nobody has said what it stands for);
  * 16 Central Alabama locations.
THE OWNER'S CAMPAIGN BRIEF (Mike, #441, Oct 29) - the working source of truth:
  * these families completed one of our surveys requesting a PRE-PLANNING GUIDE
    and a SAVINGS CERTIFICATE;
  * Kerry Allan reaches out with the family's own location;
  * the goal is a short appointment to get those to them and go over everything;
  * friendly, personal, conversational, straightforward;
  * SCI's existing cadence timing, but every touch has its own wording.
  Owner's line: "Name, this is Kerry with xyz Cemetery. Reason I'm reaching out
  is you filled out one of our surveys requesting a pre planning guide and a
  savings certificate. When would be a good time to get those out to you."
Never invent offer terms: no certificate value, expiration, guarantee or
benefit. "MS" is an internal identifier and never appears in a message.

EVERY TOUCH HAS ITS OWN COPY (touch_copy_json): text 1..N follows the SCI
program cadence's touches, email 1..M follows the campaign email runner. A
blank step never falls back to another campaign's words, and the campaign
cannot be switched on while any step is blank (activation_blocker).
"""
import json
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

CENTRAL_ALABAMA_KEY = "central_alabama_ms"
CENTRAL_ALABAMA_NAME = "Central Alabama 2025–2026 MS"
CENTRAL_ALABAMA = {
    "key": CENTRAL_ALABAMA_KEY, "name": CENTRAL_ALABAMA_NAME,
    # Matches the file's own campaign text in either dash style - and nothing
    # any other family uses.
    "patterns": ["Central Alabama 2025-2026 MS", "Central Alabama 2025–2026 MS", "Central Alabama 2025 2026 MS"],
    "asset_category": "central_alabama_ms",
}

# What the AI may and may not say about WHY we contacted a family, by campaign.
# A campaign without an entry gets nothing extra (its outreach copy speaks for it).
AI_NOTES: Dict[str, Dict[str, str]] = {
    CENTRAL_ALABAMA_KEY: {
        "campaign": CENTRAL_ALABAMA_NAME,
        "what_we_know": ("This family filled out one of our surveys requesting a pre-planning guide and a "
                         "savings certificate (owner's campaign brief)."),
        "rules": ("Kerry Allan with the family's own location is getting them the pre-planning guide and savings "
                  "certificate they asked for and would like a short appointment to go over everything. Do NOT state "
                  "a certificate value, amount, expiration date, guarantee or any benefit - none is on file; if asked, "
                  "say Kerry will go over the details at the visit. Do not mention veteran benefits, seminars, Life "
                  "Story or cremation offers. Never say or explain 'MS'. Be friendly, personal and brief, and invite a "
                  "short appointment the ways this location offers."),
    },
}

# Campaigns that speak ONLY with their own approved copy: never a playbook,
# never the re-engagement follow-up line, never the program's generic touches.
# Restland Family File Review (#507): its own drafted sequence, switched on
# only by a person in Campaigns, never by approving a family.
RESTLAND_FFR_KEY = "restland_family_file_review"
RESTLAND_FFR_RETURN_KEY = "restland_family_file_review_return"
OWN_COPY_KEYS = {CENTRAL_ALABAMA_KEY, RESTLAND_FFR_KEY, RESTLAND_FFR_RETURN_KEY}

# Campaigns whose EMAILS keep their own days (touch, day offset from the
# family's start date) instead of the runner's one gap for every touch.
# Restland Family File Review (Nov 7): emails on days 1, 4, 8 and 12.
EMAIL_SCHEDULES = {
    RESTLAND_FFR_KEY: [(1, 0), (2, 3), (3, 7), (4, 11)],
    RESTLAND_FFR_RETURN_KEY: [(1, 0), (2, 3), (3, 7), (4, 11)],
}


def email_schedule(fam_key: Optional[str]):
    """This campaign's own email days, or None (the runner's usual gap)."""
    return EMAIL_SCHEDULES.get(fam_key or "")

# ── per-touch copy ───────────────────────────────────────────────────────────
#
# Text 1 / email 1 live in the family's own columns (sms_template,
# email_subject_template, email_body_template) so every existing reader keeps
# working; touches 2+ live in CampaignFamily.touch_copy_json:
#   {"sms": {"2": "..."}, "email": {"2": {"subject": "...", "body": "..."}}, "seeded": true}
# Placeholders: {first_name} {location_name} {primary_contact_name}
# {appointment_options} {location_phone} {booking_line} (email)

DEFAULT_SMS_STEPS = [(1, 0, 10), (2, 1, 11), (3, 3, 14), (4, 5, 11), (5, 7, 15), (6, 9, 11)]

# The owner's own wording is touch 1; the rest follow the owner's themes, one
# per step: 2 friendly follow-up, 3 how easy it is to meet, 4 the materials
# they asked for, 5 a short personal check-in, 6 a courteous open door. Every
# one asks for a short visit; none states a value, expiry or guarantee.
CA_THEMES = {1: "First contact", 2: "Friendly follow-up", 3: "Easy to schedule",
             4: "Your requested materials", 5: "Personal check-in", 6: "Courtesy follow-up"}
CA_EMAIL_THEMES = {1: "First contact", 2: "Friendly follow-up", 3: "Easy to schedule",
                   4: "Your requested materials", 5: "Courtesy follow-up"}
CA_SMS = {
    1: ("Hi {first_name}, this is {primary_contact_name} with {location_name}. I'm reaching out because you "
        "filled out one of our surveys requesting a pre-planning guide and savings certificate. I'd like to get "
        "those to you and briefly go over everything together. What day works best for you?"),
    2: ("Hi {first_name}, it's {primary_contact_name} again. Did you get a chance to see my earlier message "
        "about your pre-planning guide and savings certificate? When might you be available for a short visit?"),
    3: ("{first_name}, setting up a time is easy. I can meet with you {appointment_options}, whichever suits "
        "you best, and it only takes a few minutes. Would mornings or afternoons work better?"),
    4: ("Hi {first_name}, I still have the pre-planning guide and savings certificate you asked for on our "
        "survey set aside for you. I'd be glad to go over them with you. Is there a day this week or next that works?"),
    5: ("Hi {first_name}, {primary_contact_name} here. Would you like to set up a time to meet? "
        "Just reply with a day that works for you."),
    6: ("Hi {first_name}, no rush at all. Whenever the timing is right for you, just reply and I'll set up a "
        "time to get your pre-planning guide and savings certificate to you. Thank you!"),
}
_SIG = "{primary_contact_name}\n{location_name}\n{location_phone}"
CA_EMAIL = {
    1: ("Your Pre-Planning Guide and Savings Certificate",
        "Hi {first_name},\n\nThis is {primary_contact_name} with {location_name}.\n\n"
        "I'm reaching out because you filled out one of our surveys requesting a pre-planning guide and savings "
        "certificate.\n\nI'd like to get those materials to you and take a few minutes to go over everything "
        "together.\n\nWhat day would be convenient for you to meet? Just reply to this email and let me know."
        "\n\n{booking_line}I look forward to hearing from you.\n\n" + _SIG),
    2: ("Did you see my note, {first_name}?",
        "Hi {first_name},\n\nI wrote a few days ago about the pre-planning guide and savings certificate you "
        "requested, and I wanted to make sure my note reached you.\n\nWhen might you be available for a short "
        "visit? Reply with a day or two that could work, and I'll fit around you.\n\n{booking_line}" + _SIG),
    3: ("Setting up a time is easy",
        "Hi {first_name},\n\nGetting together doesn't take much. I can meet with you {appointment_options}, "
        "whichever is most comfortable, and it only takes a few minutes.\n\nWould a morning or an afternoon "
        "suit you better? Reply here and I'll arrange it.\n\n{booking_line}" + _SIG),
    4: ("Your guide and certificate are set aside for you",
        "Hi {first_name},\n\nThe pre-planning guide and savings certificate you asked for on our survey are "
        "set aside for you here at {location_name}. I'd like to put them in your hands and answer any questions "
        "you have.\n\nIs there a day this week or next that works? Just respond with what suits you."
        "\n\n{booking_line}" + _SIG),
    5: ("Whenever you're ready, {first_name}",
        "Hi {first_name},\n\nI don't want to crowd your inbox, so I'll leave this with you. Whenever the "
        "timing feels right, reply to this email with a good day and I'll set up a time to get your pre-planning "
        "guide and savings certificate to you.\n\nThank you for filling out our survey.\n\n{booking_line}" + _SIG),
}

def _copy_json(fam) -> Dict:
    try:
        d = json.loads(getattr(fam, "touch_copy_json", None) or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def sms_steps(db: Optional[Session], organization_id: Optional[str]):
    """[(touch, day_offset, send_hour)] - the program cadence's own SMS touches."""
    if db is not None and organization_id:
        from app.models.models import CadenceTemplate, CadenceTemplateTouch
        from app.services.programs.identity import PROGRAM_CADENCE_INDUSTRY
        tpl = (db.query(CadenceTemplate)
               .filter(CadenceTemplate.organization_id == organization_id,
                       CadenceTemplate.is_default.is_(True), CadenceTemplate.is_active.is_(True),
                       CadenceTemplate.industry == PROGRAM_CADENCE_INDUSTRY).first())
        if tpl is not None:
            rows = (db.query(CadenceTemplateTouch)
                    .filter(CadenceTemplateTouch.template_id == tpl.id,
                            CadenceTemplateTouch.is_active.isnot(False))
                    .order_by(CadenceTemplateTouch.touch_number).all())
            steps = [(t.touch_number, t.day_offset, t.send_hour) for t in rows if (t.channel or "sms") in ("sms", "both")]
            if steps:
                return steps
    return list(DEFAULT_SMS_STEPS)


def email_steps(fam_key: Optional[str] = None):
    """[(touch, day_offset)] - the campaign email runner's touches (this
    campaign's own days when it has them)."""
    own = email_schedule(fam_key)
    if own:
        return list(own)
    from app.services.programs import email_touches as et
    return [(n, (n - 1) * et.followup_days()) for n in range(1, et.max_touches() + 1)]


def sms_for(fam, n: int) -> Optional[str]:
    """This campaign's own text for touch n, or None (never another campaign's)."""
    if n == 1:
        t = fam.sms_template
    else:
        t = (_copy_json(fam).get("sms") or {}).get(str(n))
    return t if (t or "").strip() else None


def email_for(fam, n: int) -> Optional[Dict[str, str]]:
    if n == 1:
        subj, body = fam.email_subject_template, fam.email_body_template
    else:
        e = (_copy_json(fam).get("email") or {}).get(str(n)) or {}
        subj, body = e.get("subject"), e.get("body")
    if not (subj or "").strip() or not (body or "").strip():
        return None
    return {"subject": subj, "body": body}


def step_label(channel: str, n: int) -> str:
    """Plain names for the editor: First contact, Follow-up 1, Follow-up 2..."""
    return "First contact" if n == 1 else "Follow-up %d" % (n - 1)


def _meta(fam) -> Dict:
    m = _copy_json(fam).get("meta") or {}
    return m if isinstance(m, dict) else {}


def touch_copy(db: Optional[Session], fam) -> Dict:
    """Every step of this campaign with its schedule, copy (blank = "") and who
    last saved it."""
    meta = _meta(fam)
    themes = CA_THEMES if fam.key == CENTRAL_ALABAMA_KEY else {}
    ethemes = CA_EMAIL_THEMES if fam.key == CENTRAL_ALABAMA_KEY else {}
    def m(k):
        x = meta.get(k) or {}
        return {"updated_at": x.get("updated_at"), "updated_by": x.get("updated_by"),
                "revision": int(x.get("revision") or 0)}
    sms = [dict({"touch": n, "channel": "sms", "label": step_label("sms", n), "theme": themes.get(n),
                 "day_offset": d, "send_hour": h, "body": sms_for(fam, n) or ""}, **m("sms:%d" % n))
           for n, d, h in sms_steps(db, fam.organization_id)]
    email = []
    for n, d in email_steps(fam.key):
        e = email_for(fam, n) or {}
        email.append(dict({"touch": n, "channel": "email", "label": step_label("email", n),
                           "theme": ethemes.get(n), "day_offset": d,
                           "subject": e.get("subject") or "", "body": e.get("body") or ""}, **m("email:%d" % n)))
    j = _copy_json(fam)
    return {"sms": sms, "email": email, "last_saved_at": j.get("last_saved_at"),
            "last_saved_by": j.get("last_saved_by")}


def set_touch_copy(fam, sms: Optional[Dict] = None, email: Optional[Dict] = None,
                   editor: Optional[str] = None, now: Optional[str] = None) -> list:
    """Save steps. Never activates anything. Keys are touch numbers. Each step
    that actually changes gets a revision number, time and editor. Returns the
    changed step keys ("sms:2", "email:3")."""
    from datetime import datetime as _dt
    now = now or (_dt.utcnow().replace(microsecond=0).isoformat() + "Z")
    changed = []
    for k, v in (sms or {}).items():
        n = int(k)
        if n < 1 or n > 12:
            raise ValueError("text step %s is outside the cadence" % k)
        v = (v or "").strip()
        if v != (sms_for(fam, n) or ""):
            changed.append("sms:%d" % n)
        if n == 1:
            fam.sms_template = v or None
        else:
            d = _copy_json(fam); d.setdefault("sms", {})[str(n)] = v
            fam.touch_copy_json = json.dumps(d)
    for k, v in (email or {}).items():
        n = int(k)
        if n < 1 or n > 12:
            raise ValueError("email step %s is outside the cadence" % k)
        subj, body = ((v or {}).get("subject") or "").strip(), ((v or {}).get("body") or "").strip()
        if "call us" in body.lower():
            raise ValueError("Families are asked to reply, not to call.")
        if n == 1:
            cur = {"subject": (fam.email_subject_template or "").strip(), "body": (fam.email_body_template or "").strip()}
        else:
            cur = (_copy_json(fam).get("email") or {}).get(str(n)) or {"subject": "", "body": ""}
        if subj != (cur.get("subject") or "") or body != (cur.get("body") or ""):
            changed.append("email:%d" % n)
        if n == 1:
            fam.email_subject_template, fam.email_body_template = subj or None, body or None
        else:
            d = _copy_json(fam); d.setdefault("email", {})[str(n)] = {"subject": subj, "body": body}
            fam.touch_copy_json = json.dumps(d)
    d = _copy_json(fam)
    d.setdefault("sms", {})
    d.setdefault("email", {})
    if changed:
        meta = d.setdefault("meta", {})
        for key in changed:
            prev = meta.get(key) or {}
            meta[key] = {"updated_at": now, "updated_by": editor or "system",
                         "revision": int(prev.get("revision") or 0) + 1}
        d["last_saved_at"], d["last_saved_by"] = now, editor or "system"
    fam.touch_copy_json = json.dumps(d)
    return changed


def copy_problems(fam) -> list:
    """What the delivery quality gate would hold, checked when copy is SAVED, so
    the editor never stores an email that previews fine and is then held."""
    import re
    from app.services.programs import message_brain as brain
    out = []
    pb = brain.playbook(fam.key)
    prohibited = [p for p, _ in brain._COMMON_PROHIBITED] + list(pb.get("prohibited") or [])
    known = {"first_name", "location_name", "primary_contact_name", "appointment_options",
             "location_phone", "booking_line", "reply_instructions", "location_website", "call_line",
             "time_offer", "tomorrow_offer", "full_name", "short_offer", "booking_link"}
    def check(label, text, email):
        for name in re.findall(r"\{(\w+)\}", text or ""):
            if name not in known:
                out.append("%s uses {%s}, which isn't available" % (label, name))
        for pat in prohibited:
            if re.search(pat, text or "", re.I):
                out.append("%s states something not on file (%s)" % (label, re.search(pat, text, re.I).group(0)))
                break
        if email and text:
            if not re.search(brain.CTA_REPLY, text.lower()):
                out.append("%s needs to ask the family to reply" % label)
            if len(re.findall(r"[A-Za-z']+", text)) > 170:
                out.append("%s is over 170 words" % label)
            if "{primary_contact_name}" not in text or "{location_name}" not in text:
                out.append("%s must name {primary_contact_name} and {location_name}" % label)
    for n in range(1, 13):
        t = sms_for(fam, n)
        if t:
            check("Text %d" % n, t, False)
        e = email_for(fam, n)
        if e:
            check("Email %d" % n, e["subject"] + "\n" + e["body"], True)
    return out


def missing_steps(db: Optional[Session], fam) -> list:
    out = ["Text %d" % n for n, _d, _h in sms_steps(db, fam.organization_id) if sms_for(fam, n) is None]
    out += ["Email %d" % n for n, _d in email_steps(fam.key) if email_for(fam, n) is None]
    return out


# Fingerprints of the FIRST seeded wording (#441, PR #445). Steps that still
# hold exactly that wording are moved to the current themes once; anything a
# person typed is never touched.
_V1_SMS_FP = {1: "8f1b50723e5132bf", 2: "910934178c93695a", 3: "71f52d2f0595abf4", 4: "3eaefb652aaaf758",
              5: "a7ded8909eb7c385", 6: "7b61eb95e8357a3d"}
_V1_EMAIL_FP = {1: ("ccc3d664315079fd", "e67f807aeaa2931b"), 2: ("c2a55087f9b40855", "66b1372f70d30d8c"),
                3: ("36fc1b096d0a794f", "338aea3624bfd4af"), 4: ("2760a88600bcf6e7", "2684d06f2f7dd397"),
                5: ("0405b3dc898d3710", "ff8f9195e1b24853")}
SEED_VERSION = 2


def _fp(text: Optional[str]) -> str:
    import hashlib
    return hashlib.sha256((text or "").strip().encode()).hexdigest()[:16]


def seed_central_alabama_copy(fam) -> bool:
    """Write the owner's campaign sequence ONCE into blank steps (as a draft:
    the campaign stays OFF). Edits are never overwritten, and a step a person
    later clears is not refilled."""
    d = _copy_json(fam)
    if d.get("seeded"):
        return upgrade_seeded_copy(fam)
    sms = {n: t for n, t in CA_SMS.items() if sms_for(fam, n) is None}
    email = {n: {"subject": su, "body": bo} for n, (su, bo) in CA_EMAIL.items() if email_for(fam, n) is None}
    set_touch_copy(fam, sms=sms, email=email, editor="Owner's campaign brief")
    d = _copy_json(fam)
    d["seeded"] = True
    d["seed_version"] = SEED_VERSION
    fam.touch_copy_json = json.dumps(d)
    return True


def upgrade_seeded_copy(fam) -> bool:
    """Once: a step still holding the first seeded wording word for word gets
    the current wording. Edited steps are left exactly as they are."""
    d = _copy_json(fam)
    if int(d.get("seed_version") or 1) >= SEED_VERSION:
        return False
    sms = {n: CA_SMS[n] for n, fp in _V1_SMS_FP.items() if sms_for(fam, n) and _fp(sms_for(fam, n)) == fp}
    email = {}
    for n, (fs, fb) in _V1_EMAIL_FP.items():
        e = email_for(fam, n)
        if e and _fp(e["subject"]) == fs and _fp(e["body"]) == fb:
            email[n] = {"subject": CA_EMAIL[n][0], "body": CA_EMAIL[n][1]}
    set_touch_copy(fam, sms=sms, email=email, editor="Owner's campaign brief")
    d = _copy_json(fam)
    d["seed_version"] = SEED_VERSION
    fam.touch_copy_json = json.dumps(d)
    return True


# ── SCI-ONLY CAMPAIGNS (#507, Nov 16) ─────────────────────────────────────────
# Central Alabama is SCI's own campaign: its copy is SCI's survey and its
# sources are SCI's. Another program workspace never sees, opens, edits,
# switches on, starts or sends it - even if a legacy row exists there (the
# shared importer used to seed it in every workspace). The row is kept as it
# is (history and audit); it is simply not this workspace's campaign.
# SCI — NEXT OUTREACH WAVE (owner, Nov 17): the campaign the NEXT real SCI
# family list is imported into ("Campaign for this file" on import). Its own
# identity, history and progress - never Central Alabama restarted. Its
# messages start as a copy of General Survey's APPROVED wording (same SCI
# survey-lead purpose: an appointment to go over planning), and the AI uses
# General Survey's playbook. It is ON only when that base copy is approved,
# so families imported into it flow straight into the standing daily batch
# (40/day, 9-6 Central, every day) with no per-family approval. Nothing in it
# matches a source-campaign pattern: only a file a person imports into it.
NEXT_WAVE_KEY = "sci_next_wave"
NEXT_WAVE_NAME = "SCI — Next Outreach Wave"
NEXT_WAVE_BASE = "general_survey"
# A campaign that speaks with another campaign's playbook / flyers.
BASED_ON = {NEXT_WAVE_KEY: NEXT_WAVE_BASE}

SCI_ONLY_KEYS = frozenset({CENTRAL_ALABAMA_KEY, NEXT_WAVE_KEY})
SCI_ONLY_REFUSAL = "This campaign belongs to another program and is not available here."


def hidden_in(db: Session, organization_id: Optional[str], key: Optional[str]) -> bool:
    """True when `key` is an SCI-only campaign and this is not SCI's workspace."""
    if key not in SCI_ONLY_KEYS:
        return False
    from app.services import sms_programs
    return not sms_programs.is_sci_org(db, organization_id)


def visible(db: Session, organization_id: Optional[str], query):
    """A CampaignFamily query without another program's SCI-only campaigns."""
    from app.models.program_models import CampaignFamily
    from app.services import sms_programs
    if sms_programs.is_sci_org(db, organization_id):
        return query
    return query.filter(CampaignFamily.key.notin_(list(SCI_ONLY_KEYS)))


def ensure_central_alabama(db: Session, organization_id: str):
    """Create the campaign OFF, once, with the owner's message sequence as its
    draft copy. Never switches it on and never overwrites copy a person edited.
    SCI's workspace only: anywhere else this creates nothing and returns None."""
    from app.models.program_models import CampaignFamily
    if hidden_in(db, organization_id, CENTRAL_ALABAMA_KEY):
        return None
    fam = (db.query(CampaignFamily).filter(CampaignFamily.organization_id == organization_id,
                                           CampaignFamily.key == CENTRAL_ALABAMA_KEY).first())
    if fam is not None:
        # #441: the owner's sequence goes into blank steps once (still OFF).
        if seed_central_alabama_copy(fam):
            db.commit()
        return fam
    fam = CampaignFamily(
        organization_id=organization_id, key=CENTRAL_ALABAMA_KEY, name=CENTRAL_ALABAMA_NAME,
        source_campaign_patterns=json.dumps(CENTRAL_ALABAMA["patterns"]),
        asset_category=CENTRAL_ALABAMA["asset_category"], language="en",
        first_touch_email_mode="none", followup_email_mode="none",
        sms_template=None, email_subject_template=None, email_body_template=None,
        is_active=False)
    seed_central_alabama_copy(fam)
    db.add(fam)
    try:
        db.commit()
    except Exception:  # noqa: BLE001 - another request created it first
        db.rollback()
        fam = (db.query(CampaignFamily).filter(CampaignFamily.organization_id == organization_id,
                                               CampaignFamily.key == CENTRAL_ALABAMA_KEY).first())
    return fam


def ensure_kilgroe_for_sci(db: Session, organization_id: str):
    """Owner-selected brand-only Kilgroe routing for the Central Alabama POC.

    The source says only 'Kilgroe Funeral Home', not Pell City vs Leeds. Use
    the actual published Pell City telephone, but deliberately do NOT assert
    that all families selected the Pell City physical branch or invent an
    address, hours or an advisor. This is an idempotent program location.
    """
    from app.models.location_models import Location
    from app.models.program_models import LocationProfile
    profile = (db.query(LocationProfile)
               .filter(LocationProfile.organization_id == organization_id,
                       LocationProfile.official_name == "Kilgroe Funeral Home").first())
    if profile is not None:
        return profile
    loc = (db.query(Location)
           .filter(Location.organization_id == organization_id,
                   Location.slug == "kilgroe-central-alabama").first())
    if loc is None:
        loc = Location(organization_id=organization_id, name="Kilgroe Funeral Home",
                       slug="kilgroe-central-alabama", phone="+12053383341",
                       state="AL", notes="Central Alabama POC: brand-only routing; physical branch unverified")
        db.add(loc)
        db.flush()
    profile = LocationProfile(
        organization_id=organization_id, location_id=loc.id,
        official_name="Kilgroe Funeral Home",
        source_names=json.dumps(["Kilgroe Funeral Home"]),
        facility_phone="+12053383341", is_review_bucket=False)
    db.add(profile)
    db.commit()
    return profile


# ── Kilgroe is TWO branches (owner decision, Nov 3 2026) ────────────────────
# SCI's own upload ("Nearest/Preferred Location") names the branch by its SCI
# location number: 7008 = Kilgroe Funeral Home, Pell City; 7901 = Kilgroe
# Funeral Home, Leeds. Addresses and phones verified Nov 3 2026 on SCI's
# Dignity Memorial pages (/funeral-homes/pell-city-al/kilgroe-funeral-home/7008
# and /funeral-homes/leeds-al/kilgroe-funeral-home/7901). The existing
# "Kilgroe Funeral Home" location already carried the Pell City phone; it
# becomes the Pell City branch with its address, and Leeds gets its own
# location. Nothing here is guessed: unknown fields stay empty.
KILGROE_PELL_CITY = {"branch": "7008", "address_line1": "2219 2nd Ave North", "city": "Pell City",
                     "state": "AL", "postal_code": "35125-1705", "phone": "+12053383341"}
KILGROE_LEEDS = {"branch": "7901", "name": "Kilgroe Funeral Home - Leeds", "slug": "kilgroe-leeds",
                 "address_line1": "1750 Ashville Rd", "city": "Leeds", "state": "AL",
                 "postal_code": "35094", "phone": "+12056993181"}
# The Oct 25 Central Alabama import kept only the name ("Kilgroe Funeral
# Home"). These are the records whose row in SCI's upload read
# "7901 - Kilgroe Funeral Home" (matched one-to-one by email/phone, Nov 3).
# New imports carry the number and map by it (importer, source_names).
KILGROE_LEEDS_SOURCE_IDS = frozenset("SCI-CA-20261025-%04d" % n for n in range(430, 437))


def ensure_kilgroe_branches(db: Session, organization_id: str) -> Dict[str, Any]:
    """Pell City address on the existing Kilgroe location, a Kilgroe - Leeds
    location, and the Leeds families on it. Idempotent; never overwrites an
    address a person already entered; never moves a record a person placed
    by hand; sends nothing and leaves every schedule and history alone."""
    from app.models.location_models import Location
    from app.models.program_models import LocationProfile, ProgramSourceRecord
    out = {"pell_city_address_set": False, "leeds_created": False, "moved": 0}
    pell = ensure_kilgroe_for_sci(db, organization_id)
    ploc = db.query(Location).filter(Location.id == pell.location_id).first()
    if ploc is not None and not (ploc.address_line1 or "").strip():
        for k in ("address_line1", "city", "state", "postal_code"):
            setattr(ploc, k, KILGROE_PELL_CITY[k])
        ploc.notes = ("Kilgroe Funeral Home, Pell City (SCI %s). Address verified on Dignity Memorial, "
                      "Nov 3 2026." % KILGROE_PELL_CITY["branch"])
        out["pell_city_address_set"] = True
    names = json.loads(pell.source_names or "[]")
    numbered = "%s - Kilgroe Funeral Home" % KILGROE_PELL_CITY["branch"]
    if numbered not in names:
        pell.source_names = json.dumps(names + [numbered])

    lloc = (db.query(Location).filter(Location.organization_id == organization_id,
                                      Location.slug == KILGROE_LEEDS["slug"]).first())
    if lloc is None:
        lloc = Location(organization_id=organization_id, name=KILGROE_LEEDS["name"], slug=KILGROE_LEEDS["slug"],
                        address_line1=KILGROE_LEEDS["address_line1"], city=KILGROE_LEEDS["city"],
                        state=KILGROE_LEEDS["state"], postal_code=KILGROE_LEEDS["postal_code"],
                        phone=KILGROE_LEEDS["phone"],
                        notes="Kilgroe Funeral Home, Leeds (SCI %s). Address and phone verified on Dignity "
                              "Memorial, Nov 3 2026." % KILGROE_LEEDS["branch"])
        db.add(lloc)
        db.flush()
        out["leeds_created"] = True
    leeds = (db.query(LocationProfile).filter(LocationProfile.organization_id == organization_id,
                                              LocationProfile.location_id == lloc.id).first())
    if leeds is None:
        leeds = LocationProfile(organization_id=organization_id, location_id=lloc.id,
                                official_name=KILGROE_LEEDS["name"],
                                source_names=json.dumps(["%s - Kilgroe Funeral Home" % KILGROE_LEEDS["branch"],
                                                         KILGROE_LEEDS["name"]]),
                                facility_phone=KILGROE_LEEDS["phone"], is_review_bucket=False)
        db.add(leeds)
        db.flush()
    for rec in (db.query(ProgramSourceRecord)
                .filter(ProgramSourceRecord.organization_id == organization_id,
                        ProgramSourceRecord.source_lead_id.in_(list(KILGROE_LEEDS_SOURCE_IDS)),
                        ProgramSourceRecord.location_id == pell.location_id).all()):
        if rec.location_assigned_manually:
            continue                         # a person placed it - their call stands
        rec.location_id, rec.location_status = lloc.id, "mapped"
        out["moved"] += 1
    db.commit()
    if out["pell_city_address_set"] or out["leeds_created"] or out["moved"]:
        import logging
        logging.getLogger(__name__).warning("kilgroe branches: %s", out)
    return out


def ensure_next_wave(db: Session, organization_id: str):
    """Create "SCI — Next Outreach Wave" once, in SCI's workspace only, from
    General Survey's approved copy. Never overwrites it afterwards (a person
    may edit its wording in Campaigns), never touches General Survey."""
    from app.models.program_models import CampaignFamily
    if hidden_in(db, organization_id, NEXT_WAVE_KEY):
        return None
    fam = (db.query(CampaignFamily).filter(CampaignFamily.organization_id == organization_id,
                                           CampaignFamily.key == NEXT_WAVE_KEY).first())
    if fam is not None:
        return fam
    base = (db.query(CampaignFamily).filter(CampaignFamily.organization_id == organization_id,
                                            CampaignFamily.key == NEXT_WAVE_BASE).first())
    fam = CampaignFamily(organization_id=organization_id, key=NEXT_WAVE_KEY, name=NEXT_WAVE_NAME,
                         source_campaign_patterns=json.dumps([]), language="en", is_active=False)
    if base is not None:
        for col in ("asset_category", "first_touch_email_mode", "followup_email_mode", "sms_template",
                    "email_subject_template", "email_body_template", "cadence_template_id", "touch_copy_json"):
            setattr(fam, col, getattr(base, col))
        fam.is_active = bool(base.is_active) and activation_blocker(base, db) is None
    db.add(fam)
    try:
        db.commit()
    except Exception:  # noqa: BLE001 - another process created it first
        db.rollback()
        fam = (db.query(CampaignFamily).filter(CampaignFamily.organization_id == organization_id,
                                               CampaignFamily.key == NEXT_WAVE_KEY).first())
        return fam
    try:   # recorded in the name of the person who owns the standing daily batch
        from app.routers.audit_log_router import log_action
        from app.services.programs import identity
        prog = identity.program_for_org(db, organization_id)
        actor = getattr(prog, "daily_batch_by", None) or getattr(prog, "created_by", None)
        if actor:
            log_action(db, organization_id, actor, action="program.campaign_created",
                       target_type="campaign_family", target_id=fam.id,
                       details={"key": NEXT_WAVE_KEY, "name": NEXT_WAVE_NAME, "copy_from": NEXT_WAVE_BASE,
                                "on": bool(fam.is_active), "by": "system (owner directive Nov 17)"})
    except Exception:  # noqa: BLE001 - the audit line never blocks the campaign
        db.rollback()
    return fam


def ensure_for_sci(db: Session) -> Optional[str]:
    from app.services import sms_programs
    org_id = sms_programs.sci_org_id(db)
    if org_id:
        ensure_next_wave(db, org_id)
        ensure_central_alabama(db, org_id)
        ensure_kilgroe_for_sci(db, org_id)
        ensure_kilgroe_branches(db, org_id)
    return org_id


def ai_notes_for(campaign_family: Optional[str]) -> Optional[Dict[str, str]]:
    return AI_NOTES.get(campaign_family or "")


def activation_blocker(fam, db: Optional[Session] = None) -> Optional[str]:
    """Why this campaign may not be switched on yet, or None."""
    if db is not None and hidden_in(db, fam.organization_id, fam.key):
        return SCI_ONLY_REFUSAL
    if fam.key in OWN_COPY_KEYS:
        missing = missing_steps(db, fam)
        if missing:
            return ("Every step of this campaign needs its own wording before it can be switched on. "
                    "Blank: %s." % ", ".join(missing))
        return None
    if not (fam.sms_template or "").strip() or not (fam.email_body_template or "").strip() \
            or not (fam.email_subject_template or "").strip():
        return "This campaign has no approved text and email copy yet, so it can't be switched on."
    return None
