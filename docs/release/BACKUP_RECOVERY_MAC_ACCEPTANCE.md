# Backup and recovery: owner acceptance on the Mac mini

**Status: NOT RUN.** One session, about 45 minutes, on the 48 GB Mac mini,
with a disposable sample copy of Bede and sample records only. It uses the
real launchers (`setup-gui`, `backup-setup`) and real Docker Desktop.

**Unsigned development build.** The candidate comes from a branch, not a
signed release. Evidence from this session is labelled "unsigned
development"; signed distribution stays on HOLD. Do not bypass macOS
protections: if macOS refuses to open a file, stop and mark the session
BLOCKED (do not use right-click Open, and do not change security settings).

Every step for the adult is a double-click, a click or typing into a page.
There are no terminal commands.

## Before the session (the person running it)

1. **The candidate is on the Mac.** In GitHub Desktop, clone the branch
   `claude/simple-setup-wizard` into a NEW folder named `bede-acceptance`
   (for example in Documents). Needs the branch to be pushed first, which is
   awaiting approval. A clone made by GitHub Desktop is not marked as
   downloaded, so its launchers open without a security bypass. If they do
   not, the session is BLOCKED.
2. **The real Bede is stopped, not removed.** Both copies use the same web
   ports, so they cannot run at once. In Docker Desktop, open Containers,
   find the real Bede group (named after its folder), and press **Stop**.
   Never press Delete. Write the group's name here: `__________`.
   If it is also named `bede-acceptance`, stop: the session is BLOCKED.
3. **A spare USB stick** with nothing needed on it, labelled "SAMPLE ONLY".
4. **Bede's local AI is ready on this Mac.** Setup pauses rather than use an
   online service; if it pauses at step 1, the session is BLOCKED (not a
   backup failure).
5. **Sample names only:** Sample Learner One, Sample Learner Two, Sample
   Learner Three. A made-up parent password used for nothing else.

## Isolation check (show it before step 2)

After step 1 below, and before any backup:

- Docker Desktop, **Containers**: a separate group named `bede-acceptance`
  is running, and the real group from "Before the session" is **stopped**.
- Docker Desktop, **Volumes**: a volume named `bede-acceptance_pgdata`
  exists, separate from the real group's `…_pgdata` volume.
- Bede (opened from the `bede-acceptance` copy) shows no learners before you
  add the sample ones.

Why this isolates it: Bede's Docker setup has no fixed name, so each folder
gets its own containers and its own database volume, named after the folder.
The backup tool works only on the folder it was double-clicked in.

If any of these does not hold, mark the session **BLOCKED** and stop.

## The session

| # | Do | Expect | Pass? |
|---|----|--------|-------|
| 1 | In `bede-acceptance`, double-click **setup-gui** and finish setup with the made-up password. Open Bede, add Sample Learner One and Sample Learner Two in Setup, save. | Bede shows the two sample learners. Then do the isolation check. | |
| 2 | Double-click **backup-setup**. **Set up backups**. Save the key as a file on the Mac (sample only), type the two parts it asks for. Plug in the USB stick. | The stick appears in the list by itself within a few seconds. | |
| 3 | Choose the stick, then **Create and check the backup**. | "Backup made and checked". | |
| 4 | Close the page. In Bede, add Sample Learner Three and save. Double-click **backup-setup** again and make a second backup on the stick (it asks you to type the key). | A second "Backup made and checked". | |
| 5 | Close the page. Double-click **backup-setup** again and choose **Get my records back**, then **Choose the backup**. | Two backups listed by date, neither already chosen. | |
| 6 | Choose the **older** backup. Type a wrong key on purpose. | "That key does not open this backup… Nothing on this computer has changed." | |
| 7 | Type the right key. **Check the backup**. | The review page lists what was checked and what was not, and says the records are replaced, not merged, and the current ones kept. | |
| 8 | **Replace the records**. Keep the page open. | The page updates by itself to "Your records are back". | |
| 9 | Open Bede. | Sample Learner One and Two only. Three is gone (replaced, not merged). | |
| 10 | Get my records back again, choose the **newer** backup, replace. | Bede shows One, Two and Three again: the records from before step 8 were recoverable. | |
| 11 | In Docker Desktop, in the `bede-acceptance` group, stop only the container named **api**. Bede no longer opens. Double-click **backup-setup**. | The tool opens and **Get my records back** works up to the review page. Choose **Cancel, change nothing**. Then start the api container again in Docker Desktop. | |

Write down, for any step: what the adult hesitated over, the exact words
that confused them, and the time each step took.

## Not covered here, on purpose

- A damaged database that will not start (the tool's recovery mode for it
  was tested only with a stand-in for Docker): no database files are
  damaged on this Mac.
- Power loss or a forced stop during replacement (tested only on disposable
  sample installs).
- Removing kept recovery copies (not a page yet).

## After the session

1. In Docker Desktop, **Stop** the `bede-acceptance` group. Do not delete it
   or its volume; whether to remove the sample copy is a separate decision.
2. **Start** the real Bede group again and open Bede: your real learners are
   there. Change nothing.
3. Keep the "SAMPLE ONLY" stick apart from real backups.

## Result

MAC ACCEPTANCE: PASS / FAIL / BLOCKED (circle one), unsigned development
build, date: __________, commit: __________.
