"""Bede's backup setup: four short pages in the browser.

    1. Introduction        Set up backups, or Set up later
    2. Recovery key        shown once, print or save it, then type two parts back
    3. Where to keep it    a destination the adult picks from what is plugged in
    4. Create and check    make the backup, then prove it opens and restores

Started by backup-setup.sh (macOS and Linux), in a container on Bede's own
database network; see that script for what is mounted and why. Run from this
folder by the tests.

What this program will not do: write the recovery key anywhere, send anything
off this computer itself, turn on any cloud storage or sign in to any account,
or change the live database (it reads through the read-only backup role).
"""
from __future__ import annotations

import html
import json
import os
import secrets
import sys
import threading
import time
from dataclasses import asdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import backup_core as core  # noqa: E402
import recovery_key  # noqa: E402
import recovery_core  # noqa: E402

sys.path.insert(0, str(HERE.parent / "user_guide"))
import guide_help  # noqa: E402

BEDE_DIR = Path(os.environ.get("BEDE_DIR", "/bede"))
PORT = int(os.environ.get("BACKUP_WIZARD_PORT", "8766"))
BIND = os.environ.get("BACKUP_WIZARD_BIND", "0.0.0.0")
STATE_NAME = ".backup-setup.json"
EXIT_DONE, EXIT_LATER = 0, 3

_TOKEN = secrets.token_urlsafe(24)
_lock = threading.RLock()
_shutdown = threading.Event()
_exit = {"code": EXIT_LATER}

# Everything the pages need. The key lives only in this dictionary, in this
# process, and is never written, logged or put in a URL.
S: dict = {}


# ── State that survives an interruption (never the key) ────────────────────

def _state_path() -> Path:
    return BEDE_DIR / "backups" / STATE_NAME


