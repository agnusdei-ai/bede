# Backups and recovery: implementation plan for review

Status: **superseded in part.** The four-step setup the owner then asked for
(2026-12-06) is built in `scripts/backup_wizard/`, on the existing
`scripts/campus_backup.py` format rather than the `age` format proposed in
section 3.1, with a symmetric recovery key and no stored key material (no
schedule was in scope, so nothing needs to encrypt unattended). Scheduling,
rotation and the 40 GB cap below are not built. See docs/PRODUCTION_SETUP.md,
"Backups with a recovery key". The original plan follows. No upload, deletion, key rotation, merge or deployment is authorized by
it. It answers the owner's direction of 2026-12-06 (recorded in section 1) and
lists the evidence required before Bede may say backup recovery is qualified.

## 1. The owner's direction (2026-12-06)

- A separate, randomly generated **backup recovery key**. In a home the parent
  keeps the recovery copy; in a school the designated administrator keeps it
  under the school's key-custody procedure.
- Backup protection is **never derived from the parent login password**.
  Changing a login password must not make existing backups unreadable.
- Encrypted off-computer backups go only to a destination the family or school
  **explicitly chose**. Cloud storage, uploads and account linking are never
  turned on automatically. A removable drive is an acceptable destination;
  cloud storage is not required. A backup destination is never an AI
  provider's storage.
- The recovery key is kept **separate from the backups**. If unattended
  backups need key material on the computer, that material and its protection
  are explained and reviewed. Bede never promises that encryption protects
  against a compromise of the running computer.
- Backup recovery is not called qualified until the recovery key has been
  **confirmed** and a **restore check on sample data** has passed.
- Backups on the same disk are an **explicitly limited option**, never the
  recommended disaster-recovery configuration.

## 2. What exists today, and why it is not enough

- `make db-backup` (and `scripts/campus_backup.py`) writes a plain SQL dump to
  `backups/` by hand, through `scripts/db_dump.sh`, as the read-only
  `bede_backup` role. Nothing runs it on a schedule and nothing prunes it.
- **A dump is not safe to copy off the computer.** Most learner columns are
  already AES-256-GCM encrypted by the application, but 27 tables carry
  `student_name` in plain text, and the dump also holds `encryption_config`
  (the wrapped data key). A dump on a USB drive or in a synced folder would
  show children's names to anyone holding it.
- **A dump alone cannot be restored.** Reading it needs `MASTER_SECRET` from
  `.env`. If the computer is lost, a dump without that secret is unreadable to
  the family as well.

## 3. Design

### 3.1 The recovery key, and why the computer never holds it

Backups are encrypted to a **public key**. Only the family's recovery key (the
matching private key) can open them.

- Setup generates a random X25519 key pair. The private half is the recovery
  key; it is shown once, written as groups with a checksum so a mistyped
  character is caught, and never written to disk.
- The computer stores only the **public** half (`BEDE_BACKUP_RECIPIENT` in
  `.env`). That is enough to make backups unattended and is not a secret: it
  can encrypt and cannot decrypt. So no locally stored material can open an
  exported backup, and the recovery key is separate from every backup by
  construction.
- **What this does not protect.** The running computer holds the live
  database and `MASTER_SECRET`. Anyone in control of the running computer can
  read the learner data there regardless of how backups are encrypted. The
  copy in setup, the parent page and the docs says this plainly.
- Changing the parent password, the child PIN or any login factor touches
  nothing here, by construction.
- **Format: the standard `age` v1 file format** (an X25519 recipient, never a
  password-based one). A family or school can then open a backup with the independent,
  open-source `age` tool even if Bede is gone, which is itself part of
  disaster recovery. See open decision 7.1.

### 3.2 What a backup contains

One file per backup, `bede-backup-<UTC time>-<short id>.age`:

1. `pg_dump --format=custom` (compressed) taken as `bede_backup`.
2. The secrets needed to read it: `MASTER_SECRET` and `SECRET_KEY`. Nothing
   else from `.env`; database passwords are made again on restore.
3. A manifest: Bede version, schema version, time, SHA-256 of the dump, row
   counts per table. No names, no record contents.

The three are packed, then encrypted as one stream. Nothing is written to disk
unencrypted; the dump streams from `pg_dump` through the encryption into a
temporary file in the destination, which is renamed into place only when
complete and checked (section 3.5).

