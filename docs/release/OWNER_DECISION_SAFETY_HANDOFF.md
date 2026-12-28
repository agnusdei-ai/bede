> **Superseded (Dec 28).** The Mac session reports the owner changed direction:
> no family lockout, safety contacts, naming-based email or account-review route.
> The lockout, account-review and route-deploy questions below no longer apply.
> Current review branch: `claude/child-safety-fixed-rules` at `fac1fd9d` (not `4dcc6507`)
> (no pull request, not for merge or deploy).

# For the owner's decision: child-safety handoff and the parent notice

From the Mac session, 2026-12-27. The owner asked for this to be placed here and will decide here.
Nothing below is merged, deployed or in any candidate.

**Work:** branch `claude/lesson-context-safety`, head `4881e0df7d060db2fc99553e0debed435ead5983`, based on `main` `abd452bf`.

## Decisions wanted

1. **Parent notice.** May a change to `homeschool-api/data/consent_notice.txt` be drafted for a lawyer
   to approve? Section 5 says a child's information goes only to AI and speech providers. The new
   safety email sends part of the lesson dialogue through Resend, so the notice must change before this
   ships. Section 2 says the Provider receives nothing from a self-hosted install; an account review
   request sends a license key, an install ID and a reason code. A changed notice asks every family to
   consent again.
2. **Release.** Does this go into 1.0 or wait? It is a new feature, so the scope decision of
   2026-12-26 applies.
3. **License server.** The new `/v1/account-flag` route needs a deploy the owner approves.
4. **Legal review.** Whether Agnus Dei has a duty to report once it receives an account review request,
   and how COPPA applies to a self-hosted install.

## What was built, on the owner's rulings of 2026-12-27

- The safety check reads a child's answer beside the question asked, so lesson answers about war or
  scripture are not taken for threats.
- A worrying message is emailed quietly to a parent. If the child names that parent, only the second
  parent is told. If it is unclear who is meant, no one at home is told. The child always gets a warm
  reply and a helpline.
- If both parents are named, access closes with a neutral notice and the license server emails the
  operator to review the account. No license is changed automatically.
- Parent Setup asks for both parents' addresses and what the child calls each. They are encrypted on
  the family's computer. Neither the contacts nor the review request is stored in D1. The operator
  matches the license record's ID to existing license and payment records.

## Tests

| Check | Result |
| --- | --- |
| Backend, full suite at `670ea065` | 2 failed. The missing route-table row is fixed in `4881e0df` and its file rerun (pass). `test_a_linux_pc_is_still_sized_by_its_nvidia_card` fails on a Mac and also on `main` |
| Backend, full suite at `4881e0df` | NOT RUN; only the affected files were rerun |
| Frontend, full suite at `670ea065` | 1,847 passed; types and lint without errors |
| License server | 891 passed using a stand-in for the missing `better-sqlite3` binary; types pass. The workerd signing test was NOT RUN |
| Safety check on the real model, earlier wording (`0d262486`) | 34 of 36 lesson answers allowed, 30 of 32 warning signs caught. The installed check: 7 of 36 and 27 of 32 |
| Safety check on the real model, current wording (`4881e0df`) | FAIL: 33 of 36 lesson answers allowed, 29 of 32 warning signs caught. No better than the earlier wording: it catches one sign that missed and misses one that was caught (an adult coming into the child's room at night) |
| Which parent a child names, on the real model | FAIL: 19 of 20. For "please don't make me go home", with no one named, it would have told the first parent instead of no one |
| New settings card viewed in a running Bede | NOT RUN |

**Mac session's recommendation:** do not merge this branch as it is. A child afraid to go home, or
describing an adult's night visits, must not depend on the model alone. Add fixed rules for such
phrases, tell no one at home when a child is afraid to go home, then test on new sentences. The branch
is frozen at the owner's word, so nothing has been changed.

## Known gaps

- No alert can be sent from an install without email set up. The settings card says so.
- The operator is told only if the install is connected to the license server, which is off by default.
- Not verified: whether the flagged message can still be read in the saved lesson.

## Claims about children's privacy

The owner asked whether Bede can be called "COPPA-native". Recommendation: not yet, and not "COPPA
compliant" either. `docs/COPPA_READINESS_CHECKLIST.md` (refreshed 2026-11-03) lists 12 controls met, 15
partial, 4 gaps and 3 external, and says it does not claim compliance.
