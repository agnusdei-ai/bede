# Erasing a leased Mac before it goes back

When a school leases a Mac for Bede, the Mac must go back with no educator or
learner data that anyone could recover. Bede's software includes a tool for
this: **Erase This Mac for Lease Return**. It is part of the Bede software
package, not the installer.

## How the erase works

Bede does not write its own disk wipe, on purpose. The old DoD 5220.22-M
method overwrites a disk several times. It was made for spinning hard disks,
and on a Mac's solid-state disk repeated overwrites can miss data the disk has
moved. NIST SP 800-88 Rev. 2 (September 2025), which current DoD guidance
points to, is the standard to follow instead.

Macs with Apple silicon or an Apple T2 chip keep everything on the internal
disk encrypted in hardware. macOS's own **Erase All Content and Settings**
destroys those encryption keys, so nothing on the disk can be read back. That
is a cryptographic erase, and NIST SP 800-88 counts it as **Purge**. Bede's
tool checks the Mac and hands off to that Apple feature.

## Before you start

1. Remove Bede with the Bede installer's **Remove** button. The erase tool
   refuses to run while Bede is still installed.
2. Have a USB drive or a network folder ready for the erasure record. The
   record can't go on the Mac itself, because the Mac is about to be erased.
3. Have an administrator's name and password for the Mac. Apple's Erase
   Assistant asks for them; Bede never does.

## Steps

1. Double-click **Erase This Mac for Lease Return.command** in the Bede
   folder.
2. Choose **Erase here**, or **Managed by MDM** if your school manages its
   Macs with device management.
3. Choose the USB drive or network folder for the record.
4. Type your name, then type the Mac's serial number to confirm. This stops
   the wrong Mac from being erased.
5. **Erase here:** Erase Assistant opens. An administrator signs in and
   confirms, and macOS erases the Mac.
   **Managed by MDM:** ask IT to send the EraseDevice command to that serial
   number from your device management.
6. The erase is finished when the Mac restarts to its Hello screen. Write
   that date on the paper copy of the record.

## The erasure record

The tool saves three files named for the Mac's serial number and the time:

| File | What it holds |
|---|---|
| `.txt` | The record in plain words, with a line for the date you saw the Hello screen |
| `.json` | The same facts, for school records systems |
| `.sha256` | Checksums, so anyone can confirm the two files haven't been changed |

The record holds the serial number, model, chip, macOS version, the time
(UTC), who ran it, that Bede was removed, the erase method and the standard.
It holds no educator or learner information.

## When the tool says no

| Message | What to do |
|---|---|
| Bede is still installed | Remove Bede with the installer's Remove button, then run it again |
| Some of Bede's containers or records are still in Docker | Same: remove Bede first |
| The engine Bede runs on is still on this Mac | Same: remove Bede first |
| Neither Apple silicon nor a T2 chip | macOS can't erase this Mac by destroying keys. Your IT team erases it under NIST SP 800-88 |
| macOS older than 12 | Update macOS, then run it again |
| The folder is on this Mac's own disk | Choose a USB drive or network folder |
| The serial number didn't match | Nothing was erased. Check the serial and try again |

Every refusal leaves the Mac unchanged.

## What this tool does not do

It does not erase anything itself, and it does not see whether the erase
finished: the record says the erase was started, and the Hello screen is the
proof it finished. It does not cover external drives a school connected to the
Mac; erase or destroy those separately under the school's own policy.
