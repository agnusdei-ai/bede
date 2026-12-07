# Backup and recovery: owner acceptance on the Mac mini

**Status: NOT RUN.** Approved in principle by the owner on 2026-12-07; the
real Bede is stopped only at a time agreed with the owner in advance. One session, about an hour, on the 48 GB Mac mini, with
a disposable sample copy of Bede and sample records only. It uses the real
launchers (`setup-gui`, `backup-setup`), real Docker Desktop and the real
local AI. Nothing here touches the owner's real learner records.

**Unsigned development build.** The candidate comes from a branch, not a
signed release. Evidence from this session is labelled "unsigned
development"; signed distribution stays on HOLD. Do not bypass macOS
protections: if macOS refuses to open a file, stop and mark the session
BLOCKED (no right-click Open, no change to security settings).

For the adult, every step is a double-click, a click or typing into a page.
There are no terminal commands.

## Before the session (the person running it)

1. **The candidate is on the Mac.** In GitHub Desktop, clone the branch
   `claude/simple-setup-wizard` into a NEW folder named `bede-acceptance`
   (for example in Documents). This needs the branch pushed first, which is
   awaiting approval. A GitHub Desktop clone is not marked as downloaded, so
   its launchers open without a security bypass; if they do not, BLOCKED.
2. **Stop the real Bede only at the agreed time.** Both copies use the same
   web ports (80 and 443), so they cannot run at once. The session is
   approved in principle (2026-12-07); the stop itself happens only at a time
   the owner has agreed for it: `__________` (date and time). Then: Docker
   Desktop, Containers, the real Bede group, **Stop**. Never Delete. Record:
   - real group name: `__________`
   - how it is started again afterwards: Docker Desktop, Containers, that
     group, **Start** (or the owner's usual way of starting Bede: `________`).
   Without that approval the session is BLOCKED.
3. **A spare USB stick** with nothing needed on it, labelled "SAMPLE ONLY".
   Unplug every other drive that holds Bede backups.
4. **The local AI is ready.** Setup refuses to continue without a qualified
   private AI rather than use an online service. If setup pauses, write down
   its code and the words on the page; the session is BLOCKED at that point.
   Do not change the qualification rules to get past it.
5. **Sample names only:** Sample Learner One, Two and Three. A made-up parent
   password used for nothing else.

## The isolation check (PASS or BLOCKED)

In the `bede-acceptance` folder, open `scripts`, `backup_wizard`,
`acceptance` and double-click **check-sample-copy**. It prints PASS or
BLOCKED and saves the result as `acceptance-preflight.txt`. It changes
nothing (it never stops, removes or edits anything). It checks, from
Docker's own resolved settings for this copy:

- this copy has its own name in Docker, used by no other folder;
- its database and certificate storage are its own (`bede-acceptance_…`),
  not shared or outside;
- it opens no file outside its own folder and has no fixed container names;
- its settings were made for it, not copied from another Bede (compared by
  digest; no secret is read out);
- no other Bede is running;
- no plugged-in drive holds Bede backups older than this copy.

Run it **after step 1 and before step 2**, and **again before step 6**. Any
BLOCKED ends the session at that point.

## The session

| # | Do | Expect | Pass? |
|---|----|--------|-------|
| 1 | In `bede-acceptance`, double-click **setup-gui**; finish with the made-up password. Open Bede, add Sample Learner One and Two, save. Run the isolation check. | Bede shows the two sample learners. Check: PASS. | |
| 2 | Double-click **backup-setup**. **Set up backups**. Save the key as a file on the Mac (sample only); type the two parts it asks for. Plug in the SAMPLE ONLY stick. | The stick appears in the list by itself within a few seconds. | |
| 3 | Choose the stick, **Create and check the backup**. | "Backup made and checked", with the list of checks. | |
| 4 | Close the page. In Bede add Sample Learner Three, save. Double-click **backup-setup** again and make a second backup on the stick (it asks for the key). | A second "Backup made and checked". | |
| 5 | Close the page. Run the isolation check again. | PASS. | |
| 6 | Double-click **backup-setup**, **Get my records back**, **Choose the backup**. | Two backups listed by date, neither already chosen. | |
| 7 | Choose the **older** one. Type a wrong key on purpose, then the right one. **Check the backup**. | The wrong key: "That key does not open this backup… Nothing on this computer has changed." Then the review page: what was checked, what was not, "replaces… not merge", current records kept. | |
| 8 | **Replace the records**; keep the page open. | The page updates itself to the result: "Your records are back… and Bede's app has opened every learner's saved plan", with four checks listed. | |
| 9 | Open Bede. | Sample Learner One and Two only (Three gone: replaced, not merged). | |
| 10 | **Get my records back** again; choose the **newer** backup; replace. | Bede shows One, Two and Three again: the records from before step 8 were recoverable. | |
| 11 | Close the tool. Double-click **backup-setup** again. Then open Bede as usual. | The tool opens on its normal first page (not in the middle of a recovery). Bede opens with One, Two and Three. | |
| 12 | In Docker Desktop, in the `bede-acceptance` group only, stop the container named **api**. Bede no longer opens. Double-click **backup-setup**. | The tool opens and **Get my records back** works up to the review page. Choose **Cancel, change nothing**. Start the api container again in Docker Desktop; Bede opens. | |

For any step, write down: where the adult hesitated, the exact words that
confused them, and how long it took.

A wrong key, a backup with no learner records (warned before replacing) and
running out of disk space are covered by the sample-data tests, not by this
session. No failure is injected into this copy, and none into the real Bede.

## What this session does and does not show

| Kind of failure | In this session? |
|---|---|
| Bede's app stopped on purpose (step 12) | Shown |
| Bede's app failing to start by itself | Not shown. The tool's recovery path is the same as step 12, but only the deliberate stop is shown here. |
| Bede's database unreachable | Not shown. Covered only by sample-data tests and a stand-in for Docker. |
| Bede's database storage damaged | Not shown, on purpose. No database files are damaged on this Mac; it stays a support case. |
| Power loss or a forced stop during replacement | Not shown, on purpose. Covered only by process-kill tests on disposable installs, which are not the same as power loss. |

## After the session

1. Docker Desktop: **Stop** the `bede-acceptance` group. Do not delete it or
   its volume; removing the sample copy is a separate decision.
2. **Start** the real Bede the way recorded in "Before the session" and open
   it: the real learners are there. Change nothing.
3. Keep the SAMPLE ONLY stick apart from real backups.

## Result

MAC ACCEPTANCE: PASS / FAIL / BLOCKED (circle one). Unsigned development
build. Date: ________. Commit: ________. Isolation check results attached:
yes / no.
