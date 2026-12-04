# Restland BookIT 2.0 - advisor workbook script

Bound to the owner's TEMPLATE workbook; each advisor's private workbook is a copy.

- Scope `spreadsheets.currentonly`: the script can only read/write its own workbook.
  No keys, no master-workbook id, no network access.
- Saves are appended to the workbook's `Requests` tab. The EvoSys server
  (`app/services/programs/advisor_books.py`) checks each request - record owner,
  allowed fields and values, signed-in account, applied once, not stale - and
  writes Accepted / Rejected back.
- The server writes `Workspace`, `My Appointments`, `My Follow-Ups` (only that
  advisor's rows). Off unless `handoff_sheet.advisor_books_on` is true.

Push with clasp from this folder (`clasp push`), script id in `.clasp.json` (not committed).
