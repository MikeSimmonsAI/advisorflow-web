"""RESTLAND BOOKIT 2.0 - each advisor's private workbook (owner, Dec 4 2026).

Owner directive: BookIT runs inside Google Sheets (custom menu + dialogs) so
advisors never visit a separately hosted site, and each advisor gets a
PRIVATE workbook that holds only their own families - confidentiality comes
from what is in the file, never from hidden tabs or filters.

How it fits the existing handoff-sheet sync (restland_sheet):
  * The server stays the source of truth. On every handoff pass it writes each
    advisor's own appointments and follow-ups into their workbook
    ("My Appointments", "My Follow-Ups") plus a small "Workspace" tab
    (who, last sync, open booking times).
  * The workbook's script (spreadsheets.currentonly - it can touch nothing but
    its own file) never changes records. A save appends a REQUEST row to the
    workbook's "Requests" tab.
  * Here, each pending request is checked: the workbook is mapped to ONE
    advisor on the server; the record must be assigned to that advisor; only
    the fields that advisor may change are taken, with allowed values; the
    signed-in Google account must be the advisor's (or the owner's); a request
    id is applied at most once; a record changed since the advisor opened it
    is not overwritten. Accepted changes go down the SAME road as edits typed
    on the board (copy_to_main) - so bookings, outcomes and notes behave
    exactly as they already do. Each request gets "Accepted" / "Rejected - why".

Config (handoff_sheet settings): "advisor_books": {"<advisor name>":
{"id": "<spreadsheet id>", "email": "<advisor's Google account>"}}, and
"advisor_books_on": true. Off (the default) = nothing here runs. Set by the
owner only (POST /restland-bookit/advisor-books).

Accepted only after it is saved (owner directive, Dec 4 night): a request is
never marked Accepted, and its id never remembered, until the board edit has
gone in AND the pass that applies it to the app has committed. requests_in
only checks and queues; acknowledge() runs after team_pass commits. If the
pass fails anywhere before that, the request stays Pending and is tried again
next pass (the edits are absolute values, so a retry changes nothing twice).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

WS, APPTS, FUS, PROD, REQ = "Workspace", "My Appointments", "My Follow-Ups", "My Production", "Requests"
APPT_HEAD = ("Ref", "Date", "Time", "Family", "Phone", "How", "Home Address", "Notes / What They Said", "Status",
             "Outcome", "Sold?", "What Was Sold", "Call Link / Details", "My Notes", "Last Update", "Amount",
             "Version")
FU_HEAD = ("Ref", "Follow Up On", "Last Update", "Family", "Phone", "Why", "What They Said", "Done?",
           "Followed Up On", "What Happened", "Appt Date", "Appt Time", "How", "Home Address", "My Notes", "Version")
REQ_HEAD = ("Request ID", "Submitted (CT)", "Submitted By", "Kind", "Ref", "Changes", "Base Version", "Status",
            "Result", "Processed (CT)")
MAX_ROWS = 400
DONE_KEEP = 3000
OUTCOMES = ("Showed", "No-Show", "Rescheduled", "Cancelled")
MAX_TEXT = 2000
_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ── config ──────────────────────────────────────────────────────────────────
def books(prog) -> Dict[str, Dict[str, Any]]:
    from app.services.programs import restland_sheet as RS
    cfg = RS._cfg(prog)
    if not cfg.get("advisor_books_on"):
        return {}
    out = {}
    for name, b in (cfg.get("advisor_books") or {}).items():
        if isinstance(b, dict) and b.get("id"):
            out[str(name)] = {"id": str(b["id"]), "email": str(b.get("email") or "").strip().lower(),
                              "role": str(b.get("role") or "advisor")}
    return out


def owner_emails(prog) -> List[str]:
    from app.services.programs import restland_sheet as RS
    return [str(e).strip().lower() for e in (RS._cfg(prog).get("advisor_books_owners") or ["simmonsmj242@gmail.com"])]


# ── values ──────────────────────────────────────────────────────────────────
def _text(v) -> str:
    s = "" if v is None else str(v)
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s).strip()
    if s.startswith("'"):
        s = s[1:]                                        # the workbook's own formula guard
    return s[:MAX_TEXT]


def _ymd_to_sheet(s: str) -> str:
    """2026-12-08 -> 12/8/2026 (how the board's date cells read)."""
    y, m, d = s.split("-")
    return "%d/%d/%s" % (int(m), int(d), y)


def check(kind: str, changes: Dict[str, Any], today_ymd: str) -> Tuple[Optional[Dict[str, str]], Optional[str], List[str]]:
    """(board edits {key: value}, error, extra note lines) for one request.
    Only fields an advisor may change, with allowed values."""
    from app.services.programs import restland_sheet as RS
    c = {k: _text(v) for k, v in (changes or {}).items() if isinstance(k, str)}
    out: Dict[str, str] = {}
    notes: List[str] = []
    if kind == "appointment":
        o = c.get("outcome", "")
        if o and o not in OUTCOMES:
            return None, "Unknown outcome.", []
        if o:
            out["outcome"] = o
        if c.get("sold") not in (None, "", "Yes", "No"):
            return None, "Sold must be Yes or No.", []
        if c.get("sold"):
            out["sold"] = c["sold"]
        if o == "Showed" and not c.get("sold"):
            return None, "Say whether anything was sold.", []
        if c.get("sold") == "Yes" and not c.get("sold_what"):
            return None, "Say what was sold.", []
        for k in ("sold_what", "link", "notes"):
            if k in c:
                out[k] = c[k]
        amt = c.get("amount", "")
        if amt:
            try:
                a = float(amt.replace("$", "").replace(",", ""))
            except ValueError:
                return None, "The amount is not a number.", []
            if a < 0:
                return None, "The amount can't be negative.", []
            notes.append("Amount sold: $%s" % format(a, ",.2f"))
        if o == "Rescheduled":
            nd, nt = c.get("new_date", ""), c.get("new_time", "")
            if not (_DATE.match(nd) and nt):
                return None, "Pick the new date and time.", []
            notes.append("Family asked to reschedule to %s %s (%s) - move it on the calendar."
                         % (_ymd_to_sheet(nd), nt, c.get("new_how") or "same way"))
        if o == "No-Show" and c.get("follow_up_date"):
            notes.append("No-show - follow up on %s." % c["follow_up_date"])
        if o == "Cancelled" and c.get("cancel_reason"):
            notes.append("Cancelled: %s" % c["cancel_reason"])
    elif kind == "followup":
        r = c.get("fu_result", "")
        if r and r not in RS.WHAT_HAPPENED:
            return None, "Unknown result.", []
        for k in ("fu_result", "notes"):
            if k in c:
                out[k] = c[k]
        if c.get("fu_date"):
            if not _DATE.match(c["fu_date"]):
                return None, "The follow-up date isn't a date.", []
            out["fu_date"] = _ymd_to_sheet(c["fu_date"])
        if c.get("done") in ("TRUE", "true", "Yes"):
            out["done"] = "TRUE"
        if r == RS.WHAT_HAPPENED[0]:
            d, t, how = c.get("appt_date", ""), c.get("appt_time", ""), c.get("appt_how", "") or "At Restland"
            if not (_DATE.match(d) and t):
                return None, "Pick the appointment date and time.", []
            if d <= today_ymd:
                return None, "Same-day appointments aren't booked - pick tomorrow or later.", []
            if how not in RS.HOW_PICK:
                return None, "Unknown appointment type.", []
            if how == "At Their Home" and not c.get("appt_address"):
                return None, "Add the home address.", []
            out.update({"appt_date": _ymd_to_sheet(d), "appt_time": t, "appt_how": how,
                        "appt_address": c.get("appt_address", "")})
        if c.get("next_fu_date"):
            notes.append("Next follow-up: %s" % c["next_fu_date"])
        if c.get("next_action"):
            notes.append("Next action: %s" % c["next_action"])
    elif kind == "assessment":
        nums = {}
        for k in ("owned", "occupied", "needed", "six"):
            v = c.get(k, "")
            if v == "":
                continue
            if not v.isdigit():
                return None, "Space and referral counts must be whole numbers, zero or more.", []
            nums[k] = int(v)
        if nums.get("occupied", 0) > nums.get("owned", 0) and "owned" in nums and not c.get("correction"):
            return None, "Occupied spaces are more than owned - explain the correction.", []
        if c.get("amount"):
            try:
                if float(c["amount"].replace("$", "").replace(",", "")) < 0:
                    return None, "The amount can't be negative.", []
            except ValueError:
                return None, "The amount is not a number.", []
        labels = (("owned", "Spaces owned"), ("occupied", "Spaces occupied"), ("available", "Spaces available"),
                  ("needed", "Additional spaces needed"), ("correction", "Correction"), ("vault", "Vault"),
                  ("memorial", "Memorial"), ("memorial_additions", "Memorial additions"), ("oc", "Opening/Closing"),
                  ("paf", "PAF"), ("travel", "Travel"), ("pta", "Permission to access"),
                  ("six", "Six Block referrals"), ("outcome", "Outcome"), ("sold", "Sold?"),
                  ("sold_what", "What was sold"), ("amount", "Amount"), ("next", "Next action"),
                  ("follow", "Follow-up date"), ("status", "Status"), ("notes", "Advisor notes"))
        notes.append("FAMILY NEEDS ASSESSMENT - " + "; ".join(
            "%s: %s" % (lbl, c[k]) for k, lbl in labels if c.get(k, "") != ""))
    elif kind == "referral":
        if not c.get("name"):
            return None, "The referral needs a name.", []
        ph = re.sub(r"\D", "", c.get("phone", ""))
        if not ph and not c.get("email"):
            return None, "The referral needs a phone or an email.", []
        if ph and len(ph) not in (10, 11):
            return None, "The phone number needs 10 digits.", []
        notes.append("SIX BLOCK REFERRAL (for review - not texted until checked): %s, %s%s; %s; referred by %s; "
                     "%s; contact: %s. %s" % (c.get("name"), c.get("phone") or "", (" / " + c["email"]) if c.get("email") else "",
                                              c.get("relationship") or "relationship not given",
                                              c.get("referred_by") or "-", c.get("kind") or "Ordinary referral",
                                              c.get("contact_ok") or "not said", c.get("notes") or ""))
    else:
        return None, "Unknown kind of change.", []
    return out, None, notes


# ── one pass ────────────────────────────────────────────────────────────────
def _done_ids(prog) -> List[str]:
    from app.services.programs import restland_sheet as RS
    return list(RS._cfg(prog).get("advisor_books_done") or [])


def _remember(prog, ids: List[str]) -> None:
    from app.services.programs import restland_sheet as RS
    if not ids:
        return
    cfg = RS._cfg(prog)
    cfg["advisor_books_done"] = (list(cfg.get("advisor_books_done") or []) + ids)[-DONE_KEEP:]
    RS._save_cfg(prog, cfg)


def read_requests(client, bid: str) -> List[Dict[str, Any]]:
    got = client.spreadsheets().values().get(spreadsheetId=bid, range="'%s'!A1:J%d" % (REQ, 5000)).execute()
    vals = got.get("values") or []
    out = []
    for i, r in enumerate(vals[1:]):
        r = list(r) + [""] * (len(REQ_HEAD) - len(r))
        if str(r[7]).strip() == "Pending":
            out.append({"row": i + 2, "id": str(r[0]).strip(), "by": str(r[2]).strip().lower(),
                        "kind": str(r[3]).strip(), "ref": str(r[4]).strip(), "changes": r[5],
                        "base": str(r[6]).strip()})
    return out


def requests_in(db, prog, client, staff, known, now: datetime) -> Dict[str, Any]:
    """Check every pending request in every advisor workbook. Accepted board
    edits come back as copy_to_main tuples; notes go on the family at once."""
    from app.services.programs import restland_sheet as RS
    from app.services.volt.sheets_export import central_serial
    out: Dict[str, Any] = {"copy": [], "acks": [], "accepted": 0, "rejected": 0, "books": 0}
    bk = books(prog)
    if not bk:
        return out
    done = set(_done_ids(prog))
    owners = owner_emails(prog)
    today_ymd = RS._central(now).strftime("%Y-%m-%d")
    for name, b in bk.items():
        try:
            reqs = read_requests(client, b["id"])
        except Exception as exc:                         # noqa: BLE001 - one unreadable workbook stops nothing else
            log.warning("advisor book %s not read: %s", name, str(exc)[:200])
            continue
        out["books"] += 1
        results = []
        for q in reqs:
            status, why = "Rejected", ""
            if not _ID.match(q["id"]):
                why = "No valid request number."
            elif q["id"] in done:
                status, why = "Accepted", "Already applied."
            elif not q["by"]:
                why = "Your Google account could not be confirmed."
            elif q["by"] not in owners and (not b["email"] or q["by"] != b["email"]):
                why = "This workbook belongs to %s - signed in as %s." % (name, q["by"])
            else:
                try:
                    changes = json.loads(q["changes"] or "{}")
                    if not isinstance(changes, dict):
                        raise ValueError
                except ValueError:
                    changes = None
                if changes is None:
                    why = "The change couldn't be read."
                else:
                    tab = {"appointment": RS.APPOINTMENTS, "followup": RS.FOLLOW_UPS}.get(q["kind"])
                    ref = changes.get("source_ref") if q["kind"] == "referral" else q["ref"]
                    tab_of_ref = RS.APPOINTMENTS if ref in staff.get(RS.APPOINTMENTS, {}) else \
                        RS.FOLLOW_UPS if ref in staff.get(RS.FOLLOW_UPS, {}) else None
                    look = tab or tab_of_ref
                    cur = staff.get(look, {}).get(ref) if look else None
                    rec = known.get(ref)
                    owner_of = (cur or {}).get("assigned") or (rec.assigned_to if rec is not None else "") or ""
                    if cur is None:
                        why = "That record isn't on the board any more."
                    elif owner_of != name:
                        why = "That family isn't assigned to you."
                    else:
                        base = q["base"]
                        ver = rec.staff_changed_at.isoformat() if rec is not None and rec.staff_changed_at else ""
                        edits, err, notes = check(q["kind"], changes, today_ymd)
                        if err:
                            why = err
                        elif base and ver and base != ver and tab and any(
                                (cur.get(k) or "") not in ("", v) for k, v in (edits or {}).items() if k != "notes"):
                            why = "Someone changed this record after you opened it. Refresh and check it again."
                        else:
                            for k, v in (edits or {}).items():
                                if tab and k in RS.KEYS[tab]:
                                    out["copy"].append((tab, ref, k, v))
                            lead_id = RS._lead_for(db, look, ref)
                            # not Accepted yet: acknowledge() decides, after the pass commits
                            out["acks"].append({"book": b["id"], "row": q["row"], "id": q["id"], "ref": ref,
                                                "kind": q["kind"], "booking": bool(
                                                    (edits or {}).get("appt_date") or (edits or {}).get("appt_time")),
                                                "notes": [(lead_id, "BookIT (%s): %s" % (name, line))
                                                          for line in notes]})
                            done.add(q["id"])
                            status = "Queued"
            if status == "Queued":
                continue
            out["accepted" if status == "Accepted" else "rejected"] += 1
            results.append({"range": "'%s'!H%d:J%d" % (REQ, q["row"], q["row"]),
                            "values": [[status if status == "Accepted" else "Rejected", why, central_serial(now)]]})
        if results:
            try:
                client.spreadsheets().values().batchUpdate(
                    spreadsheetId=b["id"], body={"valueInputOption": "RAW", "data": results}).execute()
            except Exception as exc:                     # noqa: BLE001 - the ids are remembered, so a retry is a no-op
                log.warning("advisor book %s results not written: %s", name, str(exc)[:200])
    return out


def acknowledge(db, prog, client, acks: List[Dict[str, Any]], booking_results: Dict[str, str],
                now: datetime) -> Dict[str, int]:
    """Called by team_pass AFTER its commit: the board edits are in and the
    app has applied them. Notes and the remembered ids go in one commit; only
    then does the workbook hear Accepted. A booking the app refused says so."""
    from app.services.programs import restland_sheet as RS
    from app.services.volt.sheets_export import central_serial
    got = {"accepted": 0, "problem": 0}
    if not acks:
        return got
    for a in acks:
        for lead_id, line in a["notes"]:
            RS._note(db, prog.organization_id, lead_id, line)
    cfg = RS._cfg(prog)
    cfg["advisor_books_done"] = (list(cfg.get("advisor_books_done") or []) + [a["id"] for a in acks])[-DONE_KEEP:]
    RS._save_cfg(prog, cfg)
    db.commit()                                          # the point of no return: saved, so say so
    stamp = RS._ct_text(now)
    by_book: Dict[str, List[Dict[str, Any]]] = {}
    for a in acks:
        booked = booking_results.get(a["ref"], "")
        if a["booking"] and booked and not booked.startswith("Booked"):
            status, why = "Problem", "Saved, but the appointment was not booked: %s" % booked
            got["problem"] += 1
        else:
            status, why = "Accepted", "Applied %s.%s" % (stamp, (" " + booked) if booked else "")
            got["accepted"] += 1
        by_book.setdefault(a["book"], []).append({"range": "'%s'!H%d:J%d" % (REQ, a["row"], a["row"]),
                                                  "values": [[status, why[:MAX_TEXT], central_serial(now)]]})
    for bid, data in by_book.items():
        try:
            client.spreadsheets().values().batchUpdate(
                spreadsheetId=bid, body={"valueInputOption": "RAW", "data": data}).execute()
        except Exception as exc:                         # noqa: BLE001 - remembered: next pass says "Already applied"
            log.warning("advisor book results not written: %s", str(exc)[:200])
    return got


def _rows_for(name: str, rows, staff, known, today_serial: float) -> Tuple[List[List[Any]], List[List[Any]]]:
    from app.services.programs import restland_sheet as RS
    from app.services.volt.sheets_export import central_serial

    def mine(tab, rid):
        cur = staff[tab].get(rid) or {}
        rec = known.get(rid)
        return (cur.get("assigned") or (rec.assigned_to if rec is not None else "") or "") == name

    def ver(rec):
        return rec.staff_changed_at.isoformat() if rec is not None and rec.staff_changed_at else ""

    appts = []
    for r in rows.get(RS.APPOINTMENTS) or []:
        rid = str(r[0])
        if not mine(RS.APPOINTMENTS, rid):
            continue
        if isinstance(r[2], (int, float)) and r[2] < today_serial - 60:
            continue
        cur, rec = staff[RS.APPOINTMENTS].get(rid) or {}, known.get(rid)
        appts.append([rid, r[2], r[3], r[5], r[6], r[8], r[9], r[11], r[10], cur.get("outcome", ""),
                      cur.get("sold", ""), cur.get("sold_what", ""), cur.get("link", ""), cur.get("notes", ""),
                      central_serial(rec.staff_changed_at) if rec is not None and rec.staff_changed_at else "",
                      "", ver(rec)])
    appts.sort(key=lambda x: (x[1] if isinstance(x[1], (int, float)) else 1e9))
    fus = []
    for r in rows.get(RS.FOLLOW_UPS) or []:
        rid = str(r[0])
        cur, rec = staff[RS.FOLLOW_UPS].get(rid) or {}, known.get(rid)
        if not mine(RS.FOLLOW_UPS, rid) or str(r[8] or "") != "Open" or (cur.get("done") or "").upper() == "TRUE":
            continue
        last = rec.staff_changed_at or rec.assigned_at if rec is not None else None
        fus.append([rid, r[6], central_serial(last) if last else "", r[2], r[3], r[5], r[7], False,
                    cur.get("fu_date", ""), cur.get("fu_result", ""), cur.get("appt_date", ""),
                    cur.get("appt_time", ""), cur.get("appt_how", ""), cur.get("appt_address", ""),
                    cur.get("notes", ""), ver(rec)])
    return appts[-MAX_ROWS:], fus[:MAX_ROWS]


def _block(tab: str, head, data: List[List[Any]]) -> List[Dict[str, Any]]:
    from app.services.volt.sheets_export import column
    width = len(head)
    body = [list(r) for r in data] + [[""] * width for _ in range(max(0, MAX_ROWS - len(data)))]
    return [{"range": "'%s'!A1:%s%d" % (tab, column(width), MAX_ROWS + 1), "values": [list(head)] + body}]


def write_books(db, prog, client, rows, staff, known, now: datetime) -> Dict[str, Any]:
    """Each advisor's own rows -> their workbook. Nothing else goes in."""
    from app.services.programs import restland_sheet as RS
    from app.services.volt.sheets_export import central_serial
    out: Dict[str, Any] = {"written": 0, "failed": []}
    bk = books(prog)
    if not bk:
        return out
    today_serial = int(central_serial(now))
    slots = open_times(db, prog)
    for name, b in bk.items():
        appts, fus = _rows_for(name, rows, staff, known, today_serial)
        ws = [["Advisor", name], ["Role", b["role"]], ["Last Sync (CT)", RS._ct_text(now)],
              ["Sync Status", "OK - %d appointments, %d follow-ups" % (len(appts), len(fus))],
              ["Monthly Goal", ""], ["Open Times", json.dumps(slots)],
              ["About", "Written by the Restland system. Use the RESTLAND BOOKIT menu."]]
        data = _block(APPTS, APPT_HEAD, appts) + _block(FUS, FU_HEAD, fus) + \
            [{"range": "'%s'!A1:B7" % WS, "values": ws}]
        try:
            client.spreadsheets().values().batchUpdate(
                spreadsheetId=b["id"], body={"valueInputOption": "RAW", "data": data}).execute()
            out["written"] += 1
        except Exception as exc:                         # noqa: BLE001
            out["failed"].append(name)
            log.warning("advisor book %s not written: %s", name, str(exc)[:200])
    return out


def open_times(db, prog) -> List[Dict[str, str]]:
    """The next open booking times (never today), for the follow-up form."""
    try:
        from app.services.programs import appointments as A
        slots, _why = A.available_slots(db, prog, want=8, days=14)
    except Exception:                                    # noqa: BLE001 - the form still takes any date/time
        return []
    out = []
    for s in slots or []:
        h = s.hour % 12 or 12
        t = "%d:%02d %s" % (h, s.minute, "AM" if s.hour < 12 else "PM")
        out.append({"date": s.strftime("%Y-%m-%d"), "time": t, "label": s.strftime("%a %b ") + str(s.day) + " - " + t})
    return out
