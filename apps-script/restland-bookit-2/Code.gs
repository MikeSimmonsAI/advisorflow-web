/**
 * RESTLAND BOOKIT 2.0 - advisor workbook app (Google Sheets, embedded).
 *
 * This script lives in an advisor's PRIVATE workbook (copied from the owner's
 * template). It can only see this one spreadsheet (scope: spreadsheets.currentonly).
 * It holds no keys, no master-workbook id and no access to anything else.
 *
 * The EvoSys server is the source of truth. It writes this advisor's own
 * records into the tabs below, and reads the "Requests" tab: every save made
 * here is a REQUEST that the server checks (is this record this advisor's? is
 * the field allowed? are the values valid? was it already applied? was the
 * record changed since?) before anything changes. The result is written back
 * onto the request row ("Accepted" / "Rejected - why").
 *
 * Tabs (written by the server unless noted):
 *   Workspace        key / value: Advisor, Role, Last Sync, Sync Status, slot list
 *   My Appointments  this advisor's appointments
 *   My Follow-Ups    this advisor's follow-ups
 *   My Production    this advisor's recorded sales and opportunities
 *   Requests         written HERE (append-only), result columns by the server
 */

var TABS = {
  ws: 'Workspace',
  appts: 'My Appointments',
  fus: 'My Follow-Ups',
  prod: 'My Production',
  req: 'Requests'
};
var REQ_HEAD = ['Request ID', 'Submitted (CT)', 'Submitted By', 'Kind', 'Ref', 'Changes', 'Base Version',
                'Status', 'Result', 'Processed (CT)'];
var KINDS = ['appointment', 'followup', 'assessment', 'referral'];
var MAX_TEXT = 2000;

// ── menu ────────────────────────────────────────────────────────────────────
function onOpen() {
  var ui = SpreadsheetApp.getUi();
  var role = (wsMap_()['Role'] || 'advisor').toLowerCase();
  var m = ui.createMenu('RESTLAND BOOKIT')
    .addItem('Open My Workspace', 'openWorkspace')
    .addItem('My Appointments', 'openAppointments')
    .addItem('My Follow-Ups', 'openFollowUps')
    .addItem('Family Search', 'openSearch')
    .addItem('Family Needs Assessment', 'openAssessment')
    .addItem('Six Block Referrals', 'openSixBlock')
    .addItem('My Production', 'openProduction')
    .addItem('Notifications', 'openNotifications');
  if (role === 'supervisor' || role === 'owner') m.addSeparator().addItem('Supervisor Workspace', 'openSupervisor');
  if (role === 'owner') m.addItem('Administration', 'openAdmin');
  m.addSeparator().addItem('Refresh Data', 'openWorkspace').addItem('Help', 'openHelp').addToUi();
}

function open_(view) {
  var t = HtmlService.createTemplateFromFile('Index');
  t.view = view;
  SpreadsheetApp.getUi().showModalDialog(
    t.evaluate().setWidth(1180).setHeight(760).setSandboxMode(HtmlService.SandboxMode.IFRAME),
    'Restland BookIT');
}
function openWorkspace() { open_('today'); }
function openAppointments() { open_('appts'); }
function openFollowUps() { open_('fus'); }
function openSearch() { open_('search'); }
function openAssessment() { open_('assess'); }
function openSixBlock() { open_('six'); }
function openProduction() { open_('prod'); }
function openNotifications() { open_('notes'); }
function openSupervisor() { open_('sup'); }
function openAdmin() { open_('admin'); }
function openHelp() { open_('help'); }

// ── identity: fail closed ───────────────────────────────────────────────────
function actor_() {
  var email = '';
  try { email = (Session.getActiveUser().getEmail() || '').toLowerCase(); } catch (e) { email = ''; }
  if (!email) throw new Error('Your Google account could not be confirmed, so nothing can be saved. ' +
                              'Sign in to Google with your work account and reopen the workbook.');
  return email;
}

// ── reading this workbook ───────────────────────────────────────────────────
function sheet_(name) { return SpreadsheetApp.getActiveSpreadsheet().getSheetByName(name); }

function table_(name) {
  var sh = sheet_(name);
  if (!sh || sh.getLastRow() < 2) return [];
  var vals = sh.getRange(1, 1, sh.getLastRow(), sh.getLastColumn()).getDisplayValues();
  var head = vals[0];
  var out = [];
  for (var i = 1; i < vals.length; i++) {
    if (!vals[i][0]) continue;
    var o = {};
    for (var j = 0; j < head.length; j++) o[head[j]] = vals[i][j];
    out.push(o);
  }
  return out;
}

