# Business setup after the EIN

Status as of 2026-12-22. Agnus Dei is a Texas LLC with its EIN and CP-575
confirmation letter in hand. This page lists what comes next, in order, for
selling Bede to families, charter schools, and 501(c)(3) organizations.

Whiteboard (shared, live): https://claude.ai/artifact/4RpCsDyirTmyNrxLEM4nKP

This is a planning checklist, not tax, legal, or financial advice. Confirm
sales tax and franchise tax treatment with a CPA.

## 1. Formed (done)

- Texas LLC filed.
- EIN issued; CP-575 confirmation letter saved.
- Beneficial ownership (BOI) report: not required. FinCEN's final rule,
  effective August 14, 2026, permanently exempts U.S.-formed companies.

## 2. Business checking account (do next)

Bring the CP-575, the certificate of formation, and the company agreement.

| Bank | Best when | Watch |
| --- | --- | --- |
| Relay (recommended) | Separate accounts, such as a sales tax set-aside | Mobile check-deposit limits |
| Mercury | Raising outside money or needing deep API integration | No cash deposits |
| Bluevine | Earning interest on checking (about 1.30% APY, variable) | Rate can change |

Before opening, confirm: free incoming ACH, a mobile check-deposit limit large
enough for an annual school license payment, invoicing, and a downloadable bank
verification letter. Then connect Helcim payouts to the account.

## 3. Tax setup

1. Texas sales and use tax permit from the Comptroller. Texas treats SaaS as a
   taxable data processing service.
2. Collect a Texas exemption certificate (Form 01-339) from each exempt charter
   school or 501(c)(3) customer, and keep it on file.
3. Ask a CPA how to tax hardware sold with a subscription.

## 4. Before selling to schools

- W-9 and bank verification letter for each school's vendor setup.
- Certificate of insurance: general liability, plus cyber or technology E&O.
- Student data privacy agreement, usually the Texas Student Privacy Alliance form.
- Cooperative purchasing contracts: BuyBoard and TIPS. Register on the Texas
  Centralized Master Bidders List (CMBL).

## Every year

- Texas franchise tax, due May 15. With revenue at or under the no-tax-due
  threshold ($2.65 million for 2026 reports), no franchise tax report is due,
  but the Public Information Report is still required each year.
- Sales tax returns on the schedule the Comptroller assigns with the permit.

## 5. Leased Macs: end of lease

Schools will either buy or lease the hardware (owner, 2026-12-22). A leased
Mac must come back with no educator or learner data that can be recovered.

1. The school returns the leased Mac.
2. After Bede is uninstalled, the school runs **Erase This Mac for Lease
   Return**. It ships with Bede's software, not with the installer, and hands
   off to what macOS already does rather than reinventing it
   (`docs/LEASED_MAC_ERASURE.md`).
3. macOS Erase All Content and Settings (or the MDM `EraseDevice` command)
   destroys the internal disk's encryption keys, so the data cannot be read
   back (cryptographic erase).
4. The tool saves an erasure record (serial, date, method, checksums) to a
   USB drive or network folder before the erase starts.

Why not a DoD 5220.22-M overwrite: it was written for spinning disks, and on a
Mac's SSD repeated overwrites can miss remapped cells. NIST SP 800-88 Rev. 2
(September 2025), which DoD guidance now points to, counts cryptographic erase
as Purge. Apple silicon and T2 Macs support Erase All Content and Settings.

## Open questions

- How many LLC members are there? This sets the default IRS tax treatment.