def load_saved() -> dict:
    try:
        data = json.loads(_state_path().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state() -> None:
    keep = {k: S[k] for k in ("key_confirmed_at", "verifier", "key_shown_unconfirmed",
                              "destination", "deferred_at", "last_backup_at", "last_check")
            if S.get(k) is not None}
    folder = _state_path().parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = folder / (STATE_NAME + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(keep, f)
    os.replace(tmp, _state_path())


def reset(env: dict | None = None, destinations: list | None = None) -> None:
    """Fresh state for a new run (also used by the tests)."""
    saved = load_saved()
    S.clear()
    S.update(saved)
    S["env"] = env if env is not None else core.read_env(BEDE_DIR / ".env")
    S["type"] = core.setup_type(S["env"])
    S["destinations"] = destinations if destinations is not None else core.parse_destinations(
        os.environ.get("BEDE_DESTINATIONS", ""), BEDE_DIR)
    S["key"] = None
    S["positions"] = None
    # A key that was shown but never confirmed is not kept and never used;
    # the next run says so before showing a new one.
    S["replaced_unconfirmed"] = bool(saved.get("key_shown_unconfirmed")) and not saved.get("key_confirmed_at")
    S["status_written"] = None
    S["report"] = None
    S["result"] = None
    S["error"] = None


def dests() -> list:
    """The places to offer right now: this computer, what the launcher found
    (network shares, cloud folders, any --folder), and every drive plugged in
    at this moment."""
    live = core.scan_removable(os.environ.get("BEDE_REMOVABLE_ROOTS", ""),
                               set(filter(None, os.environ.get("BEDE_REMOVABLE_EXCLUDE", "").split("|"))))
    fixed = S.get("destinations") or []
    taken = {d.path for d in fixed}
    return fixed + [d for d in live if d.path not in taken]


def role() -> str:
    return "administrator" if S.get("type") == "school" else "parent"


# ── Page shell ───────────────────────────────────────────────────────────────

CSS = """
*,*::before,*::after{box-sizing:border-box}
body{font-family:Georgia,Cambria,'Times New Roman',serif;background:#faf6ec;color:#1c2438;
 max-width:40rem;margin:0 auto;padding:2rem 1.25rem;line-height:1.55;overflow-wrap:anywhere}
h1,h2{font-family:'Palatino Linotype',Palatino,serif;line-height:1.25}
h1{font-size:1.5rem;margin:0 0 .5rem}
h1[tabindex="-1"]:focus{outline:none}
.steps{font-size:.875rem;color:#4d4a42;margin:0 0 1rem}
.brand{display:flex;gap:1rem;align-items:center;margin:0 0 1.25rem}
.brand img{width:clamp(3rem,5vw + 2rem,5rem);height:auto;aspect-ratio:1;border-radius:50%;
 object-fit:cover;border:3px solid #b8860b}
p{margin:.5rem 0 1rem}
.actions{display:flex;flex-wrap:wrap;gap:.75rem;margin-top:1.5rem}
.actions form{margin:0;display:flex}
button,.button{font:inherit;font-weight:600;min-height:2.75rem;padding:0 1.25rem;border-radius:999px;
 border:2px solid #1c2438;background:#1c2438;color:#faf6ec;cursor:pointer;text-decoration:none;
 display:inline-flex;align-items:center;justify-content:center}
.secondary{background:#faf6ec;color:#1c2438}
button:focus-visible,.button:focus-visible,input:focus-visible,summary:focus-visible,a:focus-visible{
 outline:3px solid #1c2438;outline-offset:2px;box-shadow:0 0 0 5px #e0b84a}
.key{font-family:'Courier New',Courier,monospace;font-size:clamp(1.05rem,3.6vw,1.5rem);font-weight:700;
 letter-spacing:.06em;background:#fffdf7;border:2px dashed #b8860b;border-radius:.75rem;padding:1rem;
 text-align:center;word-spacing:.2em}
.key span{white-space:nowrap}
label{display:block;font-weight:600;margin:1rem 0 .375rem}
input[type=text]{font:inherit;font-size:1rem;width:100%;max-width:16rem;min-height:2.75rem;padding:.5rem .75rem;
 border:1px solid #a9aebb;border-radius:.5rem;font-family:'Courier New',Courier,monospace}
input.wide{max-width:100%}
.error{background:#f8ece8;border:1px solid #e3c3bb;color: #6f2b20;padding:.75rem 1rem;border-radius:.5rem;margin:0 0 1rem}
.warn{background:#fdf6e3;border:1px solid #e9d8a6;color:#5e4708;padding:.75rem 1rem;border-radius:.5rem;margin:1rem 0}
.ok{background:#eceef4;border:1px solid #c3c8d6;color:#1c2438;padding:.75rem 1rem;border-radius:.5rem;margin:1rem 0}
.choice{display:block;border:2px solid #d9d4c7;border-radius:.625rem;padding:.75rem 1rem;margin:.625rem 0;cursor:pointer;background:#fffdf7}
.choice:has(input:checked){border-color:#1c2438;background:#eceef4}
.choice.unavailable{border-style:dashed;cursor:default;background:#faf6ec}
.choice input{width:1.125rem;height:1.125rem;margin-right:.5rem;vertical-align:-.15rem;accent-color:#1c2438}
.choice small{display:block;color:#4d4a42;font-weight:400;margin-top:.25rem}
details{margin:1rem 0}
summary{min-height:2.75rem;display:flex;align-items:center;cursor:pointer;font-weight:600}
ul.checks{list-style:none;padding:0}
ul.checks li{padding:.4rem 0 .4rem 1.75rem;position:relative}
ul.checks li::before{position:absolute;left:0;font-weight:700}
ul.checks li.pass::before{content:'\\2713';color:#1c2438}
ul.checks li.fail::before{content:'\\2717';color: #6f2b20}
ul.checks li.skip::before{content:'\\2013';color:#4d4a42}
.watch{color:#1c2438;background:#eceef4;border:1px solid #c3c8d6;padding:.5rem .75rem;border-radius:.5rem}
.badge{display:inline-block;margin-left:.5rem;padding:0 .5rem;border-radius:999px;background:#e0b84a;color:#1c2438;font-size:.8125rem;font-weight:600}
pre{white-space:pre-wrap;background:#f1e7d2;padding:.75rem;border-radius:.5rem;font-size:.8125rem}
@media (max-width:30rem){body{padding:1.25rem 1rem}}
@media print{body{background:#fff;max-width:none}.no-print{display:none!important}
 .print-only{display:block!important}.key{border:2px solid #000}}
.print-only{display:none}
"""

JS = """
document.addEventListener('click', function (e) {
  var t = e.target.closest('[data-print]');
  if (t) { e.preventDefault(); window.print(); }
});
document.addEventListener('submit', function (e) {
  var b = e.target.querySelector('[data-busy]');
  if (b) { b.disabled = true; b.textContent = b.getAttribute('data-busy'); }
});
// On "Where to keep it": look for drives every few seconds. Only the drive
// names are fetched; the full list (which tests each drive) is fetched only
// when a drive was plugged in or out. The choice already made, the cloud
// tick and keyboard focus are kept, and the change is announced.
function byValue(root, value) {
  var inputs = root.querySelectorAll('input[name=dest]');
  for (var i = 0; i < inputs.length; i++) { if (inputs[i].value === value) { return inputs[i]; } }
  return null;
}
window.addEventListener('load', function () {
  var f = document.querySelector('[data-focus]');
  if (f) { f.focus(); }
  // While records are being brought back the tool stops and starts again
  // (launch.sh stops and starts Bede's app); keep asking until it has finished.
  var poll = document.querySelector('[data-poll]');
  if (poll) {
    setInterval(function () {
      fetch(poll.getAttribute('data-poll'), { cache: 'no-store' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { if (d && d.settled) { location.href = '/recover/result'; } })
        .catch(function () {});
    }, 2000);
  }
  var watch = document.querySelector('[data-live]');
  var places = document.getElementById('places');
  if (!watch || !places) { return; }
  var url = watch.getAttribute('data-live');
  var known = null;
  function get(u) {
    return fetch(u, { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; });
  }
  function swap(data, added, gone) {
    var picked = places.querySelector('input[name=dest]:checked');
    var ticked = places.querySelector('input[name=cloud_ok]:checked');
    var focused = places.contains(document.activeElement) ? document.activeElement.value : null;
    places.innerHTML = data.html;
    var again = picked && byValue(places, picked.value);
    if (again && !again.disabled) { again.checked = true; }
    var box = places.querySelector('input[name=cloud_ok]');
    if (ticked && box) { box.checked = true; }
    var back = focused && byValue(places, focused);
    if (back) { back.focus(); }
    watch.textContent = added.length
      ? 'Found ' + added.join(', ') + '. It is in the list below.'
      : gone.join(', ') + (gone.length > 1 ? ' were' : ' was') + ' unplugged.';
  }
  function tick() {
    get(url).then(function (data) {
      if (!data) { return; }
      if (known !== null) {
        var added = data.names.filter(function (n) { return known.indexOf(n) < 0; });
        var gone = known.filter(function (n) { return data.names.indexOf(n) < 0; });
        if (added.length || gone.length) {
          get(url + '&full=1').then(function (full) { if (full) { swap(full, added, gone); } });
        }
      }
      known = data.names;
    }).catch(function () {});
  }
  tick();
  setInterval(tick, 2500);
});
"""

STEP_NAMES = ["Introduction", "Recovery key", "Where to keep it", "Create and check"]


# The guide section each step's "Help with this page" link opens (guide_help.py).
STEP_HELP = {1: "backups", 2: "backup-key", 3: "backup-place", 4: "backup-check"}


def page(title: str, body: str, step: int | None = None, help: str | None = None) -> str:
    section = help or STEP_HELP.get(step or 0, "backups")
    steps = ""
    if step:
        steps = f'<p class="steps">Step {step} of 4: {STEP_NAMES[step - 1]}</p>'
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{html.escape(title)} – Bede backups</title>'
        f'<style>{CSS}{guide_help.CSS}</style><script src="/app.js" defer></script></head><body><main>'
        '<div class="brand no-print"><img src="/bede-icon.png" alt=""><div>'
        '<strong>Bede backups</strong></div></div>'
        f'{steps}{guide_help.help_link(section)}<h1 tabindex="-1" {"" if "data-focus" in body else "data-focus"}>{html.escape(title)}</h1>'
        f'{body}</main></body></html>'
    )


def form(action: str, label: str, *, cls: str = "", fields: str = "", busy: str = "") -> str:
    busy_attr = f' data-busy="{html.escape(busy)}"' if busy else ""
    return (f'<form method="post" action="{action}"><input type="hidden" name="t" value="{_TOKEN}">'
            f'{fields}<button type="submit" class="{cls}"{busy_attr}>{html.escape(label)}</button></form>')


def back(href: str) -> str:
    return f'<a class="button secondary" href="{href}">Back</a>'


def error_box(message: str) -> str:
    return f'<div class="error" role="alert" tabindex="-1" data-focus>{message}</div>' if message else ""


# ── Pages ────────────────────────────────────────────────────────────────────

def render_intro() -> str:
    status = ""
    if S.get("deferred_at") and not S.get("last_backup_at"):
        status = '<div class="warn"><strong>Backup setup incomplete.</strong> No backup has been made yet.</div>'
    elif S.get("last_backup_at"):
        status = f'<div class="ok">Last backup made {html.escape(_day(S["last_backup_at"]))}.</div>'
    body = (
        f"{status}"
        "<p>A backup is a locked copy of your learners' records, kept somewhere other than this "
        "computer. If this computer fails or is lost, the backup and its recovery key bring the "
        "records back.</p>"
        '<div class="actions">'
        + form("/start", "Set up backups")
        + form("/later", "Set up later", cls="secondary")
        + "</div>"
        "<details><summary>What does this do?</summary>"
        "<p>Bede makes a recovery key for you to keep, saves an encrypted copy of the database "
        "where you choose, then opens and restores that copy in a separate temporary database to "
        "check it. Nothing is sent anywhere by Bede, and no account is linked.</p></details>"
        # A separate task, never a step of setting up backups.
        '<h2 class="other-task">Lost records?</h2>'
        "<p>If records were lost or this computer was replaced, Bede can bring them back from a backup.</p>"
        '<p><a class="button secondary" href="/recover">Get my records back</a></p>'
    )
    return page("Back up your Bede records", body, step=1)


def render_later() -> str:
    body = (
        '<div class="warn" role="status"><strong>Backup setup incomplete.</strong> '
        "Bede has not made a backup you could recover from.</div>"
        f"<p>The {role()} page in Bede shows this until backups are set up. To set them up, "
        "double-click backup-setup in the Bede folder again.</p>"
        + _status_note()
        + '<div class="actions">' + form("/close", "Close") + "</div>"
    )
    return page("Backups are not set up yet", body)


def render_key(error: str = "") -> str:
    if S.get("key_confirmed_at") and not S.get("key"):
        return render_key_confirmed_earlier()
    notice = ""
    if S.get("replaced_unconfirmed"):
        notice = ('<div class="warn"><strong>This is a new key.</strong> The key shown last time was '
                  "never confirmed, so Bede did not keep it and will not use it. Throw away any copy "
                  "of that one.</div>")
    key = S["key"].lower()
    shown = " ".join(f"<span>{html.escape(part)}</span>" for part in key.split("-"))
    body = (
        f"{error_box(error)}{notice}"
        "<p>This key unlocks your backups. Bede does not keep a copy, so without it the backups "
        "cannot be opened, by you or by anyone.</p>"
        f'<div class="key" aria-label="Recovery key">{shown}</div>'
        '<div class="actions no-print">'
        '<button type="button" class="secondary" data-print>Print the key</button>'
        f'<a class="button secondary" href="/key.txt?t={_TOKEN}" download="bede-recovery-key.txt">Save the key as a file</a>'
        "</div>"
        "<p>Keep it apart from this computer and from your backups: on paper filed away, or in a "
        "password manager on another device.</p>"
        f'<div class="print-only"><p>Bede backup recovery key, made {html.escape(_day(_now()))}. '
        "Keep this apart from the computer and its backups.</p></div>"
        '<details class="no-print"><summary>Did the print or save work?</summary>'
        "<p>Bede cannot tell whether printing or saving worked. The next step checks: you type two "
        "parts of the key back from your saved copy.</p></details>"
        '<div class="actions no-print">' + back("/") + form("/key/next", "Continue") + "</div>"
    )
    return page("Your recovery key", body, step=2)


def render_key_confirmed_earlier() -> str:
    body = (
        f'<p>You confirmed your recovery key on {html.escape(_day(S["key_confirmed_at"]))}. '
        "Bede did not keep a copy. You will type it when the backup is made.</p>"
        '<div class="actions">' + back("/") + form("/key/next", "Continue") + "</div>"
    )
    return page("Your recovery key", body, step=2)


def render_key_check(error: str = "", values: dict | None = None) -> str:
    values = values or {}
    a, b = S["positions"]
    fields = "".join(
        f'<label for="g{n}">Part {n} of your key</label>'
        f'<input type="text" id="g{n}" name="g{n}" autocomplete="off" autocapitalize="none" '
        f'spellcheck="false" inputmode="text" maxlength="9" value="{html.escape(values.get(f"g{n}", ""))}"'
        f'{" aria-invalid=true" if error else ""}>'
        for n in (a, b))
    body = (
        f"{error_box(error)}"
        f"<p>From the copy you printed or saved (not this screen), type part {a} and part {b} of the "
        "key. Parts are counted after the word bede.</p>"
        f'<form method="post" action="/key/check"><input type="hidden" name="t" value="{_TOKEN}">{fields}'
        '<div class="actions"><a class="button secondary" href="/key">Show the key again</a>'
        '<button type="submit">Check</button></div></form>'
        '<div class="actions">' + back("/key") + "</div>"
    )
    return page("Check your saved key", body, step=2)


_KIND_WORDS = {
    "removable": "Removable drive",
    "network": "Network drive",
    "cloud_folder": "Cloud drive folder",
    "folder": "Folder",
    "this_computer": "This computer",
}
CONTACT = "bede@agnusdei.ai"


def _problem_text(check, need: int) -> str:
    """What is wrong with a place, and what the adult can do about it."""
    problem = check.problem
    if problem == "missing":
        return "Not connected. Plug it in, wait until it appears on this computer, then choose Check again."
    if problem == "not_folder":
        return "This is a file, not a folder. Choose another place."
    if problem == "read_only":
        return ("Bede cannot save here. The drive may be locked (some have a small switch on the side) "
                "or set up for another kind of computer. Choose another place or another drive.")
    if problem == "full":
        return (f"Not enough room: needs about {core.size_words(need)}, has "
                f"{core.size_words(check.free_bytes)} free. Delete old files from it, or choose another place.")
    if problem == "inside_bede":
        return "This is inside the Bede folder, so it is not a separate copy. Choose another place."
    return "Bede could not use this folder. Choose another place."


def destination_choices() -> tuple[str, list]:
    """The suggestion and the list of places, as HTML, and the names shown.
    Built fresh each time, so a drive plugged in a moment ago is in it."""
    need = _need()
    places = dests()
    checks = {d.id: core.check_destination(d, need, BEDE_DIR) for d in places}
    S["checks"] = checks
    tip = core.recommend(places, checks, S.get("type", "home"), need)
    rows = []
    for d in places:
        check = checks[d.id]
        ok = check.ok
        title = (f"{_KIND_WORDS.get(d.kind, 'Folder')}: {html.escape(d.label)}"
                 if d.kind != "this_computer" else "This computer only")
        if d.id == tip.dest_id:
            title += ' <strong class="badge">Suggested</strong>'
        notes = []
        if d.kind == "this_computer":
            notes.append("Limited: protects against mistakes, not against a failed or lost computer.")
        elif d.same_disk and d.kind != "cloud_folder":
            notes.append("On the same disk as Bede, so it does not protect against a failed disk.")
        if d.kind == "cloud_folder":
            notes.append("Your own cloud app uploads this folder, not Bede. Choosing it means an "
                         "encrypted copy leaves this computer through that app.")
        if ok and d.kind != "this_computer":
            notes.append(f"{core.size_words(check.free_bytes)} free.")
        if not ok:
            notes.append(_problem_text(check, need))
        if ok and check.key_files:
            notes.append("A file here looks like a saved recovery key. Move it somewhere else: "
                         "the key must not be kept with the backups.")
        disabled = "" if ok else " disabled"
        checked = " checked" if ok and S.get("destination_id") == d.id else ""
        rows.append(
            f'<label class="choice{"" if ok else " unavailable"}"><input type="radio" name="dest" '
            f'value="{html.escape(d.id)}"{disabled}{checked}>{title}'
            f'<small>{" ".join(notes)}</small></label>')
    cloud_tick = (
        '<label class="choice" id="cloud-ok-row"><input type="checkbox" name="cloud_ok" value="1">'
        "If I choose a cloud drive folder: I understand the encrypted backup will be uploaded by "
        "my own cloud app.</label>"
        if any(d.kind == "cloud_folder" for d in places) else "")
    tip_box = f'<div class="{"ok" if tip.dest_id else "warn"}">{html.escape(tip.text)}</div>'
    body = (f'{tip_box}<fieldset style="border:0;padding:0;margin:0"><legend style="font-weight:600">'
            f'Destination</legend>{"".join(rows)}</fieldset>{cloud_tick}')
    return body, [d.label for d in places if d.kind == "removable"]


def render_destination(error: str = "") -> str:
    choices, _ = destination_choices()
    watching = bool(os.environ.get("BEDE_REMOVABLE_ROOTS"))
    live = (f'<p class="watch" id="watch" role="status" aria-live="polite" data-live="/destination/live?t={_TOKEN}">'
            "Plug in a USB drive at any time; it appears here by itself.</p>" if watching else "")
    body = (
        f"{error_box(error)}"
        "<p>Pick where Bede saves the backup. A drive or folder apart from this computer protects "
        "against losing it.</p>"
        f"{live}"
        f'<form method="post" action="/destination"><input type="hidden" name="t" value="{_TOKEN}">'
        f'<div id="places">{choices}</div>'
        '<div class="actions"><button type="submit">Continue</button></div></form>'
        '<div class="actions">' + back("/key/check") + form("/destination/recheck", "Check again", cls="secondary")
        + form("/later", "Set up later", cls="secondary") + "</div>"
        "<details><summary>My drive or folder is not listed</summary>"
        "<p>Plug the drive in and wait a few seconds: it appears in the list by itself. If it still "
        "does not, unplug it and plug it in again. To use a particular folder, close this page and "
        "run <code>./backup-setup.sh --folder /path/to/folder</code>.</p></details>"
        "<details><summary>Which should I choose?</summary>"
        "<p>A USB drive you keep in another room or house is simplest for most homes. A school's "
        "network drive suits a school, since its own IT keeps copies too. A cloud drive folder works "
        "if you already use iCloud or Google Drive; the backup is encrypted before your app uploads "
        "it. This computer only is a last resort.</p></details>"
    )
    return page("Where to keep the backup", body, step=3)


def render_create(error: str = "", typed: str = "", extra: str = "") -> str:
    d = _chosen()
    key_field = ""
    if not S.get("key"):
        key_field = (
            '<label for="key">Your recovery key</label>'
            f'<input class="wide" type="text" id="key" name="key" autocomplete="off" spellcheck="false" '
            f'value="{html.escape(typed)}"{" aria-invalid=true" if error else ""}>'
            '<p>Type or paste it from your saved copy. Bede uses it for this backup only and does not keep it.</p>')
    where = "this computer" if d.kind == "this_computer" else html.escape(d.label)
    size = S.get("db_bytes")
    size_line = ""
    if size:
        size_line = (f"<p>Your records take about {core.size_words(size)} in Bede's database. The backup "
                     "is compressed, so it is usually smaller, and saved in files of at most "
                     f"{core.size_words(core.PART_BYTES)} each.</p>")
    body = (
        f"{error_box(error)}{extra}"
        f"<p>Bede will save an encrypted backup to <strong>{where}</strong>, then check it by opening "
        "and restoring it in a separate temporary database. Your learners' records are not changed.</p>"
        f"{size_line}"
        "<p>This can take a few minutes. Keep this page open.</p>"
        f'<form method="post" action="/create"><input type="hidden" name="t" value="{_TOKEN}">{key_field}'
        '<div class="actions"><button type="submit" data-busy="Working… keep this page open">'
        "Create and check the backup</button></div></form>"
        '<div class="actions">' + back("/destination") + "</div>"
    )
    return page("Create and check", body, step=4, help="backup-problems" if error else None)


def render_result() -> str:
    r, rep, d = S["result"], S["report"], _chosen()
    where = "this computer" if d.kind == "this_computer" else d.label
    files = len(r.parts) + 1
    items = [
        ("written", f"Saved {files} files to {where} and read them back in full."),
        ("decrypted", "Opened every file with your recovery key; none had been changed."),
        ("restored", f"Restored the backup into a separate temporary database: all {rep.tables} tables "
                     f"({rep.rows} rows in all), each matching this computer's database at the "
                     "moment of the backup. The temporary database was then deleted."),
        ("readable", "The settings saved with the backup unlock the restored records."),
    ]
    lines = []
    failed = False
    for name, text in items:
        passed = getattr(rep, name)
        if passed and not failed:
            lines.append(f'<li class="pass">{html.escape(text)}</li>')
        elif not failed:
            failed = True
            lines.append(f'<li class="fail">{html.escape(_FAIL_WORDS[name])}</li>')
        else:
            lines.append('<li class="skip">Not checked, because the step above failed.</li>')
    serious = ""
    actions = form("/close", "Finish")
    if rep.readable:
        headline = ("Backup made and checked" if d.separate else "Backup made and checked, on this computer only")
        verdict = ('<div class="ok" role="status">Recovery checked: this backup restores, and its records can be read.</div>'
                   if d.separate else
                   '<div class="warn" role="status">This backup is on this computer only. It protects against '
                   "mistakes, not against a failed or lost computer. Disaster recovery is not set up.</div>")
    else:
        headline = "The backup did not pass its check"
        stage = rep.failure or "restored"
        verdict = ('<div class="error" role="alert">Bede could not prove this backup can be recovered, so '
                   "it is not counted. Its files were set aside (their names now end in .check-failed).</div>"
                   f"<p>{html.escape(_FAIL_NEXT[stage])}</p>")
        if _is_serious(stage):
            serious = _contact_box()
        actions = ('<a class="button" href="/create">Try again</a>'
                   '<a class="button secondary" href="/destination">Choose another place</a>'
                   + form("/close", "Finish", cls="secondary"))
    not_checked = [
        "Restoring onto a different computer.",
        "That your saved key is complete beyond the two parts you typed.",
    ]
    if d.kind == "cloud_folder":
        not_checked.append("Whether your cloud app has finished uploading the files.")
    body = (
        f"{verdict}{serious}<h2>What Bede checked</h2><ul class=\"checks\">{''.join(lines)}</ul>"
        f"<h2>Not checked</h2><ul>{''.join(f'<li>{html.escape(t)}</li>' for t in not_checked)}</ul>"
        + _status_note()
        + f'<div class="actions">{actions}</div>'
    )
    return page(headline, body, step=4, help=None if rep.readable else "backup-problems")


_FAIL_WORDS = {
    "written": "The files could not be read back from the destination.",
    "decrypted": "The files did not open with the recovery key.",
    "restored": "The backup did not restore completely into the temporary database.",
    "readable": "The saved settings did not unlock the restored records.",
}

# What to do next, by the check that failed. Every one has something the
# adult can do first; only a check that keeps failing points to Bede.
_FAIL_NEXT = {
    "written": ("The drive did not give back what Bede saved: it may have been unplugged, or it may be "
                "failing. Try again, or choose another place."),
    "decrypted": ("The saved files came back changed, which usually means the drive is damaging files. "
                  "Choose another place, ideally another drive."),
    "restored": "This sometimes passes on a second try. Choose Try again.",
    "readable": ("Bede's settings may have changed since it last started. Restart Bede (or run make "
                 "restart), then choose Try again."),
}

# Fixable by the adult, with an alternative each time.
_BACKUP_ERRORS = {
    "missing": "That drive or folder is no longer connected. Reconnect it and choose Create again, or go Back to pick another place.",
    "read_only": "Bede cannot save there. Go Back to pick another place.",
    "full": "There is not enough space there. Free some space and choose Create again, or go Back to pick another place.",
    "database_unreachable": ("Bede's database did not answer. Check that Bede is running (open it in your "
                             "browser; if it does not open, start it again), then choose Create again."),
    "no_backup_role": ("Bede needs to finish an update before it can make backups. Start Bede again "
                       "(or run make start), then choose Create again."),
    "dump_failed": "Bede could not copy its database this time. Choose Create again.",
    "restore_unavailable": ("The backup was saved, but Bede could not start the temporary database that "
                            "checks it. Choose Create again."),
    "restore_failed": "The check did not finish. Choose Create again.",
    "exists": "A backup with the same name already exists. Wait a moment and choose Create again.",
    "not_set_up": "Bede needs to finish setup before you can make a backup. Open Bede once, then choose Create again.",
    "error": "Bede could not save the backup. Choose Create again, or go Back to pick another place.",
}

# Problems the adult cannot fix: missing settings, or one that has already
# failed once and come back. Only these show the contact address.
_SERIOUS_AT_ONCE = {"no_settings"}
_SERIOUS_ON_REPEAT = {"dump_failed", "restore_unavailable", "restore_failed", "restored", "readable"}
_SERIOUS_TEXT = {
    "no_settings": "This Bede install is missing part of its settings, so a backup could not be restored.",
    "dump_failed": "Bede still cannot copy its database, after trying twice.",
    "restore_unavailable": "Bede still cannot start the temporary database that checks a backup, after trying twice.",
    "restore_failed": "The check still does not finish, after trying twice.",
}


def _is_serious(code: str) -> bool:
    return code in _SERIOUS_AT_ONCE or (code in _SERIOUS_ON_REPEAT and S.get("fails", {}).get(code, 0) >= 2)


def _contact_box() -> str:
    return (
        '<div class="warn"><strong>This needs help from Bede.</strong> Email '
        f'<a href="mailto:{CONTACT}">{CONTACT}</a> and paste the line below. It holds no passwords, '
        "keys or learner information.</div>"
        f"<pre>{html.escape(_engineer_line())}</pre>")


def _error_page(code: str) -> str:
    S.setdefault("fails", {})[code] = S.get("fails", {}).get(code, 0) + 1
    S["last_error"] = code
    if _is_serious(code):
        text = _SERIOUS_TEXT.get(code, "This problem has happened twice.")
        return render_create(html.escape(text), extra=_contact_box())
    return render_create(_BACKUP_ERRORS.get(code, _BACKUP_ERRORS["error"]))


# ── Helpers ──────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _day(stamp: str) -> str:
    try:
        return datetime.fromisoformat(stamp).strftime("%-d %B %Y")
    except ValueError:
        return stamp


def _need() -> int:
    if "need" not in S:
        try:
            S["db_bytes"] = core.database_size(core.live_connection(S["env"]))
            S["need"] = core.need_bytes(S["db_bytes"])
        except core.BackupError:
            S["need"] = core.need_bytes(0)
    return S["need"]


def _chosen():
    for d in dests():
        if d.id == S.get("destination_id"):
            return d
    # A drive chosen and then unplugged is no longer in the live list; keep
    # it, so the next step can say it is not connected rather than vanish.
    kept = S.get("chosen_dest")
    return kept if kept is not None and kept.id == S.get("destination_id") else None


def _status_note() -> str:
    if S.get("status_written") is False:
        return (f'<p class="warn">Bede could not update the Backups card on the {role()} page. It will '
                "show the right status after the next successful run.</p>")
    return ""


def _engineer_line() -> str:
    rep, r, d = S.get("report"), S.get("result"), _chosen()
    parts = [
        f"error={S.get('last_error') or 'none'}",
        f"level={rep.level if rep else 'none'}",
        f"failure={rep.failure or 'none' if rep else 'n/a'}",
        f"destination={d.kind if d else 'none'}",
        f"separate={'yes' if d and d.separate else 'no'}",
        f"tables={rep.tables if rep else 0}",
        f"rows={rep.rows if rep else 0}",
        f"mismatched={len(rep.mismatched) if rep else 0}",
        f"files={len(r.parts) + 1 if r else 0}",
        f"bytes={r.size_bytes if r else 0}",
        f"sha256={r.sha256[:16] if r else '-'}",
        f"when={_now()}",
    ]
    return "BEDE-B200 | " + " | ".join(parts)


def _record(state: str, **kw) -> None:
    S["status_written"] = core.record_status(S["env"], state=state, **kw)


def _finish_create(key: str) -> None:
    d = _chosen()
    result = core.take_backup(S["env"], d, key)
    S["result"] = result
    report = core.check_backup(core.folder_for(d), result, key,
                               workdir=Path(os.environ["BEDE_CHECK_TMP"]) if os.environ.get("BEDE_CHECK_TMP") else None)
    S["report"] = report
    if not report.readable:
        stage = report.failure or "restored"
        S.setdefault("fails", {})[stage] = S.get("fails", {}).get(stage, 0) + 1
        for name in [n for n, _, _ in result.parts] + [result.settings_name]:
            src = core.folder_for(d) / name
            try:
                os.rename(src, src.with_name(src.name + ".check-failed"))
            except OSError:
                pass
        # Only the failed attempt: the card keeps the last checked backup (D2).
        _record("incomplete", kind=d.kind, attempt="failed")
        return
    S["last_backup_at"] = result.created_at
    S["last_check"] = report.level
    S["destination"] = {"kind": d.kind, "label": d.label}
    save_state()
    _record("configured" if d.separate else "this_computer_only", kind=d.kind,
            last_backup_at=result.created_at, last_check=report.level, attempt="passed")


# ── HTTP ─────────────────────────────────────────────────────────────────────


# ── Getting records back (a separate task, not a step of setup) ─────────────
#
# Reached from "Get my records back" on the first page, or directly when
# launch.sh starts this tool in recovery mode because Bede's app or database
# cannot start (BEDE_MODE=recover). recovery_core.py does the work; these
# pages say what it found and ask before anything is replaced.

RECOVERY_MODE = os.environ.get("BEDE_MODE", "") == "recover"

_RECOVER_WHY = {
    "no_database": "Bede's database is not running on this computer, so backups cannot be made right now.",
    "no_app": "Bede could not prepare this computer for backups, so backups cannot be made right now.",
}

_RECOVER_ERRORS = {
    "wrong_key": ("That key does not open this backup. Check each group of the key against your "
                  "copy, or choose a different backup. Nothing on this computer has changed."),
    "no_settings": "This backup is missing its settings file, so its records could not be unlocked.",
    "part_missing": "One of this backup's files is missing. Choose another backup, or find the missing file.",
    "not_bede": "These files are not a Bede backup.",
    "disconnected": ("The drive with the backup is no longer connected. Plug it in again and wait "
                     "for it to appear, then choose the backup again. Nothing on this computer has changed."),
    "damaged": ("This backup is damaged: a file was changed or cut short since it was made. "
                "Choose an older backup. Nothing on this computer has changed."),
    "unreadable": ("This backup's settings do not unlock its records. Choose another backup. "
                   "Nothing on this computer has changed."),
    "incompatible": ("This backup was made by a different version of Bede, and Bede does not "
                     "convert backups between versions. Nothing on this computer has changed."),
    "no_room_here": ("There is not enough free space on this computer to check the backup. "
                     "Free some space, then try again. Nothing on this computer has changed."),
    "no_room_server": ("There is not enough free space on this computer to bring the records back "
                       "safely (Bede keeps the current records as well). Free some space, then try "
                       "again. Nothing on this computer has changed."),
    "database_unreachable": ("Bede's database on this computer is not running, so the records "
                             "cannot be put back yet. The backup itself checked out."),
    "space_unknown": ("Bede couldn't tell how much free space this computer has, so it stopped "
                      "before changing anything. Close this page and double-click backup-setup "
                      "to try again."),
    "check_unavailable": "Bede could not start its temporary checking database.",
    "stage_failed": "Bede could not make the copy of the backup on this computer. Nothing has changed.",
    "still_running": ("Bede's app is still running, so the records cannot be replaced safely. "
                      "Close Bede on every tablet, then try again. Nothing has changed."),
    "no_owner": "This computer's Bede settings are incomplete, so the records cannot be put back.",
    "not_ready": "This step is out of date. Start again from the first page.",
}
# Problems no page can fix by itself: the contact box is shown at once.
_RECOVER_SERIOUS = {"database_unreachable", "check_unavailable", "no_owner", "stage_failed"}

_PROBLEM_WORDS = {
    "part_missing": "A file of this backup is missing",
    "no_settings": "Its settings file is missing",
    "not_bede": "Not a Bede backup",
    "unreadable": "Cannot be read",
}


def _when(c) -> str:
    return c.when.strftime("%-d %B %Y at %H:%M UTC")


def _recover_contact_box(code: str) -> str:
    j = recovery_core.load_journal(BEDE_DIR)
    line = "BEDE-B300 | " + " | ".join([
        f"error={code}", f"state={j.get('state', 'none')}", f"outcome={j.get('outcome', 'none')}",
        f"attempt={j.get('id', 'none')}", f"mode={'recover' if RECOVERY_MODE else 'normal'}",
        f"when={_now()}"])
    return ('<div class="warn"><strong>This needs help from Bede.</strong> Email '
            f'<a href="mailto:{CONTACT}">{CONTACT}</a> and paste the line below. It holds no '
            "passwords, keys or learner information. Never send your recovery key.</div>"
            f"<pre>{html.escape(line)}</pre>")


def _recover_error(code: str) -> str:
    text = html.escape(_RECOVER_ERRORS.get(code, _RECOVER_ERRORS["stage_failed"]))
    return error_box(text) + (_recover_contact_box(code) if code in _RECOVER_SERIOUS else "")


def _places() -> list:
    return [(d.label, d.path) for d in dests()]


def render_recover_intro() -> str:
    why = ""
    if RECOVERY_MODE:
        why = (f'<div class="warn">{html.escape(_RECOVER_WHY.get(os.environ.get("BEDE_RECOVER_REASON", ""), _RECOVER_WHY["no_app"]))} '
               "You can still get your records back.</div>")
    note = ""
    if S.get("recover_note"):
        note = f'<div class="ok">{html.escape(S["recover_note"])}</div>'
    body = (
        f"{why}{note}"
        f"<p>This brings back your learners' records from a backup onto this computer. You need "
        "the drive or folder with the backup, and your recovery key.</p>"
        '<div class="ok">Nothing on this computer changes until Bede has checked the backup and you '
        "have confirmed.</div>"
        '<div class="actions"><a class="button" href="/recover/choose">Choose the backup</a>'
        + ("" if RECOVERY_MODE else back("/")) + "</div>")
    return page("Get your records back", body, help="help")


def render_recover_choose(error: str = "") -> str:
    cands = recovery_core.find_backups(_places())
    S["candidates"] = {c.id: c for c in cands}
    usable = [c for c in cands if not c.problem]
    rows = []
    for c in cands:
        size = core.size_words(c.size)
        if c.problem:
            rows.append(f'<div class="choice unavailable"><strong>{html.escape(_when(c))}</strong>'
                        f"<small>On {html.escape(c.place)}. {html.escape(_PROBLEM_WORDS.get(c.problem, 'Cannot be used'))}.</small></div>")
            continue
        checked = " checked" if len(usable) == 1 else ""
        rows.append(f'<label class="choice"><input type="radio" name="backup" value="{c.id}"{checked}>'
                    f"<strong>{html.escape(_when(c))}</strong>"
                    f"<small>On {html.escape(c.place)}. {c.files} files, {html.escape(size)}. "
                    "A Bede backup (format 1); the rest of its details are locked until you unlock it.</small></label>")
    if not cands:
        listing = ('<div class="warn">No backups found. Plug in the drive with your backups, wait a few '
                   "seconds, then choose Look again.</div>")
    else:
        listing = "".join(rows)
    pick = ("<p>Choose one. The newest is first.</p>" if len(usable) > 1 else "")
    body = (
        (error_box(error) if error else "")
        + pick
        + f'<form method="post" action="/recover/choose"><input type="hidden" name="t" value="{_TOKEN}">'
        + listing
        + '<div class="actions">'
        + (f'<button type="submit">Use this backup</button>' if usable else "")
        + '<a class="button secondary" href="/recover/choose">Look again</a>'
        + back("/recover") + "</div></form>")
    return page("Choose the backup", body, help="help")


def render_recover_unlock(error: str = "") -> str:
    c = S.get("chosen_backup")
    body = (
        (error_box(error) if error else "")
        + f"<p>Backup from <strong>{html.escape(_when(c))}</strong>, on {html.escape(c.place)}.</p>"
        + "<p>Type the recovery key from your printed or saved copy. Spaces and capital letters do not "
        "matter. The key stays on this computer and is not saved.</p>"
        + f'<form method="post" action="/recover/unlock"><input type="hidden" name="t" value="{_TOKEN}">'
        '<label for="rkey">Recovery key</label>'
        '<input type="text" class="wide" id="rkey" name="key" autocomplete="off" autocapitalize="off" '
        'spellcheck="false" data-focus>'
        '<div class="actions"><button type="submit" data-busy="Unlocking…">Unlock</button>'
        + back("/recover/choose") + "</div></form>")
    return page("Unlock the backup", body, help="help")


def render_recover_check(error: str = "") -> str:
    c = S.get("chosen_backup")
    body = (
        (error if error else "")
        + f"<p>Backup from <strong>{html.escape(_when(c))}</strong> is unlocked.</p>"
        "<p>Bede now opens the whole backup in a separate, temporary place and checks it, then makes "
        "a copy beside the records on this computer. Your current records are not changed. This can "
        "take a few minutes; keep this page open.</p>"
        + '<div class="actions">'
        + form("/recover/check", "Check the backup", busy="Checking… this can take a few minutes")
        + back("/recover/choose") + "</div>")
    return page("Check the backup", body, help="help")


_CHECK_WORDS = {
    "digests": "Every file matches the fingerprint the backup recorded when it was made.",
    "digests_none": "This backup recorded no fingerprints, so each file was checked by opening it instead.",
    "opened": "Every file opened with your recovery key, and none was cut short.",
    "loaded": "The whole backup loaded into a separate temporary database ({detail}). That copy was then deleted.",
    "readable": "The settings saved with the backup unlock its records.",
    "compatible": "Its records match this version of Bede.",
    "staged": "A copy was made on this computer, beside your current records, with the same number of entries of every kind.",
}


def render_recover_review() -> str:
    j = recovery_core.load_journal(BEDE_DIR)
    c = S.get("chosen_backup")
    r = S.get("recover_check")
    if j.get("state") != "staged" or c is None or r is None:
        return page("Start again", '<p>This step is out of date.</p><div class="actions">'
                    '<a class="button" href="/recover">Start again</a></div>', help="help")
    items = []
    for s in r.steps:
        key = "digests_none" if s.code == "digests" and s.detail == "not recorded" else s.code
        items.append(f'<li class="pass">{html.escape(_CHECK_WORDS[key].format(detail=s.detail))}</li>')
    items.append(f'<li class="pass">{html.escape(_CHECK_WORDS["staged"])}</li>')
    older = ""
    if r.missing_tables:
        older = (f'<p>This backup is older than this copy of Bede: {len(r.missing_tables)} kinds of record '
                 "it predates will start empty.</p>")
    date = html.escape(_when(c))
    empty = ""
    if not r.counts.get("student_configs"):
        empty = ('<div class="warn" role="alert"><strong>This backup has no learners in it.</strong> '
                 "If you use it, Bede will have no learners. Choose a different backup unless that's "
                 "what you want.</div>")
    body = (
        empty + f'<h2>What Bede checked</h2><ul class="checks">{"".join(items)}</ul>{older}'
        "<h2>Not checked</h2><ul>"
        "<li>That every entry's contents are exactly as they were. Bede compares the number of entries "
        "of every kind, and that the records unlock.</li>"
        f"<li>Anything recorded on this computer after {date}: it is not in this backup.</li></ul>"
        f'<div class="warn"><strong>This replaces the learning records currently on this computer with '
        f"the records from {date}.</strong> It does not merge them: anything recorded here after that "
        "will not be in Bede afterwards. The records on this computer now are kept as a separate copy, "
        "not deleted.</div>"
        "<p>Bede stops for a few minutes while this happens. Children using Bede should stop first.</p>"
        '<div class="actions">'
        + form("/recover/confirm", "Replace the records", busy="Replacing…")
        + form("/recover/cancel", "Cancel, change nothing", cls="secondary")
        + "</div>")
    return page("Check and confirm", body, help="help")


def render_recover_progress() -> str:
    body = ('<p data-poll="/recover/status" role="status">Bede is bringing your records back. Keep this page '
            "open: it updates by itself when Bede has finished. This can take a few minutes.</p>"
            '<noscript><p><a href="/recover/result">Show the result</a></p></noscript>')
    return page("Bringing your records back", body, help="help")


def render_recover_result() -> str:
    j = recovery_core.load_journal(BEDE_DIR)
    state, outcome = j.get("state"), j.get("outcome")
    backup = j.get("backup") or {}
    try:
        date = datetime.strptime(backup.get("stamp", ""), "%Y%m%d-%H%M%S").strftime("%-d %B %Y at %H:%M UTC")
    except ValueError:
        date = "the backup"
    finish = form("/close", "Finish")
    if state == "done":
        steps = j.get("verification", [])
        empty = any(s["code"] == "records" and s.get("detail") == "none in this backup" for s in steps)
        checks = {"counts": "Every record from the backup is here.",
                  "readable": "This computer can unlock them.",
                  "app": "Bede starts and runs with them.",
                  "records": "Bede opened every learner's plan."}
        if empty:
            checks["records"] = "There were no learners in this backup to open."
        items = "".join(f'<li class="pass">{html.escape(checks[s["code"]])}'
                        f'{" (not checked)" if s.get("detail") == "not checked" else ""}</li>'
                        for s in steps)
        head = ("Your backup has been restored. It contains no learner records."
                if empty else f"Your records are back, from the backup made {html.escape(date)}.")
        body = (f'<div class="ok" role="status">{head}</div><ul class="checks">{items}</ul>'
                "<p>Your old records are saved as a separate copy. Nothing was deleted.</p>"
                "<p>Next, open Bede and check your learners are there. Then make a new backup.</p>"
                f'<div class="actions">{finish}</div>')
        return page("Your records are back" if not empty else "Backup restored", body, help="help")
    if state == "rolled_back":
        why = {"verify_failed": "the restored records did not pass Bede's final check",
               "interrupted": "the work was interrupted"}.get(outcome, "it could not finish")
        body = (f'<div class="error" role="alert">Bede did not bring the records back, because {why}. '
                "It put the records that were on this computer back as they were.</div>"
                "<p>You can try again, or choose another backup.</p>"
                + (_recover_contact_box(outcome or "rolled_back") if outcome == "verify_failed" else "")
                + '<div class="actions"><a class="button" href="/recover">Try again</a>' + finish + "</div>")
        return page("Records not changed", body, help="help")
    if outcome == "still_running":
        body = (_recover_error("still_running")
                + f'<div class="actions"><a class="button" href="/recover">Start again</a>{finish}</div>')
        return page("Records not changed", body, help="help")
    return render_recover_progress()


class Handler(BaseHTTPRequestHandler):
    server_version = "BedeBackups"
    sys_version = ""

    def log_message(self, fmt, *args):
        # Method and path only: never a query string or a form body.
        sys.stderr.write(f"backup-setup: {self.command} {urlsplit(self.path).path}\n")

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("localhost", "127.0.0.1", "[::1]", "::1")

    def _send(self, body: str | bytes, status: int = 200, ctype: str = "text/html; charset=utf-8",
              extra: dict | None = None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        extra = dict(extra or {})
        self.send_header("Content-Security-Policy", extra.pop(
            "Content-Security-Policy",
            "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; "
            "script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"))
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, where: str):
        self.send_response(303)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self._host_ok():
            return self._send("Forbidden", 403, "text/plain")
        url = urlsplit(self.path)
        path = url.path
        with _lock:
            if path == "/app.js":
                return self._send(JS, ctype="application/javascript")
            guide = guide_help.response_for(path, guide_help.guide_dirs(HERE, BEDE_DIR))
            if guide:
                body, ctype, status = guide
                return self._send(body, status, ctype=ctype, extra={"Content-Security-Policy": guide_help.GUIDE_CSP})
            if path == "/bede-icon.png":
                for p in (Path("/app/BedeIcon.png"), HERE.parents[1] / "site" / "assets" / "bede-portrait.png",
                          BEDE_DIR / "site" / "assets" / "bede-portrait.png"):
                    if p.is_file():
                        return self._send(p.read_bytes(), ctype="image/png")
                return self._send(b"", 404, "image/png")
            if path == "/key.txt":
                if parse_qs(url.query).get("t", [""])[0] != _TOKEN or not S.get("key"):
                    return self._send("Not available", 404, "text/plain")
                text = (f"Bede backup recovery key\n\n{S['key'].lower()}\n\n"
                        "This key unlocks your Bede backups. Bede does not keep a copy.\n"
                        "Keep it apart from the computer running Bede and from the backups.\n")
                return self._send(text, ctype="text/plain; charset=utf-8",
                                  extra={"Content-Disposition": 'attachment; filename="bede-recovery-key.txt"'})
            if path == "/":
                if RECOVERY_MODE:
                    return self._redirect("/recover")
                return self._send(render_intro())
            if path.startswith("/recover"):
                return self._recover_get(path)
            if path == "/key":
                if not S.get("key") and not S.get("key_confirmed_at"):
                    return self._redirect("/")
                return self._send(render_key())
            if path == "/key/check":
                if S.get("key_confirmed_at"):
                    return self._redirect("/destination")
                if not S.get("key"):
                    return self._redirect("/")
                return self._send(render_key_check())
            if path == "/destination":
                if not S.get("key_confirmed_at"):
                    return self._redirect("/")
                return self._send(render_destination())
            if path == "/create":
                if not S.get("key_confirmed_at") or not _chosen():
                    return self._redirect("/destination")
                return self._send(render_create())
            if path == "/result":
                if not S.get("report"):
                    return self._redirect("/")
                return self._send(render_result())
            if path == "/later":
                return self._send(render_later())
            if path == "/destination/live":
                if parse_qs(url.query).get("t", [""])[0] != _TOKEN or not S.get("key_confirmed_at"):
                    return self._send("{}", 404, "application/json")
                # Names only, unless asked: the full check writes a test file
                # on each drive, so it runs only when the list has changed.
                if parse_qs(url.query).get("full", [""])[0] == "1":
                    choices, names = destination_choices()
                    return self._send(json.dumps({"html": choices, "names": names}), ctype="application/json")
                names = [d.label for d in dests() if d.kind == "removable"]
                return self._send(json.dumps({"names": names}), ctype="application/json")
        return self._send("Not found", 404, "text/plain")

    def do_POST(self):
        if not self._host_ok():
            return self._send("Forbidden", 403, "text/plain")
        length = min(int(self.headers.get("Content-Length") or 0), 64 * 1024)
        fields = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8", "replace")).items()}
        if fields.get("t") != _TOKEN:
            return self._send("This page is out of date. Go back to the start and try again.", 403, "text/plain")
        path = urlsplit(self.path).path
        with _lock:
            if path == "/start":
                if not S.get("key") and not S.get("key_confirmed_at"):
                    S["key"] = recovery_key.generate()
                    S["positions"] = recovery_key.pick_check_positions()
                    S["key_shown_unconfirmed"] = True
                    save_state()
                return self._redirect("/key")
            if path == "/later":
                S["deferred_at"] = _now()
                save_state()
                if not S.get("last_backup_at"):
                    _record("incomplete", key_confirmed_at=S.get("key_confirmed_at") or "", keep_state=True)
                _exit["code"] = EXIT_LATER
                return self._redirect("/later")
            if path == "/key/next":
                return self._redirect("/destination" if S.get("key_confirmed_at") else "/key/check")
            if path == "/key/check":
                return self._key_check(fields)
            if path == "/destination/recheck":
                return self._redirect("/destination")
            if path == "/destination":
                return self._destination(fields)
            if path == "/create":
                return self._create(fields)
            if path.startswith("/recover/"):
                return self._recover_post(path, fields)
            if path == "/close":
                self._send(page("You can close this tab", "<p>Backup setup has finished.</p>"))
                threading.Timer(0.3, _shutdown.set).start()
                return
        return self._send("Not found", 404, "text/plain")

    # ── Getting records back ──
    def _recover_get(self, path: str):
        if path == "/recover":
            return self._send(render_recover_intro())
        if path == "/recover/choose":
            return self._send(render_recover_choose())
        if path == "/recover/unlock":
            if not S.get("chosen_backup"):
                return self._redirect("/recover/choose")
            return self._send(render_recover_unlock())
        if path == "/recover/check":
            if not S.get("unlocked"):
                return self._redirect("/recover/choose")
            return self._send(render_recover_check())
        if path == "/recover/review":
            return self._send(render_recover_review())
        if path == "/recover/progress":
            return self._send(render_recover_progress())
        if path == "/recover/result":
            return self._send(render_recover_result())
        if path == "/recover/status":
            j = recovery_core.load_journal(BEDE_DIR)
            settled = (j.get("state") in recovery_core.TERMINAL and not
                       (j.get("needs_start") and not j.get("start_requested"))) or j.get("outcome") == "still_running"
            return self._send(json.dumps({"state": j.get("state", ""), "settled": bool(settled)}),
                              ctype="application/json")
        return self._send("Not found", 404, "text/plain")

    def _recover_post(self, path: str, fields: dict):
        if path == "/recover/choose":
            c = (S.get("candidates") or {}).get(fields.get("backup", ""))
            if c is None or c.problem:
                return self._send(render_recover_choose("Choose a backup from the list."), 422)
            S["chosen_backup"], S["unlocked"], S["recover_check"] = c, None, None
            return self._redirect("/recover/unlock")
        if path == "/recover/unlock":
            c = S.get("chosen_backup")
            if c is None:
                return self._redirect("/recover/choose")
            try:
                S["unlocked"] = recovery_core.unlock(c, fields.get("key", ""))
            except recovery_core.RecoveryError as exc:
                return self._send(render_recover_unlock(
                    html.escape(_RECOVER_ERRORS.get(exc.code, _RECOVER_ERRORS["damaged"]))), 422)
            return self._redirect("/recover/check")
        if path == "/recover/check":
            return self._recover_check()
        if path == "/recover/confirm":
            try:
                recovery_core.confirm(BEDE_DIR)
            except recovery_core.RecoveryError:
                return self._redirect("/recover")
            _exit["code"] = recovery_core.EXIT_STOP_APP
            self._send(render_recover_progress())
            HAND_TO_HOST(recovery_core.EXIT_STOP_APP)
            return
        if path == "/recover/cancel":
            try:
                recovery_core.cancel(BEDE_DIR, recovery_core.LiveServer(S["env"]))
            except recovery_core.RecoveryError:
                pass
            S["recover_note"] = "Cancelled. Nothing on this computer was changed."
            return self._redirect("/recover")
        return self._send("Not found", 404, "text/plain")

    def _recover_check(self):
        c, u = S.get("chosen_backup"), S.get("unlocked")
        if c is None or u is None:
            return self._redirect("/recover/choose")
        live_schema, server = None, None
        try:
            server = recovery_core.LiveServer(S["env"])
            if server.reachable():
                live_schema = server.schema(server.live)
        except recovery_core.RecoveryError:
            server = None
        work = Path(os.environ.get("BEDE_CHECK_TMP", "")) if os.environ.get("BEDE_CHECK_TMP") else None
        if live_schema is not None:
            # The live database is running: its disk must have known, enough
            # room before the check copies anything (G5).
            try:
                recovery_core.ensure_room(recovery_core.room_for_check(c.size))
            except recovery_core.RecoveryError as exc:
                S["unlocked"] = None
                return self._send(render_recover_check(_recover_error(exc.code)), 422)
        r = recovery_core.check(c, u, live_schema=live_schema, workdir=work)
        if r.failure:
            S["unlocked"] = None
            return self._send(render_recover_check(_recover_error(r.failure)), 422)
        try:
            recovery_core.stage(BEDE_DIR, server, c, u, r)
        except recovery_core.RecoveryError as exc:
            S["unlocked"] = None
            return self._send(render_recover_check(_recover_error(exc.code)), 422)
        S["unlocked"] = None          # the key is not needed again
        S["recover_check"] = r
        return self._redirect("/recover/review")

    def _key_check(self, fields: dict):
        if not S.get("key") or S.get("key_confirmed_at"):
            return self._redirect("/")
        parts = recovery_key.groups(S["key"])
        wrong = [n for n in S["positions"]
                 if recovery_key.normalize_group(fields.get(f"g{n}", "")) != parts[n - 1]]
        if wrong:
            which = " and ".join(f"part {n}" for n in wrong)
            msg = (f"{which.capitalize()} {'does' if len(wrong) == 1 else 'do'} not match. Check your "
                   "saved copy, or choose Show the key again and fix your copy.")
            return self._send(render_key_check(msg, fields), 422)
        S["key_confirmed_at"] = _now()
        S["verifier"] = recovery_key.verifier(S["key"])
        S["key_shown_unconfirmed"] = None
        S["replaced_unconfirmed"] = False
        save_state()
        _record("incomplete", key_confirmed_at=S["key_confirmed_at"], keep_state=True)
        return self._redirect("/destination")

    def _destination(self, fields: dict):
        if not S.get("key_confirmed_at"):
            return self._redirect("/")
        chosen = next((d for d in dests() if d.id == fields.get("dest")), None)
        if chosen is None:
            return self._send(render_destination("Choose where to keep the backup."), 422)
        check = core.check_destination(chosen, _need(), BEDE_DIR)
        if not check.ok:
            return self._send(render_destination(
                f"{html.escape(chosen.label)}: {html.escape(_problem_text(check, _need()))}"), 422)
        if chosen.kind == "cloud_folder" and fields.get("cloud_ok") != "1":
            return self._send(render_destination(
                "To use a cloud drive folder, tick the box that says your own cloud app will upload it."), 422)
        S["destination_id"] = chosen.id
        S["chosen_dest"] = chosen
        return self._redirect("/create")

    def _create(self, fields: dict):
        d = _chosen()
        if not S.get("key_confirmed_at") or d is None:
            return self._redirect("/destination")
        key = S.get("key")
        typed = fields.get("key", "")
        if not key:
            key = recovery_key.normalize(typed)
            if not key or not recovery_key.matches(key, S.get("verifier") or {}):
                return self._send(render_create(
                    "That is not the recovery key you confirmed. Check your saved copy.", typed), 422)
        check = core.check_destination(d, _need(), BEDE_DIR)
        if not check.ok:
            return self._send(render_create(_BACKUP_ERRORS.get(check.problem, _BACKUP_ERRORS["error"])), 422)
        try:
            _finish_create(key)
        except core.BackupError as exc:
            return self._send(_error_page(exc.code), 422)
        _exit["code"] = EXIT_DONE if S["report"].readable else EXIT_LATER
        return self._redirect("/result")


def _hand_to_host(code: int) -> None:
    """Stops serving so launch.sh can stop or start Bede's app; it then
    starts this tool again, which carries on from the journal."""
    _exit["code"] = code
    threading.Timer(0.5, _shutdown.set).start()


HAND_TO_HOST = _hand_to_host   # the tests replace it


def main() -> int:
    reset()
    try:
        code = recovery_core.on_start(BEDE_DIR, S["env"], resumed=os.environ.get("BEDE_RECOVERY_RESUME") == "1")
    except recovery_core.RecoveryError as exc:
        # The database cannot be reached to finish or undo an earlier attempt;
        # the journal is left as it is, and the pages say so.
        code = None
        S["recover_note"] = ("Bede was partway through putting your records back when its database "
                             f"stopped ({exc.code}). Bede won't start until this is finished. Make sure "
                             "Docker Desktop is running, close this page, and double-click backup-setup "
                             "again. It will finish the job.")
    if code is not None:
        return code
    j = recovery_core.load_journal(BEDE_DIR)
    if j.get("outcome") == "stopped_before_change":
        S["recover_note"] = "An earlier attempt stopped before anything changed. Nothing on this computer was changed."
        recovery_core.archive_journal(BEDE_DIR)
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Bede backups: open http://localhost:{PORT}", flush=True)
    try:
        _shutdown.wait()
    except KeyboardInterrupt:
        return EXIT_LATER
    finally:
        server.shutdown()
        server.server_close()
    return _exit["code"]


if __name__ == "__main__":
    sys.exit(main())