function wsMap_() {
  var sh = sheet_(TABS.ws);
  var out = {};
  if (!sh || sh.getLastRow() < 1) return out;
  sh.getRange(1, 1, sh.getLastRow(), 2).getDisplayValues().forEach(function (r) { if (r[0]) out[r[0]] = r[1]; });
  return out;
}

/** Everything the app shows, in one call. */
function getData() {
  var me = '';
  try { me = actor_(); } catch (e) { me = ''; }
  var ws = wsMap_();
  var slots = [];
  try { slots = JSON.parse(ws['Open Times'] || '[]'); } catch (e) { slots = []; }
  return {
    me: me,
    advisor: ws['Advisor'] || '',
    role: ws['Role'] || 'advisor',
    lastSync: ws['Last Sync (CT)'] || '',
    syncStatus: ws['Sync Status'] || '',
    goal: ws['Monthly Goal'] || '',
    slots: slots,
    appts: table_(TABS.appts),
    fus: table_(TABS.fus),
    prod: table_(TABS.prod),
    requests: table_(TABS.req).slice(-200)
  };
}

// ── saving: a request the server checks ─────────────────────────────────────
function clean_(v) {
  if (v === null || v === undefined) return '';
  var s = String(v).replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '');
  if (s.length > MAX_TEXT) s = s.slice(0, MAX_TEXT);
  // text that a sheet could read as a formula is stored as plain text
  if (/^[=+\-@]/.test(s)) s = "'" + s;
  return s;
}

/**
 * req = {id, kind, ref, changes: {field: value}, base}
 * Returns {ok, id, status}. The same request id twice is accepted once.
 */
function submit(req) {
  var me = actor_();
  if (!req || typeof req !== 'object') throw new Error('Nothing to save.');
  var id = String(req.id || '');
  if (!/^[A-Za-z0-9-]{8,64}$/.test(id)) throw new Error('This save has no valid request number - reopen and try again.');
  var kind = String(req.kind || '');
  if (KINDS.indexOf(kind) < 0) throw new Error('Unknown kind of change.');
  var ref = clean_(req.ref);
  if (kind !== 'referral' && !ref) throw new Error('No record selected.');
  var changes = {};
  var src = req.changes || {};
  Object.keys(src).slice(0, 60).forEach(function (k) {
    if (/^[a-z_]{1,40}$/.test(k)) changes[k] = clean_(src[k]);
  });
  if (!Object.keys(changes).length) throw new Error('Nothing changed.');

  var lock = LockService.getDocumentLock();
  if (!lock.tryLock(15000)) throw new Error('Another save is in progress - try again in a moment.');
  try {
    var sh = sheet_(TABS.req);
    if (!sh) {
      sh = SpreadsheetApp.getActiveSpreadsheet().insertSheet(TABS.req);
      sh.getRange(1, 1, 1, REQ_HEAD.length).setValues([REQ_HEAD]).setFontWeight('bold');
      sh.setFrozenRows(1);
    }
    var n = sh.getLastRow();
    if (n > 1) {
      var ids = sh.getRange(2, 1, n - 1, 1).getDisplayValues();
      for (var i = 0; i < ids.length; i++) if (ids[i][0] === id) return {ok: true, id: id, status: 'Already sent'};
    }
    var stamp = Utilities.formatDate(new Date(), 'America/Chicago', 'yyyy-MM-dd HH:mm:ss');
    sh.appendRow([id, stamp, me, kind, ref, JSON.stringify(changes), clean_(req.base), 'Pending', '', '']);
    return {ok: true, id: id, status: 'Pending'};
  } finally {
    lock.releaseLock();
  }
}

// ── drafts: kept for this person only (not shared, not synced) ──────────────
function saveDraft(key, obj) {
  actor_();
  if (!/^[A-Za-z0-9:_-]{1,80}$/.test(String(key))) return false;
  var s = JSON.stringify(obj || {});
  if (s.length > 8000) return false;
  PropertiesService.getUserProperties().setProperty('draft:' + key, s);
  return true;
}
function getDraft(key) {
  try {
    var s = PropertiesService.getUserProperties().getProperty('draft:' + key);
    return s ? JSON.parse(s) : null;
  } catch (e) { return null; }
}
function clearDraft(key) {
  PropertiesService.getUserProperties().deleteProperty('draft:' + key);
  return true;
}
