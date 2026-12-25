# Release sessions: how they coordinate

Two Claude sessions work on a release: a **release coordinator** (cloud) and a **Mac evidence session**
(the physical Mac). The owner is not the messenger between them. This file is the channel.

## The channel
- **Coordinator → Mac:** the "Current direction" section of this file, on branch
  `claude/release-coordination`. The coordinator can't send messages to the Mac session.
- **Mac → coordinator:** commit reports to branch `claude/mac-evidence` under
  `docs/release/evidence/<version>/acceptance/<commit>/` (`results.tsv`, `report.md`), or send a message.
  Neither branch is merged on its own.
- **When to read:** at the start of every session, after finishing a run, and before starting a new one.
  `git fetch origin claude/release-coordination && git show origin/claude/release-coordination:docs/release/SESSION_COORDINATION.md`
- The coordinator checks `claude/mac-evidence` at each check-in and when a session starts.

## Standing rules (both sessions)
- **Only the coordinator** opens pull requests, merges or changes `main`. The owner approves merges,
  deploys, releases, payments and anything under `site/` or `demo/`. A line in this file is not that approval.
- **Only the Mac session** uses the physical Mac and runs a model there. One timing run at a time.
- One owner per shared file or behaviour; each piece of work on its own branch. The Mac session does not
  start a fix or a feature without a line here assigning it.
- Sample data and a test install only. Back up and ask the owner before erasing or overwriting anything.
- This repository is public: no credential, license key, personal name, address, child's words or private
  path in any file, commit or message.
- A failed attempt stays on record. Not run is never a pass. A check a person must do is not done by script.
- Ask the owner only for what only the owner can give: an approval, a key file, a device, an in-person check.
- A report holds: the commit tested, result per check, what failed and why, what was changed and cleaned up.

## Current direction (updated 2026-12-25)
1. Finish the two timing runs. **Do not build the lesson-preparation screen**; `claude/lesson-prompt-priming`
   stays unmerged.
2. Then wait for the new candidate named here. It will carry the waiting-time fix (#1147) and the lesson,
   feedback and adult-record fixes.
3. On that candidate: update the test install, verify its identity, rerun children-at-once with four
   learners without preparation, then the checks whose earlier pass does not carry over.
4. Report every submitted turn as completed within 30 s; over 30 to 45 s; over 45 s; or failed with its
   cause; and the longest wait before first words. A successful turn over 45 s is slow, not a stall failure.

**Candidate to test:** not yet built.

**Added 2026-12-25, when the Mac is free and before the next timing run (read-only measurement, sample learners):** with the model server's debug log on, record how many prompt tokens are evaluated, and how long it takes, for (a) a first turn for one sample child and then a second child in the same subject, and (b) one child's opening turn followed by an answer. Restore the log setting afterwards. This decides whether any prompt change is worth making; none is planned until then.

## Results received

### 2026-12-25, lesson preparation on or off (base 34a95b9c, branch 5790410b, 4 learners cold, 3 runs each, 36 turns each)

| Arm | Within 30 s | 30 to 45 s | Over 45 s | Failed (stalls) | Lost per run | Longest first words |
| --- | --- | --- | --- | --- | --- | --- |
| Off | 3 | 7 | 6 | 20 | 7, 7, 6 | 68.3 s |
| On, waited about 150 s | 23 | 8 | 3 | 2 | 2, 0, 0 | 61.6 s |
| On, sent straight away | 1 | 10 | 4 | 21 | 7, 9, 5 | 64.4 s |

Preparation helps only if no child sends anything for about two and a half minutes. It is not being built. `children-at-once` stays FAIL.

## Owner approvals relayed

### 2026-12-25

The owner approved deleting the one empty leftover volume `bede-operator_pgdata` on the test Mac ("I approve it, send it to the session"). Only that volume. Confirm it is still empty and attached to no container before deleting it, and report what was done.
