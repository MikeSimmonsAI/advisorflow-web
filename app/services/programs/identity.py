"""Who a message is from: the program's person, at the family's own location.

    "Kerry Allan | Eastern Gate Memorial Gardens"

The person is constant; the location is resolved per lead, every time. A lead
in a program whose location cannot be resolved is NOT SENT TO - the send
refuses with LOCATION_REVIEW_REFUSAL and the record stays in Location Review.

Organizations without an OutreachProgram are untouched: every entry point
here returns None for them after one indexed lookup.
"""
import json
import logging
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

from app.models.models import Lead
from app.models.program_models import (
    LocationProfile, OutreachProgram, ProgramSourceRecord,
)

LOCATION_REVIEW_REFUSAL = (
    "LOCATION REVIEW: this contact has no resolved location, so nothing is sent "
    "under an unknown facility name. Assign the location first.")


def program_for_org(db: Session, organization_id: Optional[str]) -> Optional[OutreachProgram]:
    if not organization_id:
        return None
    return (db.query(OutreachProgram)
            .filter(OutreachProgram.organization_id == organization_id,
                    OutreachProgram.is_active.is_(True)).first())


def records_for_lead(db: Session, lead: Lead):
    """Every source row behind this lead (auto-linked rows share one lead)."""
    return (db.query(ProgramSourceRecord)
            .filter(ProgramSourceRecord.organization_id == lead.organization_id,
                    ProgramSourceRecord.lead_id == lead.id)
            .order_by(ProgramSourceRecord.row_number, ProgramSourceRecord.id).all())


def source_record_for_lead(db: Session, lead: Lead) -> Optional[ProgramSourceRecord]:
    """The contact master's own row when there is one, else the first row - stable."""
    recs = records_for_lead(db, lead)
    for r in recs:
        if r.contact_master_key and r.source_lead_id == r.contact_master_key:
            return r
    return recs[0] if recs else None


def location_profile_for_lead(db: Session, lead: Lead) -> Optional[LocationProfile]:
    """The ONE location every row behind this lead agrees on, or None (review)."""
    recs = records_for_lead(db, lead)
    if not recs or any(r.location_status != "mapped" or not r.location_id for r in recs):
        return None
    locs = {r.location_id for r in recs}
    if len(locs) != 1:
        return None
    prof = (db.query(LocationProfile)
            .filter(LocationProfile.organization_id == lead.organization_id,
                    LocationProfile.location_id == locs.pop()).first())
    if prof is None or prof.is_review_bucket:
        return None
    if any(getattr(r, "hide_location", False) for r in recs):
        return NoLocationProfile(prof)
    return prof


# ── "don't mention the location" ────────────────────────────────────────────
# A record whose source location is wrong or doubtful (a web lead marked at a
# crematory, a seminar contact from another company's list) can still be
# contacted: the owner switches on hide_location. The record keeps a real
# location for routing, calendars and reporting, but EVERYTHING the family
# sees - text, email, sender name, booking page, survey - reads as the neutral
# name below, with no location phone, alias, website, link or flyer.
NEUTRAL_LOCATION_NAME = "Family Services"


