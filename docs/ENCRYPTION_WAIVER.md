# Disk encryption and the waiver

**Draft wording. It needs review by a lawyer before customers rely on it.**

Bede keeps one-way hashes of sign-in passwords and PINs, and the keys that
protect children's records, on the computer that runs it. Best practice is an
encrypted disk: FileVault on a Mac, BitLocker on Windows, LUKS on Linux.

`make start`, `make restart`, `make update` and `setup.sh` check for it
(`scripts/check_disk_encryption.sh`). When the disk is not encrypted, or Bede
cannot tell, a person at a terminal must turn encryption on or sign a waiver:

> I understand that anyone who obtains this computer or its disk could read
> Bede's configuration, and I accept that risk for this installation.

The waiver records a name, organization or family, the reason encryption is not
needed, and the date. It is saved in `waivers/` on the computer. Send a copy to
Bede; nothing is sent automatically. The admin status page shows whether the
disk is encrypted and whether a waiver was signed.

A waiver does not permit storing a password or PIN in readable form, or a
passkey without Touch ID, Face ID or a PIN.

**Not covered yet:** the Windows installer and the operator bundle do not run
this check.