### 3.3 Where backups go

The setup wizard asks once, with nothing pre-selected beyond the limited
local copy:

| Choice | What Bede does | Label in setup |
| --- | --- | --- |
| This computer only | Writes to `backups/` in the Bede folder | "Limited: protects against mistakes, not against a failed or lost computer" |
| A removable drive (USB or Thunderbolt) | Writes to a folder on the drive when it is connected | Recommended |
| A network share (NAS) the family or school mounts | Writes to a folder on the mounted share | Recommended |
| A folder synced by the family's own cloud drive app (iCloud Drive, Google Drive for desktop) | Writes to that folder; the family's own app copies it | Allowed, never automatic, explicit tick naming the service |

- Bede always keeps the local copy and adds **one** chosen second place.
- Bede **only writes encrypted files into a folder**. It never signs in to,
  links to or calls Apple, Google, a NAS or any provider. With "Keep
  everything on this computer" on, Bede's network boundary is unchanged.
- An AI provider is never offered as a destination, and the destination check
  refuses a folder inside Bede's own data or model directories.
- The chosen folder is bind-mounted into the backup service. A removable drive
  or share that is not present is reported, never treated as an error loop:
  local backups continue, and the next run after the drive returns copies the
  latest backup across.

### 3.4 When backups run

- A small `backup-scheduler` service in `docker-compose.yml`, so Mac, Windows
  and Linux behave identically with no cron, launchd or Task Scheduler entry
  to leave behind on uninstall. It reuses the existing `backup` service's
  hardening (read-only, `cap_drop: ALL`, the internal network, the read-only
  database role).
- Once a day at a quiet local hour, plus once on the first start after a
  missed day.
- Disk check before each run: skips with a warning when free space would fall
  below 10% or the backup would not fit.

### 3.5 Checking each backup

Without the recovery key Bede cannot decrypt a backup, so the unattended check
is structural: the file is read back in full, its `age` header and every
chunk's authentication tag are checked against the expected stream length, and
its SHA-256 is recorded. The real proof is the restore check (3.7).

### 3.6 Keeping the right number (40 GB cap)

- Keep 7 daily, 4 weekly and 12 monthly backups per destination.
- Cap each destination at 40 GB. Over the cap, the oldest monthly backups go
  first; the newest checked backup is never removed.
- Pruning touches only files Bede made: matching the name pattern **and**
  carrying a manifest Bede wrote. Other files in the folder are never touched.
- Learner records alone are small text rows and are not expected to reach this
  cap; the cap is there for backups piling up. Disk use that actually grows on
  a Bede computer is model files, Docker images left by updates and backups, so
  `make update` also removes Bede's own superseded images (never other
  projects' images, unlike `make clean` today).
- **Deletion requests reach backups only on rotation.** A student deleted today
  remains inside older backups until they age out (up to 12 months). The
  retention and privacy documents must say so; see open decision 7.3.

### 3.7 Recovery, and the restore check

- `make backup-restore FILE=...` (and a matching step in a fresh setup) asks
  for the recovery key, decrypts, checks the manifest and dump hash, restores
  through the existing `scripts/db_restore.sh` into an empty database, writes
  the two secrets into the new `.env`, then runs the migrator.