class NoLocationProfile:
    """A LocationProfile as the family sees it when the location is hidden.
    Reads fall through to the real profile except the family-facing fields;
    writes (alias bookkeeping) go to the real profile."""
    _HIDDEN = {"official_name": NEUTRAL_LOCATION_NAME, "email_display_name": None,
               "sms_identity_name": None, "email_alias": None, "website": None,
               "facility_phone": None, "appointment_link": None, "link_key": None,
               "source_names": None, "alias_verified_at": None}
    hide_location = True

    def __init__(self, real):
        object.__setattr__(self, "_real", real)

    def __getattr__(self, name):
        if name in NoLocationProfile._HIDDEN:
            return NoLocationProfile._HIDDEN[name]
        return getattr(object.__getattribute__(self, "_real"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_real"), name, value)


def hides_location(prof) -> bool:
    return bool(getattr(prof, "hide_location", False))


def locked(prog: OutreachProgram) -> bool:
    return getattr(prog, "customer_identity_locked", True) is not False


def override_allowed(prog: OutreachProgram, prof: LocationProfile, value: Optional[str]) -> bool:
    """While the identity is locked, a location override must still read
    "<person> | <this location>" (an SMS sign-off may use a comma)."""
    if not value or not locked(prog):
        return True
    person = (prog.primary_contact_name or "").strip().lower()
    v = value.strip().lower()
    return bool(person) and v.startswith(person) and (prof.official_name or "").strip().lower() in v


def advisor_identity_on(prog: OutreachProgram) -> bool:
    """Restland BookIT (owner, Dec 5): families hear from their own advisor
    instead of the program contact. Off until the owner approves the wording."""
    try:
        return bool((json.loads(prog.booking_policy_json or "{}").get("bookit") or {}).get("advisor_identity"))
    except (ValueError, AttributeError):
        return False


def person_for(db: Session, prog: OutreachProgram, lead: Optional[Lead] = None, purpose: str = "case") -> str:
    """Who the family hears from. With advisor identity on: the appointment's
    host for appointment logistics, otherwise the family's own advisor (the
    case owner - a covering host never replaces the family's advisor). Falls
    back to the program contact when nobody is assigned. Never invented."""
    default = (prog.primary_contact_name or "").strip()
    if lead is None or db is None or not advisor_identity_on(prog):
        return default
    try:
        from app.models.program_models import HandoffSheetRow as R
        rows = (db.query(R).filter(R.organization_id == lead.organization_id, R.lead_id == lead.id,
                                   R.assigned_to.isnot(None))
                .order_by(R.assigned_at.desc().nullslast()).all())
        appt_rows = [r for r in rows if r.tab == "Appointments"]
        if purpose == "appointment" and appt_rows:
            return appt_rows[0].assigned_to
        for r in rows:
            owner = json.loads(r.staff_json or "{}").get("case_owner")
            if owner:
                return owner
        return rows[0].assigned_to if rows else default
    except Exception:                                    # noqa: BLE001 - identity must never stop a send
        return default


def display_name(prog: OutreachProgram, prof: LocationProfile, person: Optional[str] = None) -> str:
    base = (prog.primary_contact_name or "").strip()
    if (person is None or person == base) and prof.email_display_name and \
            override_allowed(prog, prof, prof.email_display_name):
        return prof.email_display_name
    person = (person if person is not None else base).strip()
    return "%s | %s" % (person, prof.official_name) if person else prof.official_name


def sms_signoff(prog: OutreachProgram, prof: LocationProfile, person: Optional[str] = None) -> str:
    base = (prog.primary_contact_name or "").strip()
    own = prof.sms_identity_name if (person is None or person == base) and \
        override_allowed(prog, prof, prof.sms_identity_name) else None
    who = own or display_name(prog, prof, person)
    return "- %s" % who.replace(" | ", ", ")


def record_on_behalf(db: Session, lead: Lead, *, channel: str, actor_user_id: Optional[str],
                     sender_user_id: Optional[str], message_id: Optional[str]) -> None:
    """INTERNAL AUDIT: who really sent a program message that the family saw
    as "<person> | <location>". Never raises; never changes what was sent."""
    try:
        prog = program_for_org(db, lead.organization_id)
        if prog is None:
            return
        prof = location_profile_for_lead(db, lead)
        person = person_for(db, prog, lead)
        shown = display_name(prog, prof, person) if prof else person
        from app.models.models import User
        actor = db.query(User).filter(User.id == actor_user_id).first() if actor_user_id else None
        who = (actor.full_name or actor.email) if actor else "automation"
        note = "Sent by %s on behalf of %s / %s." % (
            who, person or "the program contact", prof.official_name if prof else "no location")
        from app.routers.audit_log_router import log_action
        log_action(db, lead.organization_id, actor_user_id or sender_user_id, "program.sent_on_behalf",
                   "lead", lead.id, details={"channel": channel, "customer_saw": shown,
                                             "real_actor_user_id": actor_user_id,
                                             "automated": actor_user_id is None,
                                             "message_id": message_id},
                   note=note)
    except Exception:                                    # noqa: BLE001
        import logging
        logging.getLogger(__name__).warning("on-behalf audit failed for lead %s", getattr(lead, "id", "?"),
                                            exc_info=True)
        try:
            db.rollback()
        except Exception:                                # noqa: BLE001
            pass


def _call_line(phone) -> str:
    d = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(d) == 11 and d[0] == "1":
        d = d[1:]
    if len(d) == 10:
        return "Just reply to this text, or call us at (%s) %s-%s." % (d[:3], d[3:6], d[6:])
    return "Just reply to this text."


def context_for(db: Session, lead: Lead, channel: str = "sms",
                flyer_link: Optional[str] = None) -> Optional[Dict]:
    """Everything a message needs, or None if the lead is not in a program.

    {"ok": False, "reason": ...} when the program exists but the location does
    not resolve - the caller must not send.
    """
    prog = program_for_org(db, lead.organization_id)
    if prog is None:
        return None
    prof = location_profile_for_lead(db, lead)
    if prof is None:
        return {"ok": False, "reason": LOCATION_REVIEW_REFUSAL, "program": prog}
    reply = (prog.reply_instructions_email if channel == "email"
             else prog.reply_instructions_sms) or ""
    rec = source_record_for_lead(db, lead)
    return {
        "ok": True, "program": prog, "profile": prof,
        "display_name": display_name(prog, prof, person_for(db, prog, lead)),
        "sms_signoff": sms_signoff(prog, prof, person_for(db, prog, lead)),
        "fields": location_fields(db, prog, prof, lead.first_name, reply,
                                  rec.campaign_family if rec else None, flyer_link,
                                  last_name=getattr(lead, "last_name", None), person=person_for(db, prog, lead)),
    }


def full_name(first_name, last_name) -> str:
    """{full_name}: "Andra Bogdan" - the greeting the owner wants in place of a
    Mr./Mrs. the file does not hold (Nov 17). First name alone when there is
    no last name; "there" when there is neither."""
    first = (first_name or "").strip().title()
    last = (last_name or "").strip().title()
    return (" ".join(x for x in (first, last) if x)) or "there"


def location_fields(db: Session, prog: OutreachProgram, prof, first_name, reply: str = "",
                    family: Optional[str] = None, flyer_link: Optional[str] = None,
                    last_name: Optional[str] = None, person: Optional[str] = None) -> Dict[str, str]:
    """The fields a program message is rendered with - the ONE builder used by
    sending and by the campaign preview (#441)."""
    return {
            "first_name": (first_name or "").strip().title() or "there",
            "full_name": full_name(first_name, last_name),
            "location_name": prof.official_name,
            "primary_contact_name": (person if person else prog.primary_contact_name) or "",
            "reply_instructions": reply,
            "flyer_link": flyer_link or "",
            "location_website": prof.website or "",
            "campaign": family or "",
            # Per-cemetery contact points for outbound templates. They reach
            # the family only if the SENDER is approved to carry them: the
            # content policy strips links / phone numbers otherwise.
            "location_phone": prof.facility_phone or "",
            "call_line": _call_line(prof.facility_phone),
            # #378: the ways this location meets families, for "I can meet with you {appointment_options}."
            "appointment_options": appointment_options(prof),
            "booking_link": prof.appointment_link or "",
            "planning_guide_link": planning_guide_link(prof, db=db, family=family),
    }


PLANNING_GUIDE_DEFAULT = "https://evosyspro.live/planning-guide"
PLANNING_GUIDE_ENV = "SCI_PLANNING_GUIDE_URL"


def default_planning_guide() -> str:
    """SCI_PLANNING_GUIDE_URL when set; else the guide THIS platform serves at
    /planning-guide (same base as the hosted flyers); else the website page."""
    import os
    explicit = (os.environ.get(PLANNING_GUIDE_ENV) or "").strip()
    if explicit:
        return explicit
    try:
        from app.services.twilio_callbacks import public_api_base
        base = (os.environ.get("PROGRAM_ASSET_BASE_URL") or "").strip().rstrip("/") or public_api_base()
    except Exception:                                    # noqa: BLE001
        base = ""
    return (base + "/planning-guide") if base else PLANNING_GUIDE_DEFAULT


def brand_settings(prof) -> Dict:
    import json
    try:
        v = json.loads(getattr(prof, "brand_settings", None) or "{}")
        return v if isinstance(v, dict) else {}
    except (TypeError, ValueError):
        return {}


def appointment_ways(prof) -> List[str]:
    """The ways THIS location meets a family (#378): always at the location;
    at the family's home when its setting "home_visits" is on; by phone when
    "offer_phone_alternative" is on. Never an option the location hasn't enabled."""
    bs = brand_settings(prof) if prof is not None else {}
    ways = ["location"]
    if bs.get("home_visits"):
        ways.append("home")
    if bs.get("offer_phone_alternative"):
        ways.append("phone")
    return ways


def appointment_options(prof) -> str:
    """'here at Striffler-Hamby Mortuary, at your home, or by phone' - only the
    ways this location has enabled. Goes after "I can meet with you ..."."""
    name = getattr(prof, "official_name", None)
    here = "here at our office" if (not name or hides_location(prof)) else "here at %s" % name
    parts = {"location": here, "home": "at your home", "phone": "by phone"}
    words = [parts[w] for w in appointment_ways(prof)]
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + (", or " if len(words) > 2 else " or ") + words[-1]


def planning_guide_link(prof, db: Optional[Session] = None, family: Optional[str] = None) -> str:
    """The planning guide a family is sent to, best first:

    1. the cemetery's own link (brand_settings.planning_guide_link);
    2. the HOSTED guide the program already sends by email - the active flyer
       for the contact's campaign family (else the Veteran Planning Guide) at
       this location, served by the platform at /program-assets/<token>;
    3. the public guide (default_planning_guide): SCI_PLANNING_GUIDE_URL, else the
       platform's own /planning-guide page, else evosyspro.live/planning-guide.
    """
    own = str(brand_settings(prof).get("planning_guide_link") or "").strip()
    if own:
        return own
    if db is not None:
        hosted = hosted_planning_guide(db, prof, family)
        if hosted:
            return hosted
    return default_planning_guide()


def hosted_planning_guide(db: Session, prof, family: Optional[str] = None) -> Optional[str]:
    try:
        from app.models.program_models import CampaignFamily
        from app.services.programs.email_touches import flyer_for, public_asset_url
        for key in [k for k in (family, "veteran_planning_guide") if k]:
            fam = (db.query(CampaignFamily).filter(CampaignFamily.organization_id == prof.organization_id,
                                                   CampaignFamily.key == key).first())
            if fam is None:
                continue
            asset = flyer_for(db, prof.organization_id, fam, prof.location_id)
            if asset is not None and getattr(asset, "public_token", None):
                return public_asset_url(asset.public_token)
    except Exception:                                    # noqa: BLE001
        log.exception("hosted planning guide lookup failed for %s", getattr(prof, "location_id", "?"))
    return None


def render(template: str, fields: Dict[str, str]) -> str:
    import re
    # ONE pass: a value that itself contains "{location_website}" (customer
    # data in a name field) is inserted literally, never expanded.
    out = re.sub(r"\{(\w+)\}", lambda m: (fields.get(m.group(1)) or "") if m.group(1) in fields
                 else m.group(0), template or "")
    out = "\n".join(line.rstrip() for line in out.splitlines()).strip()
    # An empty field (no flyer yet) must not leave a hole in the message.
    out = re.sub(r"\n{3,}", "\n\n", out)
    return re.sub(r"[ \t]{2,}", " ", out)


DATA_REVIEW_REFUSAL = (
    "DATA REVIEW: the source row carries an operational note or was reported as "
    "the wrong person. Clear the review before anything is sent.")
DUPLICATE_REVIEW_REFUSAL = (
    "DUPLICATE REVIEW: this phone or email is shared with a different person in the "
    "source data. Confirm who it belongs to before anything is sent.")


HOLD_REFUSAL = (
    "ON HOLD: this contact was put on hold by a person and is excluded from outreach. "
    "Release the hold in Review before anything is sent.")
CAMPAIGN_OFF_REFUSAL = (
    "CAMPAIGN OFF: this contact's campaign is not switched on, so no automated "
    "message goes out. A person can still reply by hand.")
# #449: Oct 31 - switching Central Alabama on released its emails to every
# approved family at once while no text journey existed. A campaign that
# speaks only its own words now sends NOTHING, on any channel, to a family
# whose journey a person has not started (Campaigns > Start / Resume Journey).
JOURNEY_NOT_STARTED_REFUSAL = (
    "JOURNEY NOT STARTED: this family is approved but their journey has not been "
    "started, so nothing automated goes out yet. Start it in Campaigns.")
JOURNEY_GATED_SOURCES = (None, "cadence", "campaign", "bulk", "bulk_ai", "auto_send")


def _family_wrote_in(db: Session, lead: Lead) -> bool:
    """Has this family written to us (a reply on file)?"""
    from app.models.models import Reply
    return db.query(Reply.id).filter(Reply.lead_id == lead.id).first() is not None


def send_refusal(db: Session, lead: Lead, send_source: Optional[str] = None,
                 human_reply: bool = False) -> Optional[str]:
    """The reason this lead must not be sent to, or None. Used by every send path.

    Automated sends (anything not stamped MANUAL) also require the contact's
    campaign family to be switched on - families are created OFF.
    """
    prog = program_for_org(db, lead.organization_id)
    if prog is None:
        return None
    # #385: a lead marked a duplicate of the family's own lead is never worked -
    # the family is reached through that one lead only.
    if getattr(lead, "duplicate_of_lead_id", None) or (lead.status or "").lower() == "duplicate":
        return DUPLICATE_REVIEW_REFUSAL
    recs = records_for_lead(db, lead)
    rec = source_record_for_lead(db, lead)
    if any(getattr(r, "on_hold", False) for r in recs):
        return HOLD_REFUSAL
    if any(r.needs_data_review for r in recs):
        # Owner, Nov 25 (James Borens: "Wrong number"): the review stops
        # automated outreach to a possibly-wrong person - not a person typing
        # an answer to whoever just wrote to us ("we'll correct our records").
        if not (human_reply and _family_wrote_in(db, lead)):
            return DATA_REVIEW_REFUSAL
    if any(r.duplicate_review_reason for r in recs):
        return DUPLICATE_REVIEW_REFUSAL
    if prog.require_location_to_send and location_profile_for_lead(db, lead) is None:
        return LOCATION_REVIEW_REFUSAL
    from app.services import send_source as _ss
    # CHOOSE & SEND: in approval mode an automated send needs a person's approval
    # of this very contact. A person replying by hand (MANUAL) is not blocked.
    if send_source != _ss.MANUAL and getattr(prog, "require_send_approval", False):
        from app.services.programs import send_approval as _sa
        if not _sa.is_approved(recs):
            return _sa.NOT_APPROVED_REFUSAL
    if send_source != _ss.MANUAL and rec is not None:
        from app.models.program_models import CampaignFamily
        # #385: a record with NO campaign is never worked under another
        # campaign's words (it used to fall back to re-engagement).
        if not rec.campaign_family:
            return CAMPAIGN_OFF_REFUSAL
        key = rec.campaign_family
        # #449: read the switch from the database at THIS moment (not a copy
        # the session already holds), so an owner's pause stops the very
        # next provider call of a running batch.
        active = (db.query(CampaignFamily.is_active)
                  .filter(CampaignFamily.organization_id == lead.organization_id,
                          CampaignFamily.key == key).scalar())
        from app.services.programs import campaigns as _camp507
        if not active or _camp507.hidden_in(db, lead.organization_id, key):
            return CAMPAIGN_OFF_REFUSAL
        from app.services.programs.campaigns import OWN_COPY_KEYS
        # Cold outreach only: answering a family who wrote back or booked
        # (setter replies, appointment follow-ups) is never held by this.
        if key in OWN_COPY_KEYS and send_source in JOURNEY_GATED_SOURCES \
                and not any(getattr(r, "journey_started_at", None) for r in recs):
            return JOURNEY_NOT_STARTED_REFUSAL
    return None


def apply_email_identity(db: Session, lead: Lead, ident):
    """Set the From display name - and, once the location's alias is known to
    receive mail, the alias as From (verified domain) or Reply-To - on a
    resolved SendingIdentity for a program lead. See programs/aliases.py."""
    ctx = context_for(db, lead, channel="email")
    if ctx and ctx.get("ok") and ident is not None:
        try:
            ident.from_name = ctx["display_name"]
        except AttributeError:
            pass
        try:
            from app.services.programs import aliases as _aliases
            prog = program_for_org(db, lead.organization_id)
            _aliases.apply(prog, location_profile_for_lead(db, lead), ident)
        except AttributeError:
            pass
    return ident


def apply_sms_signoff(db: Session, lead: Lead, body: str) -> str:
    """Append "- Kerry Allan, <Location>" once, for a program lead."""
    ctx = context_for(db, lead, channel="sms")
    if not ctx or not ctx.get("ok"):
        return body
    return with_signoff(ctx["program"], ctx.get("profile"), body, person_for(db, ctx["program"], lead))


def short_identity(prog) -> Optional[str]:
    """The owner-approved short way a text names its sender, e.g. "Mike
    Simmons with Restland" (booking_policy_json "sms_short_identity"). None
    when the program has none - then the full sign-off rule applies."""
    try:
        v = (json.loads(getattr(prog, "booking_policy_json", None) or "{}") or {}).get("sms_short_identity")
    except (ValueError, AttributeError):
        return None
    v = (v or "").strip()
    person = (getattr(prog, "primary_contact_name", None) or "").strip().lower()
    # Still must name the program's own person first - never a stand-in.
    return v if v and person and v.lower().startswith(person) else None


def with_signoff(prog: OutreachProgram, prof, body: str, person: Optional[str] = None) -> str:
    """The sign-off rule, shared by sending and the campaign preview."""
    base = (prog.primary_contact_name or "").strip()
    signoff = sms_signoff(prog, prof) if (person is None or person == base) else sms_signoff(prog, prof, person)
    text = (body or "").rstrip()
    # Compared the way a person reads it: "&" = "and", spacing and case ignored.
    from app.services.programs.email_reply import _norm_sig
    text_n = _norm_sig(text)
    if _norm_sig(signoff).lstrip("-–— ") in text_n:
        return body
    # The owner's approved short sender line (Restland, Dec 7: "Mike Simmons
    # with Restland") already names the person and the business, so the long
    # sign-off is not added on top of it - that is what keeps a text to ONE.
    short = short_identity(prog)
    if short and _norm_sig(short) in text_n:
        return body
    # The message already introduces the person AND the location ("this is
    # Kerry Allan with <Location>", or a typed "Mike Simmons / Restland
    # Cemetery & Funeral Home"): a trailing sign-off would only repeat it.
    person = (person if person is not None else (prog.primary_contact_name or "")).strip()
    if prof is not None and _norm_sig(prof.official_name) in text_n and (not person or _norm_sig(person) in text_n):
        return body
    # The sign-off goes BEFORE the opt-out line, which stays last.
    from app.services.sms_content_policy import REQUIRED_OPT_OUT
    if text.endswith(REQUIRED_OPT_OUT):
        head = text[: -len(REQUIRED_OPT_OUT)].rstrip()
        return ("%s %s %s" % (head, signoff, REQUIRED_OPT_OUT)).strip()
    return ("%s %s" % (text, signoff)).strip()


def channels(prog: OutreachProgram):
    try:
        return json.loads(prog.customer_channels or "[]")
    except ValueError:
        return []


PROGRAM_CADENCE_INDUSTRY = "program"


def own_copy_campaign(db: Session, lead: Lead) -> Optional[str]:
    """The campaign key when this lead's campaign speaks ONLY its own copy."""
    if program_for_org(db, lead.organization_id) is None:
        return None
    rec = source_record_for_lead(db, lead)
    from app.services.programs.campaigns import OWN_COPY_KEYS
    return rec.campaign_family if (rec is not None and rec.campaign_family in OWN_COPY_KEYS) else None


def program_touch_text(db: Session, organization_id: str, touch_number: int) -> Optional[str]:
    """The text a program cadence gives this touch, or None.

    Only the organization's default, active cadence whose industry is
    "program" counts: a platform template (Funeral Home 9-Touch, ...) speaks in
    {advisor_name}/{org_name}, which a location program never uses."""
    from app.models.models import CadenceTemplate, CadenceTemplateTouch
    tpl = (db.query(CadenceTemplate)
           .filter(CadenceTemplate.organization_id == organization_id,
                   CadenceTemplate.is_default.is_(True), CadenceTemplate.is_active.is_(True),
                   CadenceTemplate.industry == PROGRAM_CADENCE_INDUSTRY).first())
    if tpl is None:
        return None
    t = (db.query(CadenceTemplateTouch)
         .filter(CadenceTemplateTouch.template_id == tpl.id,
                 CadenceTemplateTouch.touch_number == touch_number).first())
    if t is None or t.is_active is False or not (t.message_template or "").strip():
        return None
    return t.message_template


def program_booking_url(db: Session, lead: Lead) -> str:
    """This family's own link to the branded booking page, or "".

    Minted for the program's booking user (whose calendar the appointment
    lands on). The same pending link is reused, so a family that gets three
    texts gets one link. "" when no booking user is set or no branded host."""
    from app.models.models import User
    prog = program_for_org(db, lead.organization_id)
    uid = getattr(prog, "booking_user_id", None) if prog else None
    user = db.query(User).filter(User.id == uid, User.is_active.is_(True)).first() if uid else None
    if user is None:
        return ""
    from app.services.sms_service import get_or_create_booking_link
    from app.services.public_identity import booking_url
    link = get_or_create_booking_link(db, lead, user)
    # Location first when switched on: https://easterngate.evosyspro.live/k7q2x
    from app.services.programs.location_links import short_url
    prof = location_profile_for_lead(db, lead)
    short = "" if hides_location(prof) else short_url(db, prof, link)
    return short or booking_url(db, lead.organization_id, link.token) or ""


def time_offer_for(db: Session, lead: Lead, channel: str = "sms") -> str:
    """{time_offer}: two times the booking person really has open (read from
    the calendar at send time), else a plain "what day works" (Issue #507)."""
    try:
        from app.models.models import User
        from app.services.programs import booking_policy as bp
        prog = program_for_org(db, lead.organization_id)
        policy = bp.for_program(prog) if prog is not None else None
        uid = getattr(prog, "booking_user_id", None) if prog is not None else None
        advisor = db.query(User).filter(User.id == uid).first() if uid else None
        return bp.time_offer(db, advisor, policy, channel)
    except Exception:                                    # noqa: BLE001 - never names a time it could not verify
        import logging as _l
        _l.getLogger(__name__).exception("time offer failed for lead %s", getattr(lead, "id", None))
        return "What day this week works for you to come by?"


def tomorrow_offer_for(db: Session, lead: Lead, channel: str = "sms", short: bool = False) -> str:
    """{tomorrow_offer}: "What time tomorrow works best for you, X or Y?" with
    two times really open (booking_policy.tomorrow_offer)."""
    try:
        from app.models.models import User
        from app.services.programs import booking_policy as bp
        prog = program_for_org(db, lead.organization_id)
        policy = bp.for_program(prog) if prog is not None else None
        uid = getattr(prog, "booking_user_id", None) if prog is not None else None
        advisor = db.query(User).filter(User.id == uid).first() if uid else None
        return bp.tomorrow_offer(db, advisor, policy, channel, seed=getattr(lead, "id", None), short=short)
    except Exception:                                    # noqa: BLE001 - never names a time it could not verify
        import logging as _l
        _l.getLogger(__name__).exception("tomorrow offer failed for lead %s", getattr(lead, "id", None))
        return "What day works for you?" if short else "What day and time work best for you to come in?"


def _with_booking(db: Session, lead: Lead, template: str, fields: Dict[str, str]) -> Dict[str, str]:
    """{booking_line} -> "Pick a time that works for you: <link>" (or nothing);
    {booking_link} -> the bare link. A link is minted only when the text uses one."""
    if "{time_offer}" in (template or ""):
        fields = dict(fields, time_offer=time_offer_for(db, lead, "sms"))
    if "{tomorrow_offer}" in (template or ""):
        fields = dict(fields, tomorrow_offer=tomorrow_offer_for(db, lead, "sms"))
    if "{short_offer}" in (template or ""):
        fields = dict(fields, short_offer=tomorrow_offer_for(db, lead, "sms", short=True))
    if "{booking_line}" not in (template or "") and "{booking_link}" not in (template or ""):
        return dict(fields, booking_line="")
    from app.services import sms_programs as _sp
    if _sp.content_allowance(db, lead).get("allow_links", True) is False:
        # Links are off for this sender (carrier filtering): no link is minted
        # and the text reads cleanly without one.
        return dict(fields, booking_line="", booking_link="")
    url = program_booking_url(db, lead)
    out = dict(fields, booking_line=("Pick a time that works for you: %s" % url) if url else "")
    if url:
        out["booking_link"] = url
    return out


def cadence_text(db: Session, lead: Lead, touch_number: int) -> Optional[str]:
    """The program's own text for a cadence touch, rendered for the lead's location.

    Touch 1 uses the lead's campaign family; later touches use the program's
    re-engagement family. None (fall back to the platform template) when the
    lead is not in a program or no template applies. A lead whose location does
    not resolve gets None here and is refused by send_sms anyway.
    """
    from app.models.program_models import CampaignFamily
    ctx = context_for(db, lead, channel="sms")
    if not ctx or not ctx.get("ok"):
        return None
    rec = source_record_for_lead(db, lead)
    # FOLLOW-UP TOUCHES WITH THEIR OWN WORDS. Every follow-up used to send the
    # one re-engagement line, so a 10-day campaign said "checking in" six times.
    # When the organization's DEFAULT cadence is a program cadence
    # (industry "program", e.g. "SCI 10-Day Aggressive") and that touch carries
    # its own text, that text is used - rendered with the same location fields
    # and refused by send_sms exactly like the family text. Touch 1 always stays
    # the contact's own campaign family.
    from app.services.programs.campaigns import OWN_COPY_KEYS
    own_copy = bool(rec and rec.campaign_family in OWN_COPY_KEYS)
    if touch_number > 1 and not own_copy:
        own = program_touch_text(db, lead.organization_id, touch_number)
        if own:
            return render(own, _with_booking(db, lead, own, ctx["fields"]))
    if own_copy:
        # #441: THIS campaign's own words for THIS touch. A blank step is None
        # here, and cadence_service refuses it - never another campaign's text.
        from app.services.programs import campaigns as _camp
        fam = (db.query(CampaignFamily)
               .filter(CampaignFamily.organization_id == lead.organization_id,
                       CampaignFamily.key == rec.campaign_family).first())
        if fam is not None and _camp.hidden_in(db, lead.organization_id, fam.key):
            fam = None                       # #507: never another program's copy
        tpl = _camp.sms_for(fam, touch_number) if fam is not None else None
        if not tpl:
            return None
        return render(tpl, _with_booking(db, lead, tpl, ctx["fields"]))
    else:
        key = (rec.campaign_family if (rec and touch_number <= 1) else "re_engagement") or "re_engagement"
    fam = (db.query(CampaignFamily)
           .filter(CampaignFamily.organization_id == lead.organization_id,
                   CampaignFamily.key == key).first())
    from app.services.programs import campaigns as _camp507
    if fam is not None and _camp507.hidden_in(db, lead.organization_id, fam.key):
        fam = None                           # #507: never another program's copy
    if fam is None or not fam.sms_template:
        return None
    return render(fam.sms_template, _with_booking(db, lead, fam.sms_template, ctx["fields"]))