- **Restore check:** from the parent page (or the school administrator's), the
  adult types the recovery key; Bede restores the latest backup into a
  separate, temporary database, compares its row counts and one decrypted
  sample record with the live database, and removes the temporary database.
  The live data is never touched. The result and date are shown; the key is
  not kept.
- **Qualified** means all three: the key was confirmed at setup (the adult
  retyped groups chosen at random), at least one restore check passed, and it
  passed within the last 90 days. Until then the parent page says backups are
  being made but recovery has not been checked.

### 3.8 Homes and schools

- Home: the parent sees the key once in setup, confirms it, and is told to
  keep it apart from the computer (printed and filed, or in a password
  manager on another device).
- School: the key is shown only to the elevated administrator (the existing
  passkey elevation), confirmed by them, and recorded as "confirmed by an
  administrator" in the audit log without the key. A short custody checklist
  for the school's own procedure goes in the school setup document.

### 3.9 What a parent sees

A **Backups** card on Parent Setup: last backup and where, the second place
and when it was last reached, space used, whether recovery is qualified, and
the restore-check button. If backups stop (destination missing for more than
7 days, disk low, three failed runs), the card says so and, when email is set
up, one email is sent.

## 4. Pieces of work

1. `backup-scheduler` service and the backup runner (dump, pack, encrypt,
   check, rotate), with the `age` tool pinned by hash.
2. Key generation and confirmation in the setup wizard and `setup.sh`;
   `BEDE_BACKUP_RECIPIENT` and the destination written to `.env`; compose
   passes them through.
3. Destination step in the wizard (four choices above, folder picker and
   checks) and in `setup.sh`.
4. `make backup-restore`, the restore check, and the API status endpoint and
   Parent Setup card.
5. `make update` removing Bede's superseded images.
6. Docs: `PRODUCTION_SETUP.md`, `PARENT_SETUP.md`, `DATA_RETENTION.md`,
   `RETENTION_POLICY.md`, `INFORMATION_SECURITY_POLICY.md`, the school setup
   document, and `CLAUDE.md`'s architecture notes.

## 5. Evidence required before calling recovery qualified

Each item is reported as PASS, FAIL or NOT RUN. Every guard is also broken on
purpose to show its test catches it.

| # | Evidence | How |
| --- | --- | --- |
| E1 | A backup opens with the right key and fails with a wrong one | Unit test |
| E2 | A changed byte, a truncated file or a swapped chunk is refused | Unit test |
| E3 | A Bede backup opens with the independent `age` tool | Test with the real tool |
| E4 | No plain text reaches any destination | Seed sample learners with known names through the real API, back up, scan every written file and the temporary area for the names and for `MASTER_SECRET` |
| E5 | The computer holds no material that can open a backup | After setup, scan the Bede folder, `.env`, volumes and logs for the private key |
| E6 | Changing the parent password leaves backups restorable | Back up, change password, restore |
| E7 | Full recovery on sample data | Fresh stack with real Postgres: seed sample household, back up, destroy the stack and volumes, restore with the key on a new folder, compare counts and a decrypted record, sign in |
| E8 | The restore check never touches live data | Run it, then compare the live database before and after |
| E9 | A missing drive or share is handled | Remove the destination: local backups continue, status says so; restore it: the next run catches up |
| E10 | Rotation and the cap | 400 days on a test clock: the expected set remains, the cap holds, the newest is kept, a file Bede did not make is never touched |
| E11 | A failed or interrupted run leaves no file that looks complete | Kill mid-write and fill the disk mid-write |
| E12 | Setup refuses to finish backups without key confirmation, and the wizard never turns on a cloud folder by itself | Wizard tests over real HTTP |
| E13 | Copy never promises protection against a compromised running computer, and names same-disk backups as limited | Text checks on wizard, card and docs |
| E14 | Real destinations | Mac with an external drive and an iCloud Drive folder; Windows with a USB drive letter and a mapped share; Linux with a mounted drive and SMB share. NOT RUN until done on real machines |
| E15 | School custody path | Elevated administrator confirms the key; audit shows confirmation and no key |

## 6. Privacy notes

- Nothing is uploaded by Bede. A synced folder is the family's own app moving
  an encrypted file they chose to put there.
- Off-computer backups are readable only with the recovery key. Losing that key
  makes every backup permanently unreadable, including to Bede; setup says so
  before the key is confirmed.
- Backups extend how long a deleted student's data exists (section 3.6).

## 7. Open decisions for the owner

1. **Encryption tool:** ship the official `age` binary pinned by hash in the
   backup image (recommended: a small, independently audited tool, and the
   same tool a family can use to open a backup by hand), or implement the
   format with the `cryptography` library already in the lockfile (no new
   binary, but our own implementation of the format).
2. **Default:** turn on daily local backups for every install, including those
   updating from today (recommended: today there are none), with the second
   place left to the family's choice.
3. **Retention and deletion:** 12 monthly backups means a deletion reaches
   backups within 12 months. Shorten monthly retention, or accept and disclose
   it.
4. **Restore check interval:** 90 days, or another interval.
5. **Existing installs:** how and when an updating family is shown the new
   key-and-destination step (at next update, or from the parent page).
