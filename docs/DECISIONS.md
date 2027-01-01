# Bede: Decision Register

> **What this is.** One numbered entry per decision that shapes the product and
> cannot be read off the code. A decision belongs here when someone six months
> from now would otherwise have to guess whether a thing was chosen or just
> happened.
>
> **What this is not.** Not a design document. Entries state the decision, its
> status, and what depends on it. The reasoning lives in whichever document owns
> the subject, linked from the entry. Where a design document and this register
> would say the same thing twice, the design document points here and this
> register carries it, so the fact has one home.
>
> Seeded 2026-08-13 with the commercial decisions, which had no home before this.
> Not limited to commercial subjects. Anything qualifying above may be added.

## How to read an entry

**Status** is one of three words, and each carries an obligation:

| Status | Meaning | Required |
| --- | --- | --- |
| `open` | Nobody has decided. It is due now. | `needs:` naming who or what resolves it |
| `deferred` | Decided not to decide yet, against a named trigger. | `until:` naming the trigger |
| `closed` | Decided. | `**Decided (date).**` stating what was chosen |

A `deferred` entry without a trigger is an `open` entry wearing a calmer word,
which is the failure this column exists to prevent.

**Tags** name who resolves it: `[COMMERCIAL]`, `[PRODUCT]`, `[DESIGN]`,
`[LEGAL]`, `[RESEARCH]`. The tag says *who*, the status says *when*. A tag is
not changed to make an entry feel less blocked.

`homeschool-api/tests/test_decision_register.py` enforces all of the above. It
runs in CI, and `.github/workflows/test.yml`'s change filter names this file
directly so that editing the register alone still runs the guard.

---

## 1. `[COMMERCIAL]` Pricing model: three paid tiers plus a trial

**Status:** closed

**Decided (2026-07).** Three paid tiers replacing the earlier `core`/`coop`
split, with a separate time-limited trial ahead of them. Tier 1 Concierge is a
flat annual subscription with human-delivered coaching by education generalists.
Tier 2 Guided self-service is the same flat annual shape with weekly group
community check-ins instead of one-to-one coaching. Tier 3 is metered at
**$15 per diagnostic test** with no flat fee, and includes the same community
check-ins.

Full specification in [`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md)
§14, including what the License Server tracks per tier and the scope boundary
that keeps coaching logistics out of a payment system.

**Superseded by entry 10 (2026-08).** The Fall Launch model is monthly or
annual rather than flat annual, replaces the three graded tiers with a single
household membership, reinstates a co-op tier this entry had removed, adds a
custom network tier, and carries no metered tier. Kept here unedited as the
record of what was chosen in 2026-07 and what entries 3, 5, 6 and 7 were
written against.

**Depends on this:** entries 3, 5, 6 and 7 — each of which now describes a tier
model that is no longer the one being sold. See entry 10.

---

## 2. `[COMMERCIAL]` No free or perpetual tier

**Status:** closed

**Decided (2026-07), reversing an earlier draft.** A free perpetual "Tier 0" was
drafted as a top-of-funnel option and rejected. The community layer has a real
hosting cost, and a free tier gives that away rather than covering it. Tier 3
is the low-commitment entry point instead. Pay-per-use, never zero.

Recorded as its own entry rather than a footnote to entry 1 because a rejected
option with a stated reason is the kind of thing that gets re-proposed by
someone who never saw the reason.

**Note the deliberate asymmetry with Locuto.** `agnusdei-ai/locuto` ruled the
opposite way on 2026-08-13 (free, with the household running its own relay), and
that is not an inconsistency to reconcile. Locuto's ruling is load-bearing for
its COPPA position, because a household-run relay means that company receives
nothing. Bede's licensing model does not rest on the same argument and does not
need to match.

---

## 3. `[COMMERCIAL]` Tier 3's billing primitive

**Status:** open · needs: a spike against a real Stripe account

Tier 3 bills per completed diagnostic test. The subscription billing that
[`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md) §6.1 and §11 selected for
Phase 1 is the primitive Tiers 1 and 2 need, and per-event charging is a
different one. Entry 11's move from Helcim to Stripe does not settle this
question, it only changes whose API has to answer it: Stripe offers both
metered/usage-based subscription billing and one-off charges against a saved
payment method, and which of those fits Tier 3 is unconfirmed.

This is the one tier that changes the License Server's own design rather than
just its labels. It needs a new `usage_charged` payment-event type, and a
reporting hook in `homeschool-api` wherever a real diagnostic test completes in
`services/diagnostic/`. The existing activate and heartbeat protocol reports
license status only and never usage.

**Blocks:** any Tier 3 launch. Does not block Tiers 1 and 2, which use the
already-verified subscription primitive.

---

## 4. `[COMMERCIAL]` Whether to build the Square adapter at all

**Status:** deferred · until: Phase 3 begins

Entry 11 makes Stripe the Phase 1 primary, which leaves Square as the only other
processor this design still names. Whether it is worth building is a business
call that can turn on an existing banking or point-of-sale relationship as
easily as on integration effort, and the adapter layer exists precisely so the
answer can be "not yet" indefinitely.
[`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md) §13 records that it blocks
neither Phase 1 nor Phase 2, so it is deferred rather than open.

---

## 5. `[PRODUCT]` What Tier 3 excludes

**Status:** open · needs: a product ruling

Tier 3 is specified as carrying no new or premium features added after signup.
What that actually excludes is undefined. The reading in
[`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md) §14 is that Tier 3 gets
the full result of every test it pays for, with no bundled coaching around
interpreting it, but the boundary for later features is not drawn.

Until this is answered, entry 6 cannot be built, because there is nothing
specific to gate.

---

## 6. `[DESIGN]` How tier feature-gating works

**Status:** open · needs: entry 5 answered first

**Nothing like this exists in the code today.** `core/licensing.py`'s `tier`
field gates exactly two things: the license-required boot check, and
`routers/pod.py`'s seat cap. It has never decided which features run.

Two shapes are on the table in [`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md)
§14.1: a capability table held by the License Server, or a static map in
`homeschool-api` keyed by the tier string already present in `EffectiveLicense`.
The second needs no new server round-trip, since the client already fetches
license status.

---

## 7. `[DESIGN]` The tier vocabulary in code no longer matches the pricing model

**Status:** open · needs: a migration plan, not just a rename

`core/licensing.py`'s `_VALID_TIERS` accepts `trial`, `core` and `coop`. Entry
1 replaced `core` and `coop` with three new tiers. A license issued today can
only carry a tier the pricing model no longer sells, and
`scripts/issue_license.py`'s own usage example still reads `--tier core`.

This is not only a rename. A tier string is signed into the license payload and
verified on boot, so any already-issued license carries the old vocabulary
permanently. Whatever replaces `_VALID_TIERS` has to keep verifying those, or
existing licenses stop working. `checkout/` (see entry 8) mints the same
strings and moves with it.

**The target vocabulary is now written down, and it carries a collision this
entry did not previously name.** Entry 25's
[`BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md`](BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md) fixes the
commercial tiers as `family`/`coop`/`network`, so `coop` now appears in both
vocabularies meaning two different things: a legacy signed tier, and the
Co-op Membership. The mapping between commercial and signed tiers therefore
has to be explicit in code rather than a string passthrough. That contract's
§11 is the compatibility plan this entry `needs:`; it does not perform the
migration.

**Amended 2026-10-11 — the presentation half shipped; the design question is
untouched.** Five surfaces rendered the signed tier verbatim to a parent, so
under entry 35's self-serve catalog every annual Family Membership — which
mints `core` on purpose — told the customer they held a "Core license", and in
Spanish a "Licencia principal", a word implying a ladder with a lesser tier
beneath it that entry 10 abolished. `core/tier_display.py` and
`homeschool-tutor/src/utils/licenseTierLabel.ts` now map a signed tier to the
name on the price list (`core` → Family Membership, per `SELLING_BEDE.md`'s own
operator mapping; `coop` → "Co-op or Network Membership", since it serves both
and the payload cannot distinguish them). No signed byte, payload field, or
verifier moved, and no label is ever a `CommercialTier` value — asserted, since
widening a display helper until it returns one is how entry 28's forbidden
mapping would arrive by drift.

**That changes nothing about this entry's question**, which is whether the two
vocabularies should be reconciled at all. It remains `open` and is a `[DESIGN]`
ruling. Two findings worth carrying into it, both verified against the code:
**nothing branches on the signed tier** (every read in `homeschool-api` is an
f-string, a log argument, or a status field), and a mapping from
`{trial, core, coop}` to `{family, coop, network}` **cannot be a function**,
because `coop` serves a Co-op *or* a Network and the signed payload carries
nothing to tell them apart — so §J Stage A item 1's "written mapping between
vocabularies" is not constructible for `coop` from the credential, which is a
sharper statement of what "a plan, not a rename" has to mean.

**Correction:** this entry's reference to "that contract's §11" does not
resolve. The entitlement contract is lettered A–J with no numbered sections;
§11 belongs to `LICENSE_SERVER_DESIGN.md`. The compatibility plan is §C plus
§J's Stage A list.

**Ruled on the narrower question, 2026-09-07 — entry 28.** There is no implicit
mapping, and a legacy signed tier is never inferred to be a commercial one
because the names collide. That does not close this entry: it names what a
future mapping must be (explicit, separately approved, with a migration plan),
which is exactly what this entry still `needs:`. `core/commercial_tiers.py`
carries the guard that fails if a mapping is added without one.

---

## 8. `[COMMERCIAL]` The checkout pipeline predates the current pricing model

**Status:** closed

**Decided (2026-08-15): closed unmerged, and not because of its own quality.**
Pull request #82 built the entire paid and trial pipeline as a standalone
Cloudflare Worker — license minting in the wire format `core/licensing.py`
already verifies, a D1 ledger, a trial guard, and 50 passing tests — and was
open from 2026-07-14.

Three separate things ruled it out, any one of which would have been enough. It
was built against an **orphaned git history**: its branch and `main` share no
common ancestor at all (different root commits; `git merge` refuses outright),
so it was never mergeable by ordinary means regardless of its contents. Its
processor is Helcim, which entry 11 has since replaced. And it was built for the
`core`/`coop` split that entry 1 replaced, with subscription billing only, so it
does not implement Tier 3's metered charging either.

What survives it is the design, not the code: the pipeline it describes is the
one [`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md) §11 Phase 1 still
calls for, and its Stripe implementation — which existed in that branch before a
later commit swapped it for Helcim — is the shape to rebuild from.

---

## 9. `[COMMERCIAL]` Prices are not published

**Status:** closed

**Decided (2026-08), reversing the position described below.** Prices are
published. `demo/public/launch.html` (deployed at `/bede/launch.html`) carries
the membership pricing ahead of the September 30 Fall Launch, and the demo
entry screen links to it. The call-request form on `site/index.html` remains,
now as the way onto the Fall Launch list rather than the only way to learn a
price.

The reasoning below still holds for the Network Partnership tier specifically —
that one is genuinely a conversation, and is published as "custom" — but it did
not justify withholding every price from every visitor. Entry 10 records the
model now published.

The original entry, kept for the record:

No price appears anywhere a prospective family can read. `site/index.html`
offers a call-request form with a pricing checkbox, routed to `SALES_EMAIL`.
Every price in entry 1 lives in an internal design document.

This may be deliberate, since a concierge tier is a conversation rather than a
checkout. It is recorded as open because nothing states it was chosen, and a
sales-led motion for a $15 metered tier is a different proposition from one for
an annual concierge subscription. Answering this decides whether the marketing
site needs a pricing page at all.

---

## 10. `[COMMERCIAL]` Fall Launch pricing: one Family Membership, plus co-op and network

**Status:** closed

**Decided (2026-08), superseding entry 1.** One membership for a household,
not a ladder of tiers. Priced per family with no per-child multiplier:

| Membership | Price | Shape |
| --- | --- | --- |
| Family Membership | $199/month, or $2,149/year | Up to 6 children. Annual saves $239. |
| Co-op Membership | from $149/family/month | Ten-family minimum |
| Network Partnership | custom | Schools and organizations |

**Amended by entry 67 (2026-12-16):** the annual price is now $1,999, so paying
yearly saves $389. Monthly stays $199. The tables in this entry keep the
original figures as the record of what was decided then.

**Amended by entry 69 (2026-12-21):** monthly is withdrawn. The Family
Membership is $1,999 a year for the first 100 families while they renew, and
$2,599 a year for every family after them.

Every membership carries the same five things — Bede Tutor, Locuto messaging,
the Family Portal, parent tools and oversight, and verified access. Bede
Classical Core is included; publisher curriculum editions are sold separately.

**Per-family pricing is the load-bearing choice, not the headline number.**
Every comparable in this market is priced per student — Classical Conversations
at $400–700/student/year, forest-school hybrids at $3,049–3,800/child/year for
one day a week. Pricing per family inverts with household size, and that
inversion is the figure to publish:

| Children | Effective per child, per month |
| --- | --- |
| 1 | $199 |
| 2 | $99.50 |
| 3 | $66.33 |
| 4 | $49.75 |
| 5 or 6 | Less again |

Three children is the figure to lead with, at $66.33 per child per month —
below Classical Conversations per child, for a whole year rather than one day
a week.

**What changed from entry 1:** monthly (or annual) rather than flat annual;
one household tier rather than three graded ones, so there is no feature
ladder to gate; the metered $15-per-diagnostic tier is not part of this
launch; a co-op tier returns, having been removed by entry 1; and a custom
network tier is added for schools and organizations.

**An earlier draft of this entry named three consumer tiers** — Family $129,
Guided $199, Complete $299 — and was superseded within the same month by the
market-analyst pricing recorded above. It is noted here rather than kept,
because a three-tier ladder implies feature gating (entries 5 and 6) that this
model does not need.

**The 6-child cap is new and has no implementation.** `routers/pod.py`'s seat
cap is driven by `core/licensing.py`, whose `_VALID_TIERS` knows nothing about
this model. See entry 7, whose finding is now larger rather than smaller.

**Not decided here:** whether the metered diagnostic tier is cancelled or
merely absent from this launch; where the Co-op Membership's "from" ends; and
how monthly billing reconciles with the offline, phone-home-free license
verification `core/licensing.py` deliberately implements. Each is its own entry
when someone rules on it.

**Two items left this list on 2026-09-07.** Whether a trial precedes the Family
Membership is now entry 29, and what happens to a household above the 6-child
figure is now entry 30. Both were ruled rather than answered: there is no
commercial trial, and **no cap policy is authorized at all** — which means the
6-child figure above remains a price-list statement and is deliberately not a
number any code enforces. Entry 30 says why that distinction matters.

---

## 11. `[COMMERCIAL]` Payment processor: Stripe, replacing Helcim

**Status:** closed

**Decided (2026-08-15).** Stripe is the Phase 1 processor.
[`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md) §6.1 and §11 are rewritten
accordingly, and Helcim is removed from that document rather than demoted — it is
no longer a candidate, so leaving it listed would misdescribe the design.

The earlier choice picked Helcim on **effective card-processing cost**: no
monthly platform fee, no per-recurring-charge surcharge, and interchange-plus
averaging below Stripe's and Square's online rates for recurring billing. That
reasoning was about rates, and on rates it was sound. What it did not weigh is
that §5 had already locked **Cloudflare Workers** as the runtime, and processor
support for that runtime is not uniform.

Two things decided it, and they point the same way:

**Least code.** §6.1's canonical `PaymentEvent` vocabulary was already
Stripe-shaped, on the same reasoning `services/adapters/base.py` uses Anthropic's
shape as canonical. So the Stripe adapter is a near-passthrough while every other
processor needs a translation layer. Choosing Stripe deletes work that choosing
anything else preserves.

**Workers compatibility.** Stripe publishes a Cloudflare Workers path —
`Stripe.createFetchHttpClient()` for the HTTP client, and `constructEventAsync()`
with `Stripe.createSubtleCryptoProvider()` for webhook verification against
Workers' async Web Crypto. The synchronous `constructEvent` throws on Workers, so
this is a compatibility property rather than a convenience. Square's SDK has no
equivalent documented support and defaults to `node-fetch`; its HMAC-SHA256
verification would be hand-rolled against `crypto.subtle`. Helcim would have been
hand-rolled too — which is precisely what PR #82 did, and precisely why it
shipped with three Helcim API details its author could not confirm from
documentation alone (entry 8).

**Square is not ruled out**, it is deferred: it remains the one other processor
this design names, behind the same adapter layer, and entry 4 governs whether it
is ever built.

**What this does not decide.** Tier 3's per-event billing primitive stays open
(entry 3) — choosing a processor does not settle which of Stripe's two relevant
mechanisms fits, and that still needs a spike against a real account. Nor does
this re-open §5: Workers remain the runtime, and this choice reinforces it.

**The rate argument survives and can be re-run.** The adapter layer exists so the
business can change processors without the issuance logic changing. What it
should not do is buy a rate advantage with unverifiable integration code sitting
on the critical path to taking money.

---

## 12. `[DESIGN]` What `lockfile-freshness` should compare against

**Status:** closed

**RE-DECIDED (2026-09-02): the per-PR gate no longer resolves against PyPI.**
On the repository owner's instruction, after `protobuf` 7.36.0 → 7.36.1 turned
this red on #479 — a change to a follow-up question in the tutor prompt, which
touches no dependency. That is the fourth recorded occurrence, and the first
since the palliative this entry closed on was switched off, so nothing absorbed
it.

**What replaced it is not the alternative this entry rejected in August.** That
alternative — "fail only when `requirements*.in` changed without the lockfiles
changing alongside them" — is a git-diff check, and it verifies nothing about
the lockfile's *content*: two files touched in one commit is not evidence that
one was derived from the other.

`homeschool-api/scripts/check_lockfile_consistency.py` checks the property the
gate was written to protect, directly and offline: **every requirement declared
in an `.in` file must be present in the matching lockfile at a version its
specifier accepts.** It reads two text files, resolves nothing, and reaches no
network, so a release published five minutes ago cannot affect the result. It
catches a package added and never compiled in, a package removed from `.in`
that the lockfile still installs, and — the one that actually matters — **a
floor raised for a security fix that the lockfile does not honour**, which
fails silently today: nothing errors, nothing is missing, and the version the
floor was raised to rule out is exactly what ships.

**What is genuinely given up**, stated plainly because this entry's August
reasoning about it was correct: the pins can now sit behind what the floors
permit with nothing saying so. Currency is now an **attended** concern, not a
per-PR gate — which follows from this entry's own 2026-08-19 finding that a
refresh changes what production installs on its next deploy and is therefore a
deployment, not CI hygiene. `check_lockfile_freshness.sh` and
`lockfile-refresh.yml`'s `workflow_dispatch` both remain, unchanged, for a
refresh run by someone watching the deploy.

Transitive pins are verified against nothing. Verifying the transitive closure
is exactly what needs a resolver, and a resolver is what made the gate
non-deterministic. That limit is written into the checker's own docstring
rather than left to be rediscovered.

`homeschool-api/tests/test_lockfile_consistency_gate.py` pins the replacement
in both directions — that it still catches a raised floor, and that CI has not
gone back to the live resolve. The job name `lockfile-freshness` is deliberately
unchanged: it may be configured as a required status check, and renaming it
would silently stop that requirement applying to anything.

**The August decision below is left standing**, as the 2026-08-19 amendment
left it, because the reasoning is what changed rather than being wrong. It
weighed supply-chain currency against pull-request noise, correctly, on a
premise (that automation absorbed the toil) that no longer holds.

---

**Decided (2026-08-15): keep the live resolve.** The property it buys is worth
the recurring refresh — the committed lockfile is what `pip-compile` produces
*today*, so the pins CI installs are never quietly behind what the floors
permit. The alternative below would have bought a quieter gate by giving that
up, and a lockfile sitting months behind its own floors with nothing to say so
is the worse failure for a product whose dependencies reach a child's device.

What made this affordable rather than merely principled is that
`.github/workflows/lockfile-refresh.yml` now absorbs the toil: a daily job
regenerates and keeps one standing pull request open, never merging. The cost
that prompted the question — a person regenerating by hand while unrelated PRs
sat blocked — is the part that was removed. The gate's shape is unchanged and
deliberately so.

The reasoning below is kept because the trade is real and someone will
reasonably ask again.

`scripts/check_lockfile_freshness.sh` regenerates from `requirements*.in` and
fails if the committed lockfiles differ. Its own header states the intent:
catch "a file that looks maintained but silently isn't" — an `.in` edited
without regenerating.

It compares against a **live resolve**, so it also fails whenever any
transitive dependency publishes a release, with nothing in the repository
having changed. That happened twice on 2026-08-15 (`openai` 3.0.0 → 3.1.0 in
entry-free #439, `charset-normalizer` 3.5.0 → 3.5.1 in #443), and both times
it blocked unrelated pull requests until someone regenerated by hand.

**The alternative** is to fail only when `requirements*.in` changed without the
lockfiles changing alongside them — a comparison against the previous commit
rather than against PyPI. That tests exactly the drift the gate was written
for and would never fire on an upstream publish.

**What each choice costs.** Comparing against a live resolve keeps a real
property: the committed lockfile is what `pip-compile` produces *today*, so
the pins CI installs are never quietly behind what the floors permit.
Comparing against the previous commit gives that up — a lockfile could sit
months behind its own floors and nothing would say so — in exchange for a gate
that only fires on human error. That is a security-posture trade rather than
a tidy-up, which is why it went to the founder instead of being taken in
passing.

**Not a performance concern — a monitoring artifact (2026-08-16).** Recorded
because the investigation was opened and closed the same day, and would
otherwise be opened again. This job appeared to run 20+ minutes on one commit
and 7 on another with byte-identical lockfiles, which read as alarming
variance in the live resolve and as a real cost against this entry's decision.
It was not. GitHub's check-runs API returned stale `in_progress` readings for
several minutes after each job had already finished, and the step-level
`get_workflow_job` endpoint reached for as a second opinion returned stale
data too. The true durations were **6.5 and 9 minutes** — ordinary variance.

Two things follow. The wall-clock cost of comparing against a live resolve is
not currently a reason to revisit this entry; the decision stands on the
reasoning above, unchanged. And a duration read off the GitHub API mid-run is
not evidence — take timings from `completed_at - started_at` after the job
reports, never from how long a status has appeared to be pending.

**The palliative is now switched off, and this entry's justification with
it (2026-08-19).** On the repository owner's instruction: refreshing the
backend lockfiles was causing instance instability on the deployed backend.
`.github/workflows/lockfile-refresh.yml`'s `schedule:` is removed;
`workflow_dispatch` is kept so a deliberate, attended refresh is still
possible.

**This entry weighed two things and should have weighed three.** It traded
supply-chain currency against pull-request noise. It never considered that
every refresh changes what Render installs on the next deploy, into an
instance with almost no memory headroom — `services/transcription.py`
records `bede-demo-api` being OOM-killed at 642MB against a 512MB cap, a
failure that reached real families as a voice bug rather than as a memory
error. Pulling the newest resolvable versions of ~110 packages into that,
daily, is a production risk the entry never named. A dependency refresh is
not a CI-hygiene question; it is a deployment.

**The decision text above is left standing** because it was genuinely made
and its reasoning about supply-chain currency is unchanged. But the
sentence "what made this affordable rather than merely principled is that
`lockfile-refresh.yml` now absorbs the toil" is no longer true, and nothing
absorbs it now. `lockfile-freshness` will go red on unrelated pull requests
whenever a transitive dependency publishes, exactly as before the workflow
existed.

**That makes the question this entry closed live again**, and the
alternative it rejected — comparing against the previous commit rather than
a live resolve — now has an argument on its side that was not on the table
in August: it would stop the gate demanding a dependency change nobody
asked for. Left `closed` rather than reopened unilaterally, because
reopening a founder's ruling is the founder's call; flagged here so the
next person does not have to rediscover that the premise moved.

**The palliative this decision rests on had never once run (2026-08-18).** This
entry closes on a specific bargain: the live resolve is worth its cost
*because* `lockfile-refresh.yml` removes the manual toil. On 2026-08-18
`cuda-pathfinder` 1.6.0 → 1.6.1 turned `lockfile-freshness` red on an unrelated
PR, exactly as this entry predicts — and the refresh job did not absorb it. It
failed, opened nothing, and the red gate sat there.

Two defects, neither of which the two earlier green runs could have revealed:
those runs found no drift, so `drifted=false` skipped every step after the
regeneration. **The first time the job was actually needed was the first time
its pull-request path ran at all** — the same never-exercised shape as
`demo-watchdog.yml`'s repair job, and worth expecting from any workflow whose
real path is conditional.

1. `gh pr create --body "${{ steps.summary.outputs.body }}"` interpolated the
   PR body into the shell script, so bash command-substituted the backticks in
   its own markdown. Fixed by passing it through `env:`, and pinned by
   `homeschool-api/tests/test_workflow_script_injection.py`.
2. `GitHub Actions is not permitted to create or approve pull requests` — a
   repository setting, not a file in this repo. `pull-requests: write` is
   necessary and not sufficient. **Until someone enables Settings → Actions →
   General → Workflow permissions → "Allow GitHub Actions to create and approve
   pull requests", this entry's bargain does not hold and the toil is manual
   again.** The job now says so in its own failure output and links the pushed
   branch, rather than ending on a bare GraphQL error.

The decision itself is unchanged — the live resolve still buys the property it
was kept for. What is recorded here is that its cost was being paid by a person
rather than by the automation, silently, for three days.

**AMENDED 2026-10-01: a third question, which neither check was asking.**
This entry split *consistency* (does the lockfile honour the `.in`?) from
*currency* (are these today's pins?). Both are about drift. Neither asks **is
anything we ship known to be vulnerable**, and that question went unasked
between pull requests — which cost two incidents in one day, urllib3
(CVE-2026-97687/97688/97689) and pypdf (eight advisories, CVE-2026-102993
through -103000), each found only because a human happened to look.

`.github/workflows/security-patch.yml` and
`homeschool-api/scripts/security_patch.py` ask it daily and propose the fix.
**This does not reverse the instruction that disabled `lockfile-refresh.yml`'s
schedule** — that instruction was about refreshing ~110 packages into a
memory-constrained production instance, and it stands. The patcher moves only
packages with a live advisory, each to the *lowest* version that clears it, and
refuses to violate a declared ceiling (`setuptools<84` exists so
`pkg_resources` survives for `webrtcvad`, which voice authentication depends
on). A security fix is the smallest change that stops being vulnerable; a
refresh is a deployment decision, and the two stay separate.


---

## 13. `[COMMERCIAL]` Whether the membership is broken into à la carte components

**Status:** open · needs: a founder ruling, informed by beta pricing responses
(`docs/BETA_SURVEY.md`'s price-and-unit questions)

Entry 10 sells one Family Membership carrying five things — Bede Tutor, Locuto
messaging, the Family Portal, parent tools and oversight, and verified access.
The question is whether those should also be purchasable separately.

**The evidence lives in [docs/PRICING_RESEARCH.md](PRICING_RESEARCH.md)**, per
this register's own rule that the design document carries the argument and the
register carries the state. That document names eleven studies, states each
one's evidence class, and states where each stops.

**Why this is `open` rather than closed on the research.** Every model in that
literature turns on the distribution of household reservation prices across the
five components and how those valuations correlate, and nobody has measured
that for Bede. The literature narrows the shape of the answer; it cannot supply
the number. The measurement that would settle it is already commissioned —
`docs/BETA_SURVEY.md`'s price-and-unit questions — which is what this entry
waits on.

**What the research does narrow**, each point sourced in the research document:

- A flat à la carte grid is the one option ruled out (§3.1).
- The strongest finding points at a middle path: where consumers do not value
  every component positively, "pick N of J" beats both pure bundling and
  individual sale, and that holds under incomplete information about
  reservation values, which is our state (§3.2).
- Bede's own asymmetry — Locuto has network externality, the tutor has none —
  has a named optimum: the bundle plus exactly one standalone, which fixes both
  the count and the identity of the component to unbundle (§3.3).
- Tiers should nest rather than fan out (§3.4); per-family pricing survives
  (§3.5); any bundle discount should stay modest (§3.6).
- "A menu would confuse parents" is not supported by the evidence; the real cap
  on menu size is menu cost (§3.7).
- Two findings cut the other way and are recorded as such (§4).

**Two components are outside the economics.** Parent tools and oversight, and
verified access, are not features to be priced off. A membership with the
guardrails removed makes the safety posture a paid upgrade, which
`docs/CONSTITUTION.md`'s non-negotiable rules do not leave open as a commercial
option. They stay in every membership at every tier whatever this entry
resolves to.

**The recommendation awaiting a ruling:** keep the Family Membership as the
headline, add exactly one standalone (Bede Tutor), keep Locuto, the Family
Portal, oversight and verified access bundle-only, keep the tiers nested, cap
the visible menu at four, and keep the bundle discount modest. Nothing on
`site/` changes until the ruling. `docs/PRICING_RESEARCH.md` §6 states what
beta responses would change it.

---

## 14. `[PRODUCT]` Peer-device capability wire schema (iOS↔Android multi-device)

**Status:** open · needs: a joint schema negotiation between both repos'
owners — a two-sided design decision, not a solo implementation task

**Opened** because `services/locuto_ipc/capabilities.py`'s `CAPABILITIES = {}`
has no agreed wire schema in either repo, and `agnusdei-ai/locuto`'s
`docs/bede-ipc-spec.md` §4 forbids one side inventing it unilaterally. A
capability negotiation format is an interface contract between two codebases;
one side authoring it alone is the silent scope-widening this project refuses
elsewhere.

**What it blocks:** a second physical device acting as a peer for multi-device
testing. It does **not** block single-device client-path testing, which is
ready — see `docs/PRODUCTION_SETUP.md`'s tablet setup and the `/trust`
onboarding page.

**What closing it requires:**

- A joint schema negotiation between both repos' owners.
- Named capability fields, a versioning strategy, and a rule for what a peer
  does when it receives a capability it does not recognise — reject cleanly or
  degrade, the same degrade-and-disclose discipline applied elsewhere in this
  codebase rather than an unstated default.
- Test coverage proving **both** the known-capability and unknown-capability
  paths behave as specified.

**Stop condition, stated because the obvious one is wrong.** This entry closes
when the schema is agreed in both repos, implemented, and the
unknown-capability path is proven by test — **not** when `CAPABILITIES` stops
being empty. An empty dict with an unagreed schema behind it is not the same
thing as a real, negotiated contract, and a populated dict without one is
worse: it looks finished.

**Not to be confused with entry 25.** That entry defines the *commercial*
entitlement contract between the two products — how a purchase becomes a
provisioned household. This entry is the *runtime* wire schema for a local
socket. They share a product pairing and nothing else: no identifier, no
transport, no schema. Entry 25 being adopted does nothing for this entry, and
an implementer who closes one has not touched the other.

**Related:** `docs/LOCUTO_CONNECTOR_DECISIONS.md` holds the connector's own
pre-implementation packets; this entry carries the state, per this register's
own design-document-points-here rule. Entry 25 for the commercial contract.

---

## 15. `[PRODUCT]` The minimum OS version is unenforced by design

**Status:** closed

**Decided (2026-08-16): run on feature detection; add no version gate.**
`docs/RELEASE_QUALITY_GATES.md` states iOS/iPadOS 15.6 as the minimum
supported version. Nothing in the code enforces it, and nothing should.

A device below the floor is **not turned away**. It runs, and each capability
it lacks degrades on its own feature check — `navigator.audioSession`
(iOS/iPadOS 17+) behind a capability check plus try/catch, `h-dvh` falling
back to ordinary viewport height, `getUserMedia` inside a real user gesture
with a classified error when it is refused. "Supported" therefore states what
this project will stand behind and answer questions about, not what the
software will consent to run on.

**Why no gate.** A version check is a claim about capability inferred from a
number, and the inference is wrong in both directions: it refuses devices that
work, and it admits devices that do not once a vendor moves a feature between
releases. User-agent parsing is worse — it is the string most often
misreported, including by the third-party in-app browsers `docs/VOICE_SETUP.md`
already documents as a real source of trouble. A feature check asks the device
the actual question.

**The cost, stated.** A family on an unsupported build gets a partly-degraded
Bede rather than a clear "your device is too old." That is the accepted trade:
this codebase's standing position is that silent degradation is the worst
outcome, and the defence here is per-feature reporting at the point of failure
(a denied microphone surfaces as a plain-language chat message; a missing
picture renders as a captioned card) rather than a blanket refusal at the door
that would also stop devices that were fine.

**Verified rather than assumed.** The only reads of `navigator.userAgent` in
either frontend are the diagnostic log lines in `hooks/diagnostics.ts` and its
demo mirror; nothing anywhere branches on a platform or a version. If a future
change adds a gate, this entry is what it has to argue against.

**Its premise moved, its decision did not (2026-08-16).** This entry was
written against a stated 15.6 floor, which entry 16 superseded hours later.
The no-gate decision is unaffected and is if anything stronger without a
number to gate on: with support defined by the vendor's own moving list, a
hardcoded version check would be wrong the moment that list changed.


---

## 16. `[PRODUCT]` No minimum OS version — support tracks the vendor's own catalog

**Status:** closed

**Decided (2026-08-16), superseding the 15.6 floor recorded the same day.**
Bede states no minimum iOS/iPadOS version. Supported means **the versions
Apple itself still supports**, referencing Apple's own currently-supported
list rather than a number restated here.

**Why the number was the wrong instrument.** A named floor ages in one
direction only. It accumulates legacy commitments and never sheds them, so a
version chosen once quietly becomes a promise about hardware the vendor has
itself stopped supporting — a bias toward legacy devices dressed as a
compatibility guarantee. This project is open-ecosystem on hardware, and a
frozen floor pulls directly against staying current with what Apple ships.

**What this does not change.** Nothing in the code enforces a version and
nothing should (entry 15). No device is turned away; each capability a device
lacks degrades on its own feature check. This is a change to what the project
*says*, not to what any device *does* — a 15.5 device behaved the same before
and after.

**The honest cost.** A rule that defers to a third party means the supported
set changes without any commit here, so the docs cannot be read as a snapshot
of it. That is the intended trade: a set that silently stays current is worth
more than a number that is precise and steadily less true. Anyone needing the
exact set on a given day reads Apple's list, not this repository.

**What was deleted with it.** The 15.6 floor's stated-but-unrecorded rationale
question is moot — there is no longer a number needing one.
`docs/RELEASE_QUALITY_GATES.md`'s platform table keeps its older observations,
relabelled as historical observations rather than support statements, because
deleting a true observation would be erasing a fact rather than removing a
commitment.

---

## 17. `[PRODUCT]` Whether Bede ships releases, or delivers continuously from `main`

**Status:** closed

**Decided (2026-10-01).** Continuous delivery from `main`. No tags, no
release artifact, no staging period — and, as the ruling's own stated
reason, **security fixes ship as they land rather than waiting for a release
boundary**: *"continuous security and patching of underlying infrastructure
relative to Bede's operating model. If software is vulnerable, we need to
continuously apply fixes and updates in CI."*

That reason is what settles it rather than the convenience. A tagged release
would put a queue between a published advisory and the families exposed to
it, and this product's whole update path (`make update` = `git pull` plus a
rebuild) is what makes a same-day patch reach them at all. The two advisories
of 2026-10-01 — urllib3, then pypdf two hours later — are the worked example:
both reached every family's next rebuild the day they were fixed.

**The obligation this creates is the point, and it is not optional.** With no
moment between merged and shipped, `main` must be continuously proven rather
than periodically blessed. Three things carry that and none may be weakened
without reopening this entry: the merge gate (Gate 1 in
`docs/RELEASE_QUALITY_GATES.md`), `dependency-audit` blocking any merge that
installs a known-vulnerable pin, and `.github/workflows/security-patch.yml`
proposing the fix within a day of an advisory being published. See entry 12's
2026-10-01 amendment for why that last one is not the lockfile refresh this
repository switched off.

**Today's answer is "continuously from `main`", by default rather than by
decision.** That is what this entry exists to convert into a choice.
`docs/RELEASE_QUALITY_GATES.md`'s opening section states the mechanics and
the evidence; in short, all four Bede services are `build:` rather than
`image:`, nothing is published to a registry, and `make update` is
`git pull` plus a rebuild. A family runs whatever `main` was when they typed
it. No tag has ever been cut, there is no `CHANGELOG`, and the `1.0.0` in both
`package.json` files is read by nothing.

**Continuous-from-`main` is a legitimate choice for this product**, not an
oversight to correct on sight. There is no registry to publish to, no binary
to sign for most of the stack, and a self-hosted family rebuilding from source
gets fixes the day they land. The cost is that there is **no moment between
merged and shipped** — no staging period in which anything could be caught —
which is why the merge gate is a release gate here and why the periodic proofs
listed in that document are load-bearing rather than nice to have.

**Tagged releases would cost more than a tag.** `make update` would have to
check out a tag rather than pull `main`, which changes the update path for
every family already running Bede. Cutting tags *without* that change is the
option to refuse outright: it produces a version number nothing reads, which
is the "config that looks maintained but silently isn't" failure this
repository has shipped twice — the 22 settings `docker-compose.yml` never
passed through, and `DiagnosticEvidenceLog`'s docstring contradicting its
design doc for four phases.

**What would make tagging worth it**, so the ruling has something to weigh:
a support conversation needing "which version are you on" to be answerable;
a paid tier whose licence terms reference a release; a change that cannot be
rolled forward safely and needs families held back; or an installer
distribution where the artifact and the source can drift.

**Related:** the `1.0.0` in both `package.json` files should either start
meaning something or be recognised as decorative under whichever model wins —
today it is neither read nor updated.

---

## 18. `[LEGAL]` The extracted governance kit ships under Apache-2.0, inside a proprietary repository

**Status:** closed

**Decided (2026-08).** `agent-governance/` — a generic extraction of Bede's
own governance layer, carrying no product name, persona, trademark, curriculum,
or domain content — is published by Agnus Dei Technologies, LLC, the same
licensor as the rest of this repository, and licensed to everyone under the
Apache License, Version 2.0. The rest of this repository stays proprietary and unchanged.
`LICENSE` section 6 states the carve-out so the two cannot be confused, and
section 5's trademark reservation continues to apply to it: the licence covers
the prompts and code, never the "Bede" name or mark.

**Why Apache-2.0 over MIT or CC BY.** The artifact is meant to be
quoted and adapted into other people's agents, so the express patent grant and
the NOTICE convention fit it better than MIT's shorter terms. CC BY would have been the
alternative if this were published as prose. Half the package is code,
including the tests that make the prompt rules enforceable.

**Why give it away at all.** It is the part of this work with no competitive
value and real external value. Nothing in it is specific to homeschooling,
classical education, or children. What remains is the structure: a
digest-verified constitution, an escalation boundary, an action-safety fork,
and the code backstops that keep the prose from being decoration. Keeping it
proprietary would protect nothing, since a reader of the public repository can
already see the pattern.

**What the licence does not do**, stated because a permissive licence invites
the assumption that it does: it carries no warranty that an agent governed by
these prompts will behave, and it grants no trademark rights. The package says
so in its own `NOTICE`.

**Amended 2026-10-08 — the licensor is named correctly.** This entry, the root
`LICENSE` carve-out, the package's `NOTICE`, its seven source headers, the
public `README`, and the carve-out test all named **Adapt Cloud** as the
publisher and copyright holder. Nothing in the repository said what that entity
was, or how it related to Agnus Dei Technologies, LLC, which the root `LICENSE`
names as the owner of everything else and which the installer, the privacy
notices and every product surface name too. So a permissive grant was being
made in one company's name, inside a repository owned by another, with the
relationship stated nowhere — defective as a grant and ambiguous as a
carve-out, which is the precise failure the carve-out test's own docstring
warns about. It was a stale placeholder, now corrected everywhere to Agnus Dei
Technologies, LLC. **Nothing about the licensing decision changed**: the
directory is still Apache-2.0, still carries no product name, and still grants
no trademark rights. Only the licensor's name is now the real one, and
`test_license_carveout.py` derives it from the root `LICENSE` rather than
restating it, so the two cannot disagree again.

**Related:** `agent-governance/README.md` carries the argument. This entry carries the
state. The package's own guards run in CI via `.github/workflows/test.yml`.

---

## 19. `[PRODUCT]` The LDC deployment runs Bede's model locally, on donated or locally-built hardware

**Status:** closed

**Decided (2026-09-02).** For deployment into less-developed markets — the
Philippines is the first named — Bede runs **fully on local hardware**: a
repurposed or donated Linux server on the family's, school's, or parish's own
premises, serving tablets over the LAN, with the language model running on that
same machine. No cloud model provider, no per-token cost, and no dependency on
an internet connection for a lesson to happen.

**This is the architecture the codebase already has**, not a new one.
`services/adapters/router.py`'s default `BEDE_ADAPTER_ORDER` is `local,anthropic`
and has never required `ANTHROPIC_API_KEY` to boot;
`services/transcription.py` defaults to in-process `faster-whisper`, which is
already the only correct answer for a household whose premise is that a child's
voice never leaves the LAN. What the LDC case does is make the *optional* path
the *only* path, and force the hardware question to be answered concretely
rather than left as "needs a GPU" (`docs/PROVIDER_ADAPTERS.md`).

**What this decision closes off.** Offline-tolerance work — service workers,
queued turns, cached lessons surviving an outage — was proposed as the LDC
enabler and is **rejected on this ground**: it solves a problem this deployment
does not have. A LAN with the server in the room is not an unreliable network.
The remaining connectivity questions (a family's own internet for updates,
licence renewal, feedback email) are administrative and asynchronous, not
lesson-blocking.

**What it does not close off**, and what actually becomes load-bearing instead:

* **Hardware sizing is now a product surface.** A deployment that cannot be
  bought or donated against a written spec cannot be deployed at all. See
  `docs/LDC_DEPLOYMENT.md` for the tiers.
* **Model quality at a size that fits.** Bede is a tool-calling agent with a
  large cached system prompt (constitution, persona, subject block, verbatim
  catalogs) and a per-turn moderation classification. A model small enough for
  donated hardware must still call tools reliably and follow the constitution.
  That is a capability question, not a throughput question, and it is the real
  risk in this decision — recorded as entry 20.
* **Power, not bandwidth, is the environmental constraint** in the markets named.
  A UPS is in the spec for that reason.

**Related:** `docs/LDC_DEPLOYMENT.md` (the sizing work and its assumptions),
`docs/PROVIDER_ADAPTERS.md` (the adapter layer this rests on), entry 20.

---

## 20. `[RESEARCH]` Which locally-runnable model is good enough to be Bede

**Status:** open · needs: a measured evaluation of candidate open-weight models
against Bede's actual prompt and tool set, on the hardware tiers in
`docs/LDC_DEPLOYMENT.md` — not a benchmark score, and not a judgement from
reading model cards.

Entry 19 commits to running the model locally. It does not establish that any
model which fits on donated hardware can *be* Bede, and nothing in this
repository has measured that. `core/config.py`'s `local_llm_model` default
(`Qwen/Qwen3-Coder-30B-A3B-Instruct` until entry 43; since then there is no
default name and the recommended vLLM model is
`mistralai/Mistral-Small-3.2-24B-Instruct-2506`) was chosen as a plausible
self-hosted option, never evaluated against this application's own
requirements. Entry 43 changed which models are the defaults on provenance
grounds; it does not resolve this entry, which still needs the measured
evaluation.

**What has to hold, in rough order of how likely it is to be the thing that
fails:**

1. **Tool calling.** Eleven tools, several with required fields and one
   (`show_visual_aid`) whose ids must come from a supplied list. A model that
   calls tools *plausibly* rather than *correctly* produces silent failures —
   `services/tool_registry.py` exists partly because hallucinated tool names
   were already a considered case.
2. **Instruction adherence under a long cached prompt.** The static block
   carries the constitution, fifteen sacred rules, stage guidance and up to
   ~26 interpolated notes. Adherence degrades with prompt length differently
   across models, and the rules that would degrade first are the ones nothing
   else enforces.
3. **The moderation classifier.** `services/moderation.py` runs on every turn
   on the same model. It failed open until entry 51 (2026-12-05); it now
   fails closed, so a model that cannot answer in the documented shape within
   the time budget no longer removes a safety layer silently: it stops lessons
   instead. That makes format compliance and latency of the classifier call a
   measured requirement of any local model, alongside its accuracy.
4. **Non-English quality**, if a locale beyond `en` is ever offered here.
   Open-weight models degrade unevenly across languages.

**Explicitly not resolvable by reading benchmarks.** MMLU and its relatives say
nothing about whether a model will emit a well-formed `record_phonics_evidence`
call or decline to be argued out of the constitution. `scripts/adversarial_probe.py`
is the existing harness for the second half of that and already runs against a
configurable adapter.

**Until this is resolved,** the tiers in `docs/LDC_DEPLOYMENT.md` are sized on
memory and throughput arithmetic — which is deterministic and can be stated
honestly — with the model choice within each tier left as a range. A spec that
names a model this project has not run is a spec that will be wrong in the
field, where nobody can fix it.

---

## 21. `[COMMERCIAL]` Provider / co-op administration as a distinct product surface

**Status:** deferred · until: `docs/BETA_SURVEY.md`'s educator instrument
(`site/educators/`) returns enough responses to say whether organisations,
rather than individual families, are a real channel — and, for the LDC case,
whether a deployment is administered by a school, a parish, or a family.

Every deployment today assumes one family administering their own pod: a single
`PARENT_PASSWORD`, one `CHILD_PIN`, up to ten students, one licence. Entry 19's
LDC deployment plausibly breaks that assumption — a donated server in a parish
hall serves several families, and the person who administers it is not any of
those children's parent.

Two markets ask for the same capability from different directions. US co-ops
are already being surveyed for it. Philippine homeschooling is commonly
conducted through accredited providers rather than independently, which would
make the provider, not the family, the entity that deploys and administers.
*(This second claim is from general knowledge of the market and has not been
verified against current DepEd requirements — do not build on it without
checking.)*

**Why deferred rather than open.** The capability is substantial —
multi-tenancy touches the encryption key hierarchy (`core/encryption.py`'s
per-student keys), the single-parent-identity assumption in
`core/parent_lockout.py`, and the licence model. Building it before knowing
whether either channel is real is the expensive mistake; the survey that would
tell us is already deployed and collecting.

**What must not be quietly assumed while this is deferred:** that a
multi-family deployment can be reached by adding students to one pod. It cannot
— the constitution's `authority_order` places the parent as the child's primary
educator, and one shared parent credential across unrelated families would put
each family's records in reach of the others. That is a data-protection
question, not a UX one.

**Related:** entry 19, `docs/BETA_SURVEY.md`, `docs/DATA_RETENTION.md`.

---

## 22. `[RESEARCH]` The third locale is French, and it is not started yet

**Status:** deferred · until: entry 21 (institutional administration) is
resolved, entry 20's model evaluation is extended to the candidate language,
`docs/LOCALE_RESEARCH.md` §5.1's Whisper measurement is done, and a named
French-speaking Catholic educator has agreed to source and review the verbatim
catalogs.

**The evidence is in [`LOCALE_RESEARCH.md`](LOCALE_RESEARCH.md).** This entry
carries the state; that document carries the argument, per this register's own
rule about a fact having one home.

**French** is the third locale when a third locale is started. It is the only
candidate where the need is largest (the Democratic Republic of the Congo has
~55 million Catholics, the most in Africa, and is a UN least developed country,
as are Madagascar and Haiti), the deployment thesis in entry 19 matches, model
and speech tooling are strong, and public-domain devotional content in the
shape the verbatim catalogs require exists.

**It is deferred rather than open because three findings say starting now would
be effort spent ahead of its blocker:**

* **The market is institutional, and entry 21 is deferred.** French reaches its
  population through Catholic schools and parishes; the Philippines reaches
  families through DepEd-accredited providers (confirmed against DepEd Order
  No. 001, s. 2022 — this closes the "unverified" flag entry 21 carries). Bede
  assumes one family, one parent credential. No locale unlocks a market the
  architecture cannot serve.
* **French Africa is the hardest case for a language-mediated tutor.** About
  80% of 10-year-olds in Western and Central Africa cannot read a simple text,
  and roughly 90% of Sub-Saharan students are taught in a language other than
  the one they speak at home. Bede is Socratic dialogue and narration — the most
  language-dependent method there is. French cannot ship as a straight locale
  port; it needs home-language scaffolding, which is a larger feature and is not
  designed.
* **The first LDC deployment needs no third locale at all.** Republic Act 12027
  (2024) reverted the Philippine medium of instruction to Filipino and English.
  Bede in English is already curriculum-aligned in the market that prompted
  this question.

**Filipino is rejected**, on RA 12027, recorded so it is not re-proposed.

**Portuguese is the runner-up, and its blocker may lift on its own.** Brazil has
the world's largest Catholic population (~140 million) and better model and
speech support than French, with none of the language-of-instruction problem —
but STF *RE 1492951* (March 2025) held that homeschooling is not lawfully
exercisable absent federal regulation, and struck down state authorisations. If
PL 1338/2022 passes the Senate, Portuguese becomes the strongest candidate and
this entry should be re-decided rather than followed.

**A blocking unknown that applies to `es` as already shipped**, not only to a
future locale: `core/config.py` sets `whisper_model_size: "base"` (74M, the
second-smallest Whisper), and this project has never measured its accuracy on
children speaking any non-English language. Cheap to resolve and recorded in
`LOCALE_RESEARCH.md` §5.1 rather than assumed away.

**The cheapest next step is not a locale.** `docs/BETA_SURVEY.md` asks nothing
about language or market, so nothing in this repository measures demand for any
of this. Adding a locale question to the educator instrument costs almost
nothing and is what would move this entry.

**Related:** entries 19, 20, 21; `docs/LOCALIZATION.md` (which records that
shipped locales are AI-drafted first passes needing native review).

---

## 23. `[RESEARCH]` No ARM build of Bede has ever been verified to run

**Status:** open · needs: a boot of the stack on a real ARM board. The
emulated build is done and passed (below); what remains is hardware, and every
ARM purchase in `docs/LDC_DEPLOYMENT.md` §9 and §10 still rests on it.

Entry 19 commits the developing-market deployment to hardware on the premises,
and the low-power candidates for that are ARM: the NVIDIA Jetson line, and
single-board computers. **Nothing in this repository has ever built or tested
for arm64.** Every CI runner is `ubuntu-latest` on x86-64, including
`production-regression.yml`, whose entire purpose is proving the Docker stack
really boots.

So "Bede runs on a Jetson" is an assumption, and the hardware spec says so
rather than implying otherwise.

**Three dependencies are known to be architecture-sensitive**, all in
`homeschool-api/Dockerfile`:

* `torch==2.13.0` is installed from `download.pytorch.org/whl/cpu`, an index
  chosen deliberately to keep the CUDA-bundled build out of a CPU-only
  container. On a Jetson that reasoning inverts and the required wheel is
  NVIDIA's own Jetson build.
* `webrtcvad` has no prebuilt wheel and compiles from source — which is why
  that Dockerfile installs `gcc` and `python3-dev` at all. It already failed
  once on x86, and was not caught until the image was first built end to end.
* `ctranslate2`, behind `faster-whisper`, is the other compiled dependency and
  sits on the voice path — the one a child notices first.

**Why open rather than deferred:** a deferral needs a trigger, and this has no
external event to wait for. It is blocked on nobody, costs an afternoon, and
gates spending. Buying hardware first and discovering this afterwards is how a
donated deployment becomes shelfware.

**Deliberately not resolved by adding arm64 to every pull request.** A
cross-architecture build under QEMU is slow enough to change the shape of the
contributor loop, and the question here is one-time: does the stack run on this
architecture at all.

**A partial answer now exists, and it is emulated, not hardware.**
`.github/workflows/arm64-build-check.yml` builds the API image for
`linux/arm64` under QEMU and imports both the three architecture-sensitive
dependencies and Bede's own modules. Added because the hardware is not on hand
and a test point before a purchase order is worth more than none. It is
`workflow_dispatch` plus a **path-filtered** `pull_request` trigger — the
Dockerfile and the dependency manifests only, which are the sole files that can
change the answer — so an ordinary pull request still never runs it. That is a
refinement of the paragraph above rather than a reversal of it.

**First run, 2026-09-02: passed, in ~74 minutes.** `torch 2.13.0+cpu`,
`ctranslate2 4.8.2`, `soundfile 0.14.0`, plus `webrtcvad`, `faster_whisper` and
`resemblyzer` all imported on `aarch64`; Bede's own modules loaded and built a
static prompt of 28,709 characters, byte-identical to the same build on x86.

**The predicted top risk did not materialise.** `download.pytorch.org/whl/cpu`
was the most likely failure — an index chosen for x86 CPU-only containers,
which might plausibly have carried no aarch64 wheel at all. It has one. So the
dependency set exists for the architecture, which is the thing that could have
made every ARM option in `docs/LDC_DEPLOYMENT.md` moot.

**What it cannot establish, and no emulated run can:** anything about CUDA (a
Jetson runs NVIDIA's L4T base images and its own torch build, not
`python:3.12-slim` on arm64), anything about tokens per second, or that the
full Compose stack boots. **The green run reduced this entry's risk materially.
Only real hardware closes it**, which is why the status stays `open` — what it
now `needs:` is a boot on a real board, not a first build.

**Related:** entry 19, entry 20 (which model), `docs/LDC_DEPLOYMENT.md` §10.4.

---

## 24. `[PRODUCT]` Accessibility is plain settings, never a "dyslexia mode"

**Status:** closed

**Decided (2026-09-05).** A parent asked for accommodations for dyslexia and
other learning differences. The obvious build is a **dyslexia mode**. What
shipped instead is four ordinary settings any parent can turn on for any
student — `letter_spacing`, `line_spacing` and `frequent_break_offers` — none
of which names a condition.

**Amended (2026-09-05).** A fourth, `text_size`, shipped and was **removed the
same day**. `TextSizeControl`/`useTextScale` already offered text size in both
the app and the demo — a floating control on every screen scaling the **root**
font size 87.5%-175% (WCAG 2.1 SC 1.4.4), reaching every rem-based size in the
product rather than the five elements a per-student setting could. It was added
without checking for the control that already existed. Two controls for one
thing, the newer strictly weaker, is worse than either alone, so the newer went.
The evidence supports the surviving placement independently: text size is a
*preference* (§4.4 — bigger is not reliably better, and the direction reverses
with age), and a per-device control the reader sets themselves is where this
codebase already puts preferences, as `useChatTheme`'s colours are. Recorded
here rather than quietly reverted, since "add text size to the reading panel"
is an obvious-sounding request and this is the reason it is refused;
`readingPresentation.test.ts` and `test_accessibility_research.py` both guard
it.

**Amended (2026-09-05).** Who may *reach* the spacing settings changed, on an
explicit product decision. They stay **parent-set and per-student** — that
remains the right owner, since deciding a child needs an accommodation is a
judgment about that child, reachable by the parent who lives with them and not
by this software. But the consequence had come out inverted: text size, whose
evidence is contested and whose direction reverses with age, sat one tap away
on every screen, while letter spacing — the best-supported thing in this whole
area — could only be changed by leaving the lesson, opening Parent Setup,
editing a `<select>` and saving the pod. A child mid-passage cannot do that and
a parent sitting beside them will not. An accommodation out of reach at the
moment it is needed is not much of an accommodation.

So the parent's value is now the **starting point**, and the reader may move it
on the device in front of them (`useReadingPresentation.ts`), exactly as they
already may with text size and the chat colours. Two properties keep the parent
in charge, and both are pinned by test:

* **The child's change is per-device and never writes back to
  `StudentConfig`**, so it cannot silently undo, for every device, what a
  parent decided.
* **A parent who changes their mind wins.** Each stored override records the
  parent value it was made *against*; when the parent's current value differs,
  the override is stale and ignored — the same reading rule 9 already gives a
  parent's own `current_unit` against a stored bookmark.

Deliberately **not** gated on `appearance_locked`. That flag hides the
theme/bubble picker so a child cannot spend the lesson choosing colours;
colours are a preference and spacing is the accommodation, and locking a child
out of the one setting that measurably helps them read, to stop them fiddling,
is the wrong trade. A parent who wants a value enforced sets it, and their
change overrides the child's.

**The evidence is in [`ACCESSIBILITY_RESEARCH.md`](ACCESSIBILITY_RESEARCH.md).**
This entry carries the state; that document carries the argument, per this
register's own rule about a fact having one home.

**Two findings decided it, and they point the same way.**

* **Naming a setting after a condition would make this software hold a
  diagnosis**, which `_learning_support_note`'s own rules already forbid Bede
  from doing in words. It would also fit two children with the same diagnosis
  equally badly. And the published objection to the strongest result here
  (Skottun and Skoyles 2012) argues the spacing benefit may belong to poor
  readers *generally* — which is an argument for a plain setting rather than
  one behind a diagnosis a family must first obtain.
* **The most-requested feature in a dyslexia mode does not work.**
  Dyslexia-specific fonts show no improvement in reading rate or accuracy and
  sometimes perform worse than Arial; the International Dyslexia Association's
  own position is that no reliable evidence supports them. **No dyslexia font
  is offered**, and `readingPresentation.test.ts` fails if one is added.

**The four settings are deliberately not equally well founded, and the UI says
so in the words a parent reads.** Letter spacing is strong (Zorzi et al. 2012:
doubled accuracy, >20% faster, replicated across two languages). Line spacing
is design guidance only. Text size is offered as a *preference* and never
described as an accommodation, because the direction reverses with age.
`frequent_break_offers` is not an evidence claim at all — it removes an
arbitrary age gate on a choice that belongs to the parent.

**Closed rather than open because nothing external is being waited on.** What
remains unknown is stated in that document's §7 and is unknowable without
measuring real children using Bede, which is not a decision anyone is blocked
on.

**Related:** `docs/PARENT_SETUP.md`, `docs/SPECIAL_NEEDS.md`,
`homeschool-tutor/src/utils/readingPresentation.ts`.

---

## 25. `[COMMERCIAL]` The Bede–Locuto commercial entitlement vocabulary is adopted at v1.3.0

**Status:** closed

**Decided (2026-09).** Bede and Locuto adopt one shared vocabulary for stating
what a paying customer has bought and what provisioning status that purchase
has reached: the **Bede–Locuto Commercial Entitlement Contract**, at
`contract_version` **1.3.0**. Its canonical block — everything between the
`CONTRACT-V1-BEGIN` and `CONTRACT-V1-END` markers — is byte-identical in both
repositories, and its sha256 is
`d8649901af66e3a9145f79a7bbe5b9f9dd88e6c7dd3dbde3b37901a6b0f99e53`. That digest
is the parity token, and what it enforces is narrower than the byte-identity
just claimed: `homeschool-api/tests/test_entitlement_contract.py` hashes
**this** repository's block and fails if a single byte of it changes, so a
silent unilateral edit here is impossible. It never reads Locuto's copy.
Byte-identity across the two rests on review at adoption, plus Locuto's own
equivalent check on its own block — and a *coordinated* divergence, both blocks
edited and both digests updated, is caught by neither. The block's own section A
states this rather than leaving it to be inferred. An earlier version of this
entry said the test made a change landing in one repository and not the other a
defect rather than a divergence, which is a norm this contract states and not
something any check here performs.

**Adopting a contract implements nothing, and this entry is closed on the
adoption rather than on anything working.** No change to
`homeschool-api/core/licensing.py`, `_VALID_TIERS`, the signed license payload,
verification, `routers/pod.py`'s seat cap,
`homeschool-api/scripts/issue_license.py`, `docker-compose.yml`, or any runtime
code. An earlier version of this entry also listed `checkout/`, which does not
exist — entry 8 records that the pull request which would have built it was
closed unmerged — and naming an absent surface in a list of untouched ones
reads as evidence it is there. It registers no capability and does not fill
`services/locuto_ipc/capabilities.py`'s deliberately empty registry, which
stays empty; the joint schema negotiation `docs/LOCUTO_CONNECTOR_DECISIONS.md`
requires is untouched by this. What was decided is that both products will use
these words when they build, not that either has built.

**Three questions it hands forward rather than answers:**

* **Monthly billing.** The contract describes an annual prepaid term only, with
  an explicit `effective_at` and `expires_at`. Entry 10 sells a Family
  Membership monthly or annually. Now entry 26, and open (entry 26 since closed by entry 69) — the contract asserts
  this gap is recorded as an open decision in both repositories, and that was
  not true of this register until entry 26 existed.
* **Two spelling collisions, and the second is the sharper one.** The signed
  legacy tier `coop` and the commercial tier `coop` are different values that
  happen to be spelled the same, and denote the same *kind* of thing. Bede's
  signed `seats` and the contract's `max_seats` denote **opposite
  populations** — `routers/pod.py` enforces `seats` as a count of children,
  while `max_seats` counts adults — so the obvious name-matching mapping leaves
  a family entitlement with no child limit at all. Section C rule 6 states the
  correct correspondence (`seats` maps to `max_children`, never `max_seats`).
  Neither collision is resolved by a mapping being *stated*; both need entry
  7's migration plan, still owed.
* **`family_portal` is sold and undefined.** It is named in entry 10's list of
  what every membership carries and in the contract's `entitled_services`, and
  neither repository defines what surface it denotes or who delivers it. Now
  entry 27, and open, for the same reason as entry 26.

**Related:** `docs/BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md`, and entries 7, 10, 26
and 27.

---

## 26. `[COMMERCIAL]` Whether monthly billing is in the first commercial phase

**Status:** closed

**Decided (2026-12-21, owner, entry 69).** Monthly billing is not offered in
the first commercial phase. This supersedes the 2026-10-11 ruling below, which
is kept as the record of what was decided then; the `contract_version` it
waited on is no longer needed for launch.

**Ruled (2026-10-11, owner directive).** Paid plans are available on a
**monthly or annual** basis. Monthly is in. Of the two shapes this entry
named, that is the second one, and it names its own consequence: the
entitlement contract describes only an annual prepaid term, so monthly needs a
term model that renews on a cadence rather than once — a new `contract_version`
agreed with the other repository, not an edit this one can make. That is now
the whole of what this entry waits on.

**Two things follow immediately, and neither is a licence to configure
billing.** First, no surface may describe annual as the only way to buy:
`demo/public/launch.html` already publishes both ($199/month, or $2,149/year),
and `license-server/src/routes/storefront.ts` renders the monthly figure as
comparison text with no way to buy it — entry 35 routed monthly to the manual
runbook deliberately, and that routing is what this ruling eventually
supersedes. Second, **the $2,149 figure's plan and cadence are already
explicitly resolved and agree in both places that carry them**: `launch.html`
publishes it as the Family Membership's annual price, and
`license-server/src/license/entitlements.ts` maps it to
`{tier: "core", seats: 6, termDays: 365}`. No second entitlement row exists for
monthly, and `configuredEntitlements()` is a one-slot design ("the ONE path,
never a picker") — so representing monthly in checkout is a catalog change that
waits on the contract above, not a copy change.

Entry 10 sells the Family Membership at **$199/month, or $2,149/year**. The
Bede–Locuto Commercial Entitlement Contract
(`docs/BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md`) describes **only the annual
prepaid path**: one term, an explicit `effective_at`, an explicit `expires_at`,
paid in advance. Its section F says so in as many words, and lists monthly
subscription billing and its enforcement among what it deliberately leaves
undecided.

So a monthly product is sold today that the shared vocabulary does not
describe. That is not a defect in either document — the contract states its own
scope honestly, and the pricing entry states what is sold — but it is a gap
somebody has to close before a checkout mints anything, because a checkout
cannot mint an entitlement in a shape the contract has no words for.

**Open rather than deferred, because nothing is being waited on.** The
information needed to rule is already in hand: what is sold, and what the
contract covers. What is missing is a decision about which of the two moves.

**Two shapes the ruling could take, and they are not equally cheap.** Either
the monthly path is out of the first commercial phase, and annual prepaid is
what phase 1 sells — which needs entry 10's published pricing to say so — or
monthly is in, and the contract needs a term model that renews on a cadence
rather than once, which is a new `contract_version` agreed with
`agnusdei-ai/locuto` rather than an edit Bede can make alone.

**Named as a Stage B prerequisite by the contract itself.** Section J's Stage B
list requires this ruling before payment integration may start, alongside a
specified service-to-service transport and a named operator role owning
`failed` and `manual_review`.

**Related:** entry 10, entry 25, `docs/BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md`.

---

## 27. `[PRODUCT]` What `family_portal` actually denotes

**Status:** open · needs: a written definition from product ownership

Entry 10 lists **the Family Portal** among the five things every membership
carries, and `family_portal` is one of exactly three values in the entitlement
contract's `entitled_services`. Neither repository defines what surface it is,
what a person does on it, who builds it, or how it is delivered. It is sold and
it is undefined.

The other two service values are not like this. `bede_tutor` is this
repository, and `locuto` is `agnusdei-ai/locuto`; each names something that
exists and that someone owns. `family_portal` names a promise.

**Until it is defined, sales material may not describe it as a separately
delivered surface.** That is the contract's own section D rule, and it binds
`site/`, the pricing page and anything else a prospective family reads. Nor may
any implementation treat its presence in `entitled_services` as an instruction
to provision something — which is the general rule for every service in that
set (entitlement is never provisioning), and which matters most for the one
member nobody can point at.

**What would close this** is a written definition from product ownership: what
the surface is, who delivers it, and whether it is distinct from the parent
tools and oversight that entry 10 already lists beside it. The plausible
reading — that it is a name for `ParentSetup.tsx` and `Progress.tsx` together,
already built and already included — would close it cheaply, but nobody has
said so, and a guess written down reads afterwards as a decision.

**A second surface now depends on this one.** The 2026-10-11 owner directive
(entry 37) gives a Community tier access to "community-only portal resources".
That names this undefined surface as the thing a whole tier's access is
measured against, so the definition this entry waits on is now load-bearing for
an access-control boundary rather than only for sales material. The rule above
is unchanged and still binds: until it is defined, no sales material may
describe it as a separately delivered surface.

**Related:** entry 10, entry 25, entry 37,
`docs/BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md`.

---

## 28. `[COMMERCIAL]` Legacy signed tiers map to no commercial tier

**Status:** closed

**Decided (2026-09-07).** There is **no implicit mapping** between a legacy
signed tier and a commercial tier, and a legacy tier is never inferred to be a
commercial one merely because the names collide — `coop` included. Any future
mapping requires an explicit, separately approved policy decision and a
migration plan.

**The collision is the whole reason this needed ruling rather than assuming.**
`core/licensing.py` verifies `trial`, `core` and `coop` inside an Ed25519-signed
payload; `docs/BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md` §C fixes the commercial
tiers as `family`, `coop` and `network`. So `coop` names two different things in
two vocabularies, and §C rule 2 already forbade reading either from the other's
field. What rule 2 did not say is whether a mapping was *wanted*. This says it
is not, until somebody decides otherwise in writing.

**Implemented as an absence, guarded rather than trusted.**
`core/commercial_tiers.py` has no mapping function, and
`test_no_legacy_to_commercial_mapping_exists` scans that module's own namespace
for a mapping-shaped symbol so one cannot be added quietly.
`describe_legacy_tier` deliberately returns prose for an operator rather than a
`CommercialTier`, so no call site can mistake it for a mapping or grow one by
accident.

**Direction of authority is untouched.** §C rule 4 already settles it: a
commercial entitlement may inform what an operator provisions and may never
override, relax, or substitute for what a signed license verifies. Where the
two disagree the signed license governs, and the disagreement is a
`manual_review` condition that `compare_children_limit` reports and does not
resolve.

**Related:** entry 7 (which this constrains without closing), entry 25,
`docs/BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md` §C.

---

## 29. `[COMMERCIAL]` There is no commercial trial tier

**Status:** closed

**Decided (2026-09-07).** No commercial trial. `TRIAL` is not added to the
commercial vocabulary, and no existing concept is treated as a commercial
entitlement without a contract amendment and explicit approval. A trial remains
what it already was: a **signed-license tier only**, verified by
`core/licensing.py`, expiring, and carrying no commercial meaning.

**This was listed as undecided in entry 10 and blocked two stages.**
`docs/BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md` §J names it as a precondition for
Stage A *and* for Stage B, the latter because a checkout that mints a tier
string has to know which vocabulary it is minting into.

**Why it could not be answered by implementation.** §C rule 3 says `core` and
`trial` have no commercial counterpart and Stage A must not invent one. The
commercial tier set is fixed at three by the contract, so adding a fourth member
would have been a **contract amendment** wearing the clothes of an enum edit —
the cross-repository semantic change that requires a companion change in
`agnusdei-ai/locuto` and parity verification, not a decision an implementing
agent may take.

**Guarded:** `test_core_and_trial_are_not_commercial_tiers` and
`test_exactly_three_canonical_commercial_tiers` both fail if a fourth member
appears.

**Related:** entry 1 (the superseded pricing model that carried a trial),
entry 10, entry 25.

---

## 30. `[COMMERCIAL]` No cap policy is authorized

**Status:** closed

**Decided (2026-09-07).** **No cap policy.** No numeric children, seat, account
or related cap is embedded on the strength of pricing material or a naming
inference. Any cap requires a separately approved policy stating its authority,
the population it affects, its enforcement point, and its migration behavior for
customers already outside it.

**This is narrower and stricter than the question it answers.** The question was
what happens to a household above the Family Membership's 6-child figure. The
ruling declines to answer it in code at all: the figure in entry 10 is a
**price-list statement**, and a price list is not an enforcement authority. A
cap read off a marketing page and written into a constant is exactly the kind of
number that later turns out to have governed real customers without anyone
having decided it should.

**What already enforces a limit is unchanged and is not this.**
`routers/pod.py` enforces the `seats` count inside the signed license, which is
a per-deployment issued value rather than a policy figure. This ruling does not
touch it, raise it, lower it, or reinterpret it.

**Guarded:** `test_no_cap_policy_is_embedded` fails if a numeric cap constant
appears in `core/commercial_tiers.py`. The four limit fields
(`max_children`, `max_households`, `max_seats`, `max_organizations`) are
*representations* of a value an entitlement may carry, defaulting to `None`,
which per §E means "not constrained by this field" and never zero and never
unlimited-by-default.

**The fail-closed consequence is intended.** A consumer that cannot determine a
limit it needs in order to provision safely sets `manual_review` rather than
assuming a generous value. An above-cap household therefore reaches an operator
and a Co-op conversation rather than being auto-upgraded, auto-priced, or
silently allowed.

**Related:** entry 10, entry 25,
`docs/BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md` §E and §J item 3.

---

## 31. `[DESIGN]` Key lifecycle for an offline-verified credential is lifetime plus fail-closed detection, not scheduled rotation

**Status:** closed

**Decided (2026-09-08).** For a credential verified **offline, against an
embedded public key, with no phone-home and no revocation**, lifecycle
management is three things and not a rotation schedule:

1. **A bounded lifetime** — the expiry signed into the payload at issue time.
   `CI_TEST_LICENSE_KEY`'s convention is a multi-year `trial` license rather
   than a perpetual `core` one, precisely so the credential dies on its own if
   nothing else catches it.
2. **Fail-closed detection** — the credential's failure must stop something.
   This is what **#495** supplies, and it is the component that was missing.
3. **A named owner** who holds the offline signing key and acts when 2 fires.

**A fixed, universal rotation interval was looked for and does not exist here.**
The repository has no scheduled rotation cadence for any credential.
`MASTER_SECRET` rotation is event-driven (`rotate_master_secret()`, closed
2026-08-02); the CI license has an expiry, which is a lifetime rather than a
cadence; the signing keypair has neither. So there was nothing to remove, and
this entry records the position that replaces the interval nobody had rather
than describing a deletion that did not happen.

**Detection was the real gap, not cadence.** `CI_TEST_LICENSE_KEY` had been
invalid for an unknown period while `production-regression` reported green on
every run, because the step that checks it ran `continue-on-error: true`. The
GitHub REST API compounds it: for such a step it reports
`conclusion: success` whether or not the step failed, so the field a reader
naturally consults cannot distinguish the two. That masking was diagnosed on
2026-09-07 and is what #495 removes. **A rotation interval would not have
helped**, because nothing would have told anyone the interval had lapsed.

**Automated rotation of the production signing key inside CI is refused.**
Automating reissue of `CI_TEST_LICENSE_KEY` requires the Ed25519 **private
signing key** to be reachable by automation. That key mints licenses at any
tier, seat count and expiry, without limit and without revocation, so placing
it in CI converts a leaked test credential into a leaked minting authority —
strictly worse than the problem being solved, and a direct reversal of the
design decision that keeps the key offline and out of every repository and CI
environment.

**This refusal stands until overridden in writing, citing this entry**, and any
override should state that it supersedes the offline-signing-key constraint
rather than working around it quietly.

**What is not refused — and was later taken for CI specifically.** Giving CI
its **own** keypair, so the production-regression stack mints a fresh
short-lived license per run and holds no long-lived secret at all, is a
legitimate option and became the chosen workflow on 2026-09-09 once the old
`CI_TEST_LICENSE_KEY`'s signature drift turned unrelated pushes red. Its
honest cost remains the same: the run exercises a build carrying a CI public
key, so it no longer proves that the *shipped* `PUBLIC_KEY_PEM` matches the
real private key. That property now needs a separate check; it is no longer
what `production-regression.yml` is evidence for.

**The compromise case has no plan, and that is now written down where a
responder will meet it.** `docs/INCIDENT_RESPONSE.md` gains a
"Compromised license signing key" section recording the hard fact that rotation
invalidates every already-issued customer license simultaneously, and stating
explicitly that no migration plan exists and none should be invented under
incident conditions.

**Related:** entry 7, entry 25,
[`docs/INCIDENT_RESPONSE.md`](INCIDENT_RESPONSE.md),
[`docs/PRODUCTION_SETUP.md`](PRODUCTION_SETUP.md).

---

## 32. `[DESIGN]` Whether a turn observes the child's answer in its own pass before deciding what to do

**Status:** open · needs: a founder call on whether a second model round-trip on every tutoring turn is worth what it buys

This is a latency and cost decision before it is an architecture one, and
the number is knowable: measure it against `GET /admin/agentic-loop-stats`,
which already reports what a multi-round turn costs today.

**The question.** A controller sketch reviewed on 2026-09-29 separated two
things Bede currently does at once:

```
evidence = await observe_student_response(objective, response)
action   = await tutor.propose_action(lesson, level, evidence, prior_observations)
```

Bede does the second and, inside it, the model may choose to emit evidence
as a silent tool call (`record_skill_evidence` and its three siblings). So
evidence is a **byproduct of acting**, never an **input to deciding**. The
model never sees a considered judgment of the answer it is responding to,
because it is forming both in one pass.

**What splitting them would buy.** A judgment made before the action is a
judgment that can be *checked* before the action — the Action Validator
(`services/action_governance.py`) could gate on the observation, and the
observation would be recorded whether or not the model remembered to call
the tool. Evidence capture stops depending on the model's own diligence,
which is the same argument that moved the follow-up count out of the prompt
and into `_consecutive_question_turns`.

**What it costs, and why that is not obviously worth paying.** Every turn
becomes two model calls instead of one. The bounded tool_result loop is
deliberately built the other way: an ordinary turn "always exits after one
round, byte-for-byte the same as before this loop existed," and the two
reactable tools were chosen precisely so extra round-trips are the
exception. Doubling the floor reverses that, on the one path a child waits
on in real time. A self-hosted family on a local model pays it in latency
they can feel.

**Not a gap in the controller.** The other seven stages of that sketch all
exist and are named in CLAUDE.md's "Bede's turn controller". Two inputs
that genuinely were missing — the follow-up count and the time budget —
were built the same day (#507). This one is the remaining difference, and
it is a deliberate open question rather than an oversight: the current
shape is a defensible choice, not an accident.

**A cheaper middle option to weigh first.** The observation could be
computed without a second model call at all, from what the turn already
produces — the evidence tools' own arguments, plus the deterministic
signals already in hand. That keeps one round-trip and still makes the
observation a recorded thing rather than a hoped-for one. Whether that is
enough is part of this question.

---

## 33. `[RESEARCH]` The music repertoire cannot be broadened until a page-level source check is possible

**Status:** closed

**The defect this blocks is live today.** `data/catalog/yearN.json`'s
`subject_plans.art_music` names a different composer per year — **Mozart**
for Year 1, **Bach** for Year 4, **Beethoven** for Year 8 — while
`services/ai_service.py`'s `_TERM_COMPOSERS` holds only
`["Antonio Vivaldi"]`. Both strings are interpolated into the *same* subject
prompt (`catalog_note` and `composer_note`), so Bede is currently handed
"this year's composer is Bach" and "this quarter's composer is Antonio
Vivaldi" in one breath. Nothing reconciles them and no test catches it. The
`_term_rotation_index` grade-and-term rotation added for picture study is
also a no-op here, because a one-entry list makes every grade and term
resolve to index 0: one composer, three movements, for nine years.

**Why it is not simply fixed.** Closing it means catalogue entries for the
composers the year plans already name, and `docs/CONTENT_CONTRIBUTING.md`
§4's sourcing standard applies to every date, catalogue number,
instrumentation list and biographical sentence in them.

**What was attempted, and the honest result.** A research pass on
2026-09-29 covered 11 composers spanning Medieval to Romantic and 33
candidate works. **Every reference domain was blocked by this
environment's egress proxy** — britannica.com, imslp.org, musopen.org,
loc.gov, cpdl.org and the rest all returned `EGRESS_BLOCKED`, and direct
`curl` failed identically for every host including en.wikipedia.org. Search
was the only channel that worked, so the result is **search-verified, not
page-verified**: no page was opened end to end. That is one step weaker
than the fallback `docs/CONTENT_CONTRIBUTING.md` §3 records for
egress-blocked Wikipedia, and it is weakest on exactly the fields a parent
most reasonably trusts and a search summary most easily garbles — dates and
catalogue numbers. Fifteen specific items could not be verified at all.
Shipping it as sourced fact would breach the first non-negotiable rule
against fabricated certainty, so it was not shipped.

**The pass was still worth running**, and its findings should survive into
whatever closes this entry, because several correct a belief the content
would otherwise have repeated:

* **Palestrina did not save church music from the Council of Trent.** Trent
  never considered banning polyphony; the story first appears in print in
  1607, thirteen years after his death.
* **Grieg's "Morning Mood" is not a Norwegian sunrise.** Grieg's own title
  places it *in the desert* — Ibsen's scene is Morocco.
* **Dvořák's New World Largo: the funereal reading is the unreliable one.**
  The earliest contemporaneous account ties it to Hiawatha's wooing, and
  "Goin' Home" was made *from* Dvořák in 1922, not the reverse.
* **"Moonlight" (1832) and "The Harmonious Blacksmith" (1836) are both
  posthumous nicknames**, neither the composer's own.
* **Hildegard's canonisation was never formally completed** — Benedict XVI
  used equivalent canonisation in 2012. Both "canonised 2012" and
  "venerated for centuries" are true, and stating only one misleads.

**Two selection traps to carry forward.** "In the Hall of the Mountain
King" and "Åse's Death" sit in the same Op. 46 suite as "Morning Mood", so
the catalog must never offer that suite as a unit; and the Pastoral's
movements 3-5 run without a pause, so starting at the third runs into the
Thunderstorm with no gap.

**What closing this looks like.** Catalogue entries for at least the
composers the year plans already name, each date and catalogue number
checked against a page that was actually opened; a per-composer works floor
mirroring `MIN_WORKS_PER_ROTATION_ARTIST`; and a test asserting
`_TERM_COMPOSERS` and the year plans cannot disagree again. Selection also
needs a founder read regardless of sourcing —
`CurationVerdict.accepted` means "nothing mechanical is wrong", never "this
belongs in a child's year".

**A separate decision hides inside this one.** A public-domain
*composition* does not make a *recording* public domain, and no genuinely
free recording could be confirmed for any of the 33 works. One candidate
found on archive.org is a transfer of a 1981 commercial LP. So the
repository needs a rights field distinguishing the work's status from the
recording's, and Bede must keep pointing families at their own recording
rather than naming one it cannot vouch for.

**Blocker re-verified 2026-10-11, still current.** `en.wikipedia.org` and
`imslp.org` were both re-tested from this environment and both return 403 at
the egress proxy, so the page-level check this entry `needs:` is still
unreachable and the entry is not stale for want of someone trying. Recorded so
the next session does not spend the probe again; re-test only if the
environment's network policy is known to have changed.

**Decided (2026-12-04, reworded 2026-12-11).** The live defect is closed; the
selection is **not yet approved by the founder**, and "closed" here does not
mean it was. The fix is under entry 50's music enrichment exception. With
`en.wikipedia.org` allowed in the session's network, each composer's dates and
each work's catalogue number, date, movement and instrumentation were checked
against the opened Wikipedia page for that work and composer, three works for
each of the seven composers the year plans name besides Vivaldi (Mozart, Haydn,
Bach, Schubert, Chopin, Tchaikovsky, Beethoven). A second pass on 2026-12-11
checked the biographical and listening-note sentences the same way; a claim no
opened page confirmed was removed or worded down to what the page says. The
live defect is gone: `services/ai_service.py`'s `_YEAR_COMPOSERS` takes the
composer from the K-8 year plan, so the prompt names one composer, and grades
9-12 walk the same eight one per term. `tests/test_composer_study.py` holds the
map to the year plans (both directions) and to the catalog, with a floor of
three works per composer, and drives the real prompt builder; it was verified
by breaking the map and the call site. Nicknames are stated as given by others
where the page says so ("Surprise", "Moonlight", "Minute", "Air on the G
String"). The Pastoral entry is the first movement only, since movements three
to five run on without a pause.

**Still open, and not decided by this entry:** the founder's read of the
selection (`CurationVerdict.accepted` never replaces it), and a
recording-rights field (Bede still points families at their own recording).
Public-domain recording links are a separate piece of work.
---

## 34. `[COMMERCIAL]` A Guided Membership at a second household price point

**Status:** open · needs: a founder ruling on two delivery parameters — what
"up to 10 hours of reserved guide time" entitles (a seat in the cohort hours,
or guide time reserved for one household), and whether Pacific families get a
window of their own. The price, the cohort shape and the schedule are decided;
these two are not.

**Decided so far (2026-10-04).** A second household membership at
**$500/month**, above entry 10's $199 Family Membership, carrying a live
**cohort** hour with a remote homeschool guide. Windows are **8-9am and 4-5pm
America/Chicago, Monday to Friday** — ten staffed hours a week.

**This amends entry 10 without reopening entries 5 and 6, and the distinction
is the whole reason.** Entry 10 settled on "one membership for a household,
not a ladder of tiers", and superseded entry 1 specifically because a
three-tier ladder "implies feature gating (entries 5 and 6) that this model
does not need." A Guided Membership is a **service** tier, not a feature
tier: the software is byte-identical at both prices, the seat cap is the same
six children, and nothing in Bede is gated differently. What $500 buys is a
human being's time, delivered through a calendar, outside this codebase
entirely. So entries 5 and 6 stay *unnecessary* rather than becoming live
again — and that is a property to preserve, not a coincidence. **The moment a
price point gates a feature, those two entries reopen and this one has to say
so.**

**It requires no change to any licensing or entitlement code, and that is the
load-bearing finding.** `core/commercial_tiers.py`'s `CommercialTier`
(`family`/`coop`/`network`) describes the **shape of the buyer** — one
household, a co-op of households, a school network — never a price or a
service level. A guided household is still `family`. Concretely:

* No fourth `CommercialTier`. `test_exactly_three_canonical_commercial_tiers`
  keeps holding, and entry 29's warning is untouched — adding a member would
  be a **contract amendment** needing a companion change in
  `agnusdei-ai/locuto`, which a service add-on does not justify.
* No change to `core/licensing.py`'s `_VALID_TIERS`. A guided family gets the
  same signed `core` licence at `--seats 6` as any other, per
  `docs/SELLING_BEDE.md`.
* No change to `routers/pod.py`'s seat cap, since the entitlement is identical.
* Nothing prices anything in code. Licensing knows seats and term; it has
  never known a price, and must not learn one here.

**The published figures are the part that cannot be changed quietly.** Entry 9
reversed itself and prices **are** published: `demo/public/launch.html`
(deployed at `/bede/launch.html`), `site/faq/index.html`, and the pricing PDF
`docs/marketing/README.md` names. Two of those sit under the `site/`/`demo/`
carve-out, so publishing a second price point needs explicit sign-off rather
than the ordinary auto-merge — and until it lands, a page a prospective family
reads will name one membership while a second is being sold.

**The two open parameters, and why each matters more than it looks.**

*What ten hours entitles.* Two windows a day across five days is **exactly**
the ten hours quoted, which reads as "a reserved place in all of it" — the
guide staffs those hours whether one family attends or ten, and ten members at
$500 is roughly $116 per staffed guide-hour of revenue. Read instead as guide
time reserved for one household, the same $500 buys about 43 hours a month, or
**under $12 an hour** before overhead, margin, or the software — which is not a
business. The words "cohort" and "reserved" point opposite ways and the
readings differ by an order of magnitude, so this is written down rather than
assumed.

*Pacific.* 8-9am Chicago is **6-7am Pacific**, which is not a time a family
with children attends. The afternoon window is 2-3pm Pacific and works well.
So of the two windows only one serves the west coast today, and "flexible for
PST" needs either a third window or a shifted morning. Eastern needs nothing:
a scheduling page renders every invitee's own zone, so 8-9am Chicago simply
displays as 9-10am to a New York family and 5-6pm for the afternoon.

**Amended 2026-10-08 — the scheduler is TidyCal, not Calendly.** An earlier
draft of this entry named Calendly, because a stale 2023 free Calendly account
on a personal address was connected to the session that wrote it. The account
is not used and the tool is **TidyCal**. Two consequences, neither of which
changes the two open parameters above. First, TidyCal does support a group
booking type with a per-slot seat cap, so the seat-count question above maps
onto it directly rather than needing a workaround — but the sources are
third-party reviews that disagree on which tier carries it, TidyCal's own
documentation was not retrieved, and nothing was verified against the live
account, so confirm it there before relying on it. Second, there is no TidyCal
connector in this environment, so every setting here is set by hand in their UI
— unlike Calendly, whose availability rules an agent could have written through
its API. Notifications go to `bede@agnusdei.ai`.

**A guide meeting children is a separate precondition, not a parameter.**
Background checks, a written safeguarding policy for guides, parent consent
for adult contact, and a decision on session oversight all precede a first
session. `docs/CONSTITUTION.md` and this repository's COPPA posture both
assume Bede is the only tutor and that no adult has contact with the child;
that assumption ends with this membership. It is the one item here whose lead
time is not ours to compress.

**Related:** entry 1 (the superseded ladder), entry 5 and entry 6 (which this
deliberately does not reopen), entry 9 (prices are published), entry 10 (the
membership this sits above), entry 21 (provider/co-op administration),
entry 26 (monthly billing), entry 29 (no fourth commercial tier without a
contract amendment), `docs/SELLING_BEDE.md`.

---

## 35. `[COMMERCIAL]` The launch catalog goes self-serve: annual Family Membership and a free trial, everything else stays manual

**Status:** closed

**Decided (2026-10-09).** The first self-serve storefront — Stripe checkout,
automated issuance, automated delivery — sells exactly two things:

- **The Annual Family Membership, $2,149/year, up to six children** — entry
  10's annual shape, nothing added. A one-time perpetual license is **not**
  offered: it appears nowhere in the published pricing, and the entitlement
  contract (entry 25, v1.3.0) has words only for an annual prepaid term.
  Inventing a SKU the price list has never printed is its own pricing
  decision, not a byproduct of building checkout.
- **A free 30-day trial, no card** — self-serve, delivered immediately to
  an email, no payment step.

**Monthly, Co-op, and Network keep selling through the manual runbook**
(`docs/SELLING_BEDE.md`). This entry changes *how the annual Family
Membership is fulfilled*, not what is sold: entry 10's model is untouched,
and the published prices stay where they are (`demo/public/launch.html`,
`site/faq`).

**The entitlement mapping is explicit, per entry 28.** The configured
Stripe price ID maps — in the license server's configuration, never from
user input — to the signed license `{tier: "core", seats: 6}`. That is the
Family Membership → `core` mapping entry 28 requires to be explicit rather
than inferred from a name collision. The trial rides the **existing signed
`trial` tier** with a baked-in 30-day expiry — exactly entry 29's ruling
("a signed-license tier only … carrying no commercial meaning"); no fourth
commercial tier exists, and no contract amendment is needed. Both are
consistent with entry 30: `seats: 6` is a value issued into a signed
license at mint time (the carve-out entry 30 already names), not a numeric
cap embedded in code, and `max_activations` (default 2) is a new, separate
dimension — device activations, not children.

**Entry 26 stays open, untouched.** Nothing in the launch catalog puts
monthly billing through a checkout: monthly is not a Stripe price at
launch, so no checkout can mint an entitlement in a shape the contract
lacks words for. The question entry 26 actually asks — which of the
contract and the pricing moves if monthly ever goes self-serve — is owed
its own ruling regardless.

**The owner of the trade is the operator.** Self-serve means the signing
private key moves from an offline medium to the license server's Workers
Secret (`docs/LICENSE_SERVER_SETUP.md` documents the handover and the
rotation path), purchaser email and purchase records become PII the
operator holds (`docs/DATA_CLASSIFICATION.md`), and renewal/revocation
become server truth rather than baked-in expiry
(`docs/LICENSE_SERVER_DESIGN.md` §6.3). Those governance consequences are
part of this decision, not fallout from it.

**Related:** entry 10 (the pricing model), entry 25 and
[`BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md`](BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md)
(the vocabulary this maps into), entry 26 (monthly billing — untouched,
still open), entry 28 (the explicit mapping this performs), entry 29 (the
trial's shape), entry 30 (why `seats` is not a cap policy),
[`LICENSE_SERVER_SETUP.md`](LICENSE_SERVER_SETUP.md) (the runbook this
decision created), [`SELLING_BEDE.md`](SELLING_BEDE.md) (the runbook the
other tiers keep).

---

## 36. `[COMMERCIAL]` The trial is no-card, reminded once, and then the product stops

**Status:** closed

**Decided (2026-10-11).** The 30-day trial takes **no card**, carries no
coaching or guide time, sends **one reminder** inside the final week, and when
day 30 passes with no payment the product **ceases to tutor entirely**. Nothing
auto-charges, because there is nothing on file to charge.

**Amended by entry 70 (2026-12-21 Central time):** the owner ruled that the
trial will take a card at sign-up, last exactly 30 × 24 hours, send two
reminders, and convert to a paid membership unless the family cancels, with a
30-day money-back guarantee after the first charge. This supersedes the
no-card trial, its single reminder and "nothing auto-charges" below. None of
it is built; until it is, this entry describes the product as it runs.

**Most of this needed no code, which is why it was checked before any was
written.** A trial licence carries a signed, baked-in 30-day `expires`;
`core/licensing.py`'s `is_expired` is `expires < date.today()`; `main.py`'s
`_periodic_license_refresh` recomputes that verdict daily so it lands on an
instance nobody restarts; and `LicenseGate` then refuses every path except
`/auth/`, `/mfa/`, `/admin/license` and `/health`. That chain works with no
network at all — a self-hosted instance that never reaches the licence server
still stops on day 31.

**"Ceases to function" stops deliberately short of blocking sign-in**, and the
distinction is the whole design rather than a softening of it. A parent can
still log in and paste a key; everything that teaches a child is gone. Blocking
sign-in as well would make renewal impossible and put a family's own encrypted
data, on their own hardware, out of their reach — self-defeating commercially
and hostile besides.

**The one thing genuinely missing was the email.**
`homeschool-tutor/src/utils/licenseUrgency.ts` already warns in-app from day 23
(10% of term, floored at `MIN_NOTICE_DAYS` 7) and opens `LicenseSettings`
itself — but an in-app chip only fires if somebody opens the parent screen, and
a lapsing trial is exactly when nobody does. `license-server/src/reminders.ts`
plus a daily Cloudflare cron trigger closes it, with
`REMINDER_WINDOW_DAYS` set to 7 so the email and the chip appear together
rather than contradicting each other.

**A failed reminder can never extend a trial**, and that is structural rather
than promised: the expiry is inside the signed payload and nothing in the
reminder path can move it. `test_never_writes_to_the_licence_row` pins it. The
reminder is also not the only notice — `trialDeliveryEmail` already states the
end date at issuance and says plainly that nothing will auto-charge and the app
will ask for a key.

**Comparator evidence, and its class.** This rests on **vendor documentation
and practitioner writing**, not the peer-reviewed literature
`docs/PRICING_RESEARCH.md` carries, and it is recorded here rather than in a
research document for that reason: `tests/test_research_citations.py` requires
DOIs, and none of these sources has one. Stating the weaker class is the point.

* **Salesforce** (vendor documentation) puts trial orgs into a `HOLD` status
  where a user can still sign in but is routed to a purchase page, and keeps
  paid orgs' data 120 days in `LOCKED`. Bede's gated mode is that same shape,
  reached independently.
* **Microsoft 365** (vendor documentation) gives a free trial a 30-day grace
  status in most regions before deletion, and keeps an ended paid subscription
  in a limited-function account for 90 days so data can be exported.
* **Practitioner writing** (a product glossary; a proposal in a public issue
  tracker) describes an immediate hard cutoff as maximising urgency while
  harming users mid-workflow, and read-only access as preserving their work.
  Both are blog-class sources and are weighted accordingly.
* **Contract-focused sources** recommend a defined 30-to-90-day export window
  after termination.

**Where Bede's position is genuinely different, and better.** Every comparator
above is wrestling with *vendor-side data deletion*, because the customer's data
sits on the vendor's servers. Bede's does not: the instance runs in the family's
house and the data is AES-256-GCM encrypted at rest on their own hardware. There
is no deletion clock to design, no export window to promise, and nothing for us
to hold hostage. The reminder email says so in as many words.

**No negative-option exposure, and that followed from the no-card choice rather
than being engineered.** The FTC's 2024 click-to-cancel amendments were vacated
by the Eighth Circuit in July 2025, leaving the narrow 1973 Negative Option Rule
in force; an advance notice of proposed rulemaking followed in March 2026, and
enforcement continues under FTC Act §5 and ROSCA. All of that governs *charging
without clear consent*. A trial that takes no card and charges nobody is outside
it by construction. **A card-up-front auto-converting trial would be the shape
that attracts it**, which is a cost that was not obvious before looking.

**What this entry deliberately did not build.**
`stripe.checkout.sessions.create` gains no `trial_period_days`: that is the
card-up-front shape this ruling rejected. `POST /v1/trial` keeps its no-card
design. No after-expiry email is sent — one reminder was what was asked for,
and inventing a second notice would be an unruled policy becoming a fact.

**What remains, and it is copy rather than code.**
`site/index.html` and `site/faq/index.html` describe the learner's guarantee as
refunding "the annual cost in full, coaching included," and add that the
coaching "is not carved out." A no-card trial has no cost to refund, and this
ruling puts the guide outside the trial, so both pages now contradict the
product on two counts. They are under the `site/` carve-out and need explicit
sign-off, so they are stated here rather than quietly changed.

**Amended (2026-10-12, owner ruling).** The term was cut to **7 days**, and the
trial became one that converts to a subscription on a card, collected only after
a pre-card notice and an explicit recurring authorization
(`license-server/src/conversion.ts`). This amendment is recorded late: it was
carried into the code and `docs/PAYMENTS_AND_CANCELLATION.md` but never written
here, so this entry went on saying 30 days while the product said 7.

**Amended (2026-10-26, owner ruling). The term is 30 days again**, because 7
days is too short to verify a learning outcome. The conversion design from the
2026-10-12 amendment is unchanged. `TRIAL_DAYS` is 30 in
`license-server/src/license/issue.ts`. The one notice now goes out a week before
each key's own expiry (day 23 of 30, the same day the in-app warning appears),
never earlier than day 2, computed per key so a 7-day key issued in the
intervening two weeks still gets its notice on day 2. Signed keys keep their own
term; nothing extends or shortens one already issued.

**Related:** entry 10 (the membership), entry 29 (no commercial trial tier —
the signed `trial` tier carries no commercial meaning and still does not),
entry 34 (the Guided Membership, which is where guide time lives),
entry 35 (the launch catalog),
[`LICENSE_SERVER_SETUP.md`](LICENSE_SERVER_SETUP.md).

---

## 37. `[COMMERCIAL]` A Community tier: limited self-help access, and no contact capability

**Status:** open · needs: two things, both of which are somebody's to say rather
than something to work out — the **list of resources** Community may read, and a
`contract_version` agreed with `agnusdei-ai/locuto` that has a word for this
tier. Nothing is being waited on to *learn*; what is missing is a decision.

**Ruled (2026-10-11, owner directive).** There is a **Community** tier. It is
limited-access and self-help: a Community user may read the community-only
portal resources meant for self-directed research and viewing. Until a paid
plan is selected it carries **no contact or communication capability of any
kind** — no contact form, no messaging, no interactive support, no agent
conversation. The boundary is **enforced in access control, not by hiding
interface elements**, so a direct request to an endpoint must be refused and not
merely unlinked. Community navigation stays focused on the permitted resources,
and nothing may imply it includes coaching, personal assistance, or interactive
support.

**Nothing in either repository represents this tier today, and that is the
honest state rather than an omission to fill in.** `core/commercial_tiers.py`'s
`CommercialTier` is `family`/`coop`/`network`, "exactly three, closed by
construction", with `from_wire` the only way in. That module's own docstring
already answers the general case of adding a fourth member, in the sentence it
wrote about a commercial trial: **"minting a fourth `CommercialTier` member
would be a contract amendment rather than an implementation detail."** The same
sentence governs `community`. So the tier cannot be added here first and
reconciled later — the layer is deliberately built to make that impossible, and
entry 28 forbids reaching the same place by mapping a name collision.

**What the tier is measured against is itself undefined.** "Community-only
portal resources" names the Family Portal surface entry 27 records as *sold and
undefined* — "neither repository defines what surface it is, what a person does
on it, who builds it, or how it is delivered." An access boundary needs a
resource list on the far side of it; there is no list, no `site/community/`,
and no portal. Writing one by inference is how an unruled scope becomes a fact
nobody decided.

**Deliberately not built, for a reason this repository has paid for three
times.** A `community` enum member, a `can_contact` predicate, or a guard on a
contact endpoint would each be code nothing invokes: there is no Community
identity to carry, no resource to admit, and no contact endpoint to refuse.
That is exactly the `bayesian_update`-unpassed-`params` shape the standing
"Test The Function AND Its Invocation" workflow was written after, and building
it now would be work thrown away the moment the resource list arrives and
contradicts the guess. The enforcement obligation above is recorded so that
whoever implements it implements it in authorization, and not so that a
placeholder ships ahead of the decision.

**What this does not decide.** The Community price or whether it is free; which
resources are permitted; whether Community is an identity the licence payload
carries at all, or an unlicensed state of the portal; and anything about
Community during a trial — **the trial carries no contact entitlement inferred
from this entry or from any paid plan's**, per the directive's own instruction
to resolve that separately.

**One existing endpoint the boundary will have to be decided against, named
now rather than discovered later.** The directive requires that Community
reach no contact capability "including through direct endpoint requests", and
`POST /feedback` already is one: `routers/feedback.py` guards it with
`require_auth`, which admits **every** authenticated role including
`demo_code` — an anonymous public demo visitor — and it routes free text to
the operator's inbox over Resend. By any plain reading that is a contact form.

**It is deliberately left alone, and tightening it would be the wrong move
twice over.** A demo visitor is not a Community user, because Community does
not exist yet, so applying this entry's rule to that role would be inventing
the scope this entry says is unruled. And that endpoint carries work that is
running today: `docs/BETA_SURVEY.md`'s three channels all post under
`beta_survey`, the demo's own `plans` lead capture routes to `SALES_EMAIL`,
and `BetaIntakeModal.tsx` posts the first-pod `onboarding` intake. Restricting
it to satisfy a tier that does not exist would break the beta instrument.

So the question to answer when Community lands is specific: **does a Community
user get `POST /feedback`, and if so under which categories?** A plausible
split — product feedback yes, anything that functions as contact no — is not
written down here, because a guess recorded in the register reads afterwards
as a decision.

**Related:** entry 10 (the published memberships), entry 25 and
[`BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md`](BEDE_LOCUTO_ENTITLEMENT_CONTRACT.md)
(the vocabulary a fourth tier amends), entry 27 (the portal this tier reads),
entry 28 (why no name collision may stand in for a mapping), entry 29 (no
commercial trial), entry 36 (the trial, untouched), entry 38 (how contact is
delivered to the plans that have it).

---

## 38. `[PRODUCT]` Help is self-service, and contact is agent-mediated rather than an onboarding call

**Status:** open · needs: founder sign-off on the replacement `site/` copy
prepared under this entry, and a ruling on what the contact agent may say about
escalation. The model below is **ruled**; those two are not.

**Ruled (2026-10-11, owner directive).** The product is **self-service**. Plan
selection, onboarding, resource discovery, account management and the available
support flows are designed to minimise friction and to avoid requiring manual
staff intervention, and **a separate manual-contact workflow is not the default
route for a customer to get help**. Contact and communication are
**agent-mediated**: for a user holding the required paid-plan entitlement, the
agent is the primary entry point, and the experience is contextual. The
agent-contact experience is **not available to a Community user before they
select a paid plan**, and Community's self-help browsing **must not silently
become an interactive agent conversation**.

**Nothing may be invented about human escalation, response times, channels, or
support availability.** Those are a separate explicit decision, and this entry
does not make it. That restraint is the reason this entry is `open` rather than
closed: a contact agent needs to know what it may promise, and today the honest
answer is nothing.

**The live conflict is published copy, and it is larger than a wording fix.**
`site/index.html` (lines 397-440) publishes a **three-tier ladder** —
Concierge, Guided, Metered — at "Custom annual quote", "Custom annual quote"
and "$15 / diagnostic test", and closes with: *"None of this is a self-checkout
price list. Every tier still starts with the same onboarding call, so we can
tell you honestly which one fits your family before you commit to anything."*
Read against this ruling and against the register, that section contradicts the
product on five counts at once:

1. **It makes a manual onboarding call the mandatory route to every plan** —
   the precise shape this ruling removes, restated as a feature.
2. **It is a tier ladder**, which entry 10 abolished when it superseded entry 1
   ("one membership for a household, not a ladder of tiers"), specifically
   because a ladder implies the feature gating entries 5 and 6 describe and
   entry 10's model does not need.
3. **It names none of the memberships actually sold.** Entry 10 publishes
   Family, Co-op and Network; `launch.html` prices them. Concierge, Guided and
   Metered appear in no catalog, no entitlement row and no licence payload.
4. **It publishes coaching promises** — "a standing coaching relationship with
   the same specialist", "a standing weekly community check-in", "without 1:1
   coaching" as a differentiator — which are promises about communication
   channels and availability of exactly the kind this ruling says must not be
   invented. "Community check-in" additionally attaches the word *community* to
   a human check-in, which entry 37 forbids implying.
5. **It prices the metered tier concretely at $15 per diagnostic**, which entry
   10 removed from the launch and whose cancellation that entry lists under
   "Not decided here" — so a figure is published for a tier whose existence is
   unruled.

Two smaller instances of the same conflict: `site/index.html`'s
`#request-a-call` form and `mailto:sales@agnusdei.ai`, and
`license-server/src/routes/storefront.ts`'s duplicate-trial message, which
tells a visitor to "Write to sales@agnusdei.ai to have its key re-sent" — a
manual route where the operator API already has `POST /operator/licenses/:id/resend`.

**Prepared, not merged.** These paths are under the `site/`,`demo/` carve-out,
so replacement copy is prepared for review and the directive is explicitly not
read as approval of unreviewed wording. The copy cannot simply be deleted
either: entry 34's Guided Membership is `open` on two delivery parameters, so
what replaces "Guided" on the home page depends on a ruling that has not
landed, and entry 9's reasoning still holds for Network Partnership
specifically — that one is genuinely a conversation and is published as
"custom".

**2026-10-19: the home-page section is replaced, pending sign-off.** The
ladder is gone. In its place is a membership chooser offering exactly what
entries 10 and 35 sell, at the published figures. The annual membership
links to the License Server's Stripe checkout, the trial to its no-card
form, and the Co-op Membership and the school pilot remain conversations,
as entry 9 allows. It publishes no coaching, guide time or response-time
promise, and nothing about the Guided Membership (entry 34) or Community
(entry 37). `homeschool-api/tests/test_site_offer.py` pins its figures to
their sources. Two parts of this entry stay open after it: the
`#request-a-call` form, which the co-op button still points to, and the
contact-agent ruling below.

**2026-10-21: the chooser is itself retired.** The owner made the public
offer inquiry-only (#666, #675): every plan goes to `/inquire/` as an email
inquiry and no published page links to checkout. That supersedes this
entry's point about the `#request-a-call` form; it is recorded here as what
the site now does, not as a ruling on this entry's self-service model, which
the owner has not restated. The chooser's guards now run against a frozen fixture
(`tests/fixtures/marketing-before-inquiry/`). The contact-agent ruling below
is still open.

**No contact agent exists, and building one is not a copy change.** The only
model surfaces in this repository are the child-facing tutor and the
parent-authenticated sandbox; `services/mcp_client.py` is confined to the
sandbox by three independent mechanisms precisely so that outside content
cannot reach a non-authenticated reader. A contact agent reachable by a
prospective customer is a new surface with its own threat model — an
unauthenticated conversational endpoint carries the denial-of-wallet exposure
`core/demo_code_session.py`'s message quota was written for, and the
attacker-authored-text exposure the sandbox confinement was written for.
Neither is a reason not to build it; both are reasons it is its own scoped
change with its own review, after the entitlement that gates it exists
(entry 37).

**Related:** entry 9 (why prices are published, and the one tier that stays a
conversation), entry 10 (the memberships actually sold), entry 26 (monthly),
entry 34 (the Guided Membership's open delivery parameters), entry 35 (what
goes self-serve), entry 36 (the trial's own copy conflict, still open),
entry 37 (the tier this gates contact against).

---

## 39. `[PRODUCT]` The Practice Coach: what it may do with a photographed quiz

**Status:** closed

**Decided (2026-10-25, owner approved "as recommended").** Bede may read a
graded worksheet a parent photographs, diagnose the pattern behind each miss,
and draft practice the parent approves. Six rulings shape it, each carried
into code in `docs/PRACTICE_COACH.md`'s first build:

1. **Where photos are read.** On the household's local model when one is
   configured, never falling back. Otherwise on the household's configured
   cloud provider **only with the parent's consent for that upload**, named
   before anything is sent.
2. **Golden fixtures are hand-typed, never real photos.** A golden quiz is a
   real child's handwriting on a school's worksheet, and this repository is
   public. The reading is checked against the real photos by hand
   (`homeschool-api/scripts/practice_golden_eval.py`).
3. **Drills are parent-approved and parent-started.** The existing "never a
   drill" rules for in-lesson phonics and language check-ins are unchanged;
   a Practice Coach drill is a separate thing a parent chose.
4. **Days practised, never streaks.** A streak that resets to zero tells a
   child they failed whenever the family travels. Speed is never rewarded.
5. **Pattern history describes the work, never the child.** "Format not met
   on 2 of 3 assessments", not "skips instructions". The count shown is the
   teacher's marks; Bede keeps no grade of its own.
6. **Not on the public demo.** Every route is parent-only.

**Related:** entry 20 (which model reads the photos is the household's own
provider choice, not this feature's).

**Amended (2026-11-03, owner direction).**

- **Bede may now draft quizzes and exams**, not only diagnose a graded quiz.
  This covers any taught subject, K-8 (grades 9-12 later), from a quick
  check to a final exam, up to 50 questions, learning from an uploaded quiz,
  a previous or prep exam, or a topic.
- **Answer keys:** math answers are recomputed in code, every other answer
  is marked for the adult to check, and nothing reaches a student until the
  adult approves. The owner left the answer-key choice to the recommended
  default.
- **Faith subjects are never quizzed or scored.**
- **Teachers have the same capability** (owner direction, 2026-11-03), on
  the school's own local model only, since a teacher's upload can hold
  students' work.
- **Non-math answers are cross-checked** by an independent second answer
  before the adult sees them.
- **Ruling 6 is superseded.** Practice Coach is on the public demo, with
  nothing stored. Its demo routes had shipped in #773 before this was
  written down.

**Amended (2026-11-04, owner direction).**

- **A quiz drafted from typed text only may use the cloud provider without
  the photo switch.** The photo switch exists because image terms have not
  been checked; a typed topic is the same kind of text tutoring already
  sends. It still needs the parent's tick naming the provider, and it is
  pinned to that provider with no failover. Photos are unchanged: off on the
  demo until the image terms are checked. Teachers stay local-only.
- **The parent picks a school subject**, not a pack. A reading and language
  arts pack was added; it never marks a question that asks for judgement.

**Amended (2026-11-04, later the same day, owner ruling).**

- **Photo reading on the cloud provider is on by default**, in the demo and
  the product, superseding the line above that kept photos off on the demo.
  Each upload still needs the parent's tick naming the provider, pinned to
  that one provider. The screen and the Privacy Notice say which provider
  receives the images and its retention terms (OpenAI: up to 30 days for
  abuse monitoring, not used for training), and never promise that nothing
  is kept anywhere. A deployment can still switch it off.
- **No zero-retention prerequisite, and a first name is not a blocker.** An
  incidental first name on a worksheet does not trigger a block, mandatory
  redaction or a release gate. Cropping is suggested for a full name or a
  student number, never required. Only the re-encoded images go: no learner
  id, roster detail or file metadata.
- **More phone formats.** WebP, AVIF and multi-picture JPEG are read. HEIC
  stays refused until a patched decoder ships and the check is never
  bypassed; the message says "Use JPEG, PNG, or PDF", iPhones send a JPEG
  copy, HEIC is out of the Mac pilot's acceptance scope, and a refused HEIC
  never blocks the supported formats.
- **PDF pages are rendered, not taken apart.** No assumption about how many
  images a page holds: each page is drawn with pdfium inside the existing
  size, page-count, memory and time limits, and the rendered page is what is
  validated. A real three-layer scanner PDF is the regression pattern; a
  generated copy of its structure is the committed fixture, and the real scan
  stays out of the public repository (owner direction).

**Amendment 2026-11-05 (owner ruling): no page limit.** The six-page cap is
removed in the demo and the app, for practice from a quiz and for drafting a
quiz. Bede reads any number of pages six at a time, one model call per group,
and joins the groups into one worksheet. Memory stays bounded: every file is
checked first, then pages are rebuilt one group at a time and released before
the next, and the browser sends a long upload in parts that each fit the
request ceiling. What remains are size limits, not page limits: up to 1 GB
for a whole upload (owner ruling, same day), 25 MB a file and 30 MB a
request. One file stays bounded because the server must hold it to render
it, and the demo server has 512 MB. On the public demo each group is one model call and
counts as one message against the visitor's allowance, which is what bounds
an anonymous visitor's spend.

**Amended (2026-11-05, owner-approved feature).**

- **Teachers may use their own quiz with a reviewable answer key**, and
  score a student's completed work against it: write or upload the quiz,
  approve the key, print it, upload one student's work, review Bede's
  proposed readings and scores, then approve or correct each result.
- **Where each answer came from is shown**, and only an answer the teacher
  typed counts as approved. An answer read from the page or suggested by
  Bede, and any uncertain reading, waits for the teacher's **Looks right**.
- **Scoring is deterministic where it can be.** Answers are compared with the
  approved key in code. Only a written response with a rubric gets a
  model-proposed score, always for the teacher's review. Nothing counts until
  the teacher settles it; Bede never finalises a score.
- **The reader of a student's work never sees the key.**
- **Local model only**, per the standing teacher ruling above, with a tick
  for each upload. **Nothing is stored**: the teacher keeps a quiz as a file,
  and results are review and print only. Recording quiz results in a
  learner's record would need a new evidence type and its own decision; it
  is not part of this amendment.
- **Amended 2026-11-14 (owner direction): a confirmed result may be saved to
  a student.** After the teacher confirms, the result is saved against the
  roster learner the teacher selects (UUID, campus mode, existing grant and
  school authorization), unassigned until then. Confirmed results appear in
  the learner's quiz history and, where a question maps to a supported skill
  (mathematics), in a mastery estimate with per-question provenance,
  computed on read and not stored. A retry counts once; a correction
  supersedes the earlier result. Results are kept apart from the canonical
  assessment and any gradebook or export. The existing school notice §4(b)
  covers the storage; no new consent is required, and these rulings do not
  by themselves authorize real learner data. Built in
  `services/teacher_quiz_records.py`; see `docs/PRACTICE_COACH.md`.

---

## v1.0 owner ruling reconciliation — 2026-11-01 (amendments, not new decision IDs)

This is the owner's effective v1.0 ruling. It updates the **policy** of the existing entries below without erasing their prior dated decisions or asserting that implementation has shipped. The existing numbered entries remain the historical decision IDs; their historical `Status` lines are preserved. In this section `adopted` means owner policy settled, **not code verified**. The v1.0 release ledger and test evidence remain in [issue #599](https://github.com/agnusdei-ai/bede/issues/599).

| Decision ID | Subject and owner source | Policy status / v1.0 disposition | Acceptance criteria / linked work | Implementation evidence / residual risk / superseded history / closeout |
| --- | --- | --- | --- | --- |
| 29, 35, 36 | **Trial** — **30 days** (owner ruling 2026-10-26, reconfirmed 2026-11-04; the 2026-11-01 directive's "seven days, intended 168 elapsed hours" is withdrawn), guide excluded; disclosed recurring terms, card provision only after required 24-hour pre-card notice, separate explicit recurring-payment authorization; cancellation prevents conversion and scheduled first charge without truncating or extending original trial. | **adopted / release-blocking for enabled conversion; otherwise excluded_and_disabled** | Verify the 30-day term, notice chronology, consent and cancellation via server-side tests; disable conversion and billing routes until qualified. [#599](https://github.com/agnusdei-ai/bede/issues/599). | **Not verified.** The term stays 30 days. Supersedes only the prior no-card/no-autocharge behavior of entries 35–36 for future v1.0 trial/conversion, **without treating the old implementation as updated**. Entry 29's distinction between signed trial and commercial entitlement remains. Decision policy settled; implementation remains open. |
| 10, 26, 35, 69 | **Pricing and checkout** — yearly only (entry 69: $1,999 a year for the first 100 families while they renew, $2,599 a year after, no monthly offer); never invent prices, currency, Stripe IDs. | **adopted / deferred** for operational checkout until configuration and entitlement contract validated | No purchase activation without verified price and cadence configuration; no checkout availability claim when disabled. [#599](https://github.com/agnusdei-ai/bede/issues/599). | Existing catalog and earlier annual-only self-serve entry 35 retained as history; entry 26 is closed by entry 69, so no monthly contract is needed. No billing qualification evidenced. |
| 35, 36, 37, 38 | **Cancellation and post-expiry** — self-service cancellation, no required agent interaction; distinguish receipt from verified cancellation; refunds and Community eligibility remain unruled. | **adopted** cancellation / **excluded_and_disabled** unqualified paid conversion and Community behavior | Verify direct cancellation authorization, cancellation effect and trial expiry preservation before enabling billing. | No verified integration evidence; do not infer refunds, grace period, or Community access. Old no-card/no-conversion rule superseded only in policy. |
| 20, 39 | **Child data and Practice Coach** — child-level learning content stays local. Only explicitly disclosed first-party installation inventory may reach owner console; remote ages only age-band counts, no individual ages, DOB, learner identifiers or learning content; restrict to specifically authorized personnel; linked inventory is not anonymous. | **adopted / release-blocking for any enabled conflicting external content path** | Trace model, upload, telemetry, logs and background jobs; deny external child-content transmission. [#753](https://github.com/agnusdei-ai/bede/pull/753), [#763](https://github.com/agnusdei-ai/bede/issues/763), [#599](https://github.com/agnusdei-ai/bede/issues/599). | Entry 39 previously allowed parent-consented cloud upload; **that option is superseded for v1.0** by local-only child-content policy. Coach may default ON only where verified local processing works; otherwise disable affected route at API and UI. Unverified. |
| 27, 39 | **Adult authority** — notice acknowledgement is not parental verification; attestation is not authorization; school representatives require documented delegation; campus key/email domain insufficient; preserve review, withdrawal, deletion and recovery. | **adopted / release-blocking for learner-data activation** | Integrate [#752](https://github.com/agnusdei-ai/bede/pull/752) and [#760](https://github.com/agnusdei-ai/bede/pull/760); test denial before persistence, direct requests, withdrawal and notice changes. | PR-head tests are not integrated proof; school authorization and real learner activation remain separate. |
| 39 | **Practice Coach** — default ON only for implemented, authorized and verified-safe local capabilities; no bypass from installer flag. | **adopted / included only if verified; otherwise excluded_and_disabled** | [#763](https://github.com/agnusdei-ai/bede/issues/763) installer control, [#753](https://github.com/agnusdei-ai/bede/pull/753) uploads, backend denial tests. | #763 is an issue, not an implemented PR. Prior entry 39's cloud-provider option superseded for v1.0. |
| 32, 39 | **Curriculum Intelligence and instruction** — curriculum OFF by default; enable only approved and operational sources, no complete-year or unsupported coverage claims; Advisors excluded unless separately approved. | **adopted / excluded_and_disabled until qualified** | [#685](https://github.com/agnusdei-ai/bede/issues/685), [#763](https://github.com/agnusdei-ai/bede/issues/763); source-rights/citation and backend flag tests. | #741/#742 merged but not proof of live curriculum activation; no invented content. |
| 31 | **Packaging and provenance** — Mac-first; distinguish native installer from Docker-free runtime; no unqualified Windows/Linux/mobile availability; data-preserving upgrade/uninstall; verified signed artifact identity. | **adopted / release-blocking for Mac distribution** | [#757](https://github.com/agnusdei-ai/bede/pull/757), [#599](https://github.com/agnusdei-ai/bede/issues/599): physical Mac install/recovery, signing/notarization, checksum and source SHA. | Unqualified platforms deferred; Mac artifact not yet qualified. |
| 37 | **Community post-expiry eligibility** — no adopted eligibility rule or refund window; no assumed grace or offline check-in interval. | **unresolved / excluded_and_disabled** | Follow existing entry 37 when actual resource list and contract are decided; do not expose unqualified Community endpoints. | Prior entry 37 remains open; not closed by this directive. |

**Additional recommendations expressly NOT adopted:** first-period-only advance billing (versus first-and-last-month); no renewal grace; any specific refund rule; automatic or denied Community eligibility; specific offline check-in or escalation periods; specific retention/backup-expiry durations; any unreviewed parental-verification method. These remain `recommendation_not_adopted`, not hidden defaults.

**Closeout rule:** policy questions settled above are not implementation completions. Preserve the original numbered entries and linked issues. Do not close implementation/security/content issues without integrated SHA, tests, evidence or proven exclusion. The exact Mac artifact and any production deployment/public distribution require separate target-specific approval.

---

## 40. `[PRODUCT]` K-2 practice: the choices the specification leaves open

**Status:** open · needs: owner rulings on (d) to (f) and (h)

**Decided (2026-11-16, owner), for (a) and (b):**

- **(a)** The default is the third choice: **Bede may also choose from today's subjects.** Three limits come with it. Bede picks only from subjects already in that child's parent-set routine for today, and only from authored catalog content; it never invents a topic, word or item. The parent sees each offer (the server-written card in the conversation) and can switch it off with one tap per child. Practice sets made from uploaded quizzes still need the parent's approval before a child sees them. "Only practice sets I approved" never lets Bede choose on its own.
- **(b)** A Your turn answer right on the first try, unaided, counts at **0.5** (`QUIZ_EVIDENCE_WEIGHT`); right on the second try, after the move is shown again, at **0.25**; an item that ended with the answer shown, or was left, counts **0** and writes no ledger row. These are product defaults the owner chose, not research-backed values. Practice answers move the estimate by their weight alone, without the early-evidence boost Bede's in-lesson check-ins get, by owner ruling 2026-11-16: from a fresh start one right first try takes a domain from 0.5 to 0.75, a second to 0.875 (secure), and one right second try to 0.625. Only right answers count, so guessing can still raise the estimate, but from a fresh record, no single practice answer can make a skill secure; two right first tries can. Step 1 applies them to the phonics estimate (`services/diagnostic/phonics.py`'s `process_evidence`, which gained a `weight` argument).
- **Early-evidence window (owner ruling 2026-11-16, a product default).** Practice answers do not count toward it: a practice observation still moves the estimate by its weight (0.5 / 0.25, no boost) but does not advance `evidence_count`, the count that shrinks the early boost for Bede's own in-lesson check-ins and decides whether the parent's summary says "still getting to know your learner". So a check-in after any number of practice answers gets the full early boost it would have had with no practice, and the summary stays "calibrating" until enough check-ins exist, which is the honest reading of a picture built mostly from taps (`process_evidence(..., count_toward_calibration=False)`, passed only by the practice route).
- **Replays (owner ruling 2026-11-16, a product default).** One recorded round per area per sign-in, at most three recorded answers in it. A round counts once its first answer is recorded, never when it is served, so opening a round and leaving, a lost response and "Try again", or a round that needs sound the device cannot give leaves the round unused, and two rounds answered at once record only one. After the first round "Another one" still works and records nothing (no ledger row, no observation). Enforced on the server, keyed by learner, area and a digest of the sign-in's own token claims, so a page reload or a fresh lesson id does not reset it and a new sign-in does; held in memory, so a server restart forgets it. The parent's Progress page says the extra rounds were practice only, for a K-2 child whose practice is not off, and its calibrating line names practice answers apart from Bede's lesson check-ins. The child's screen shows nothing different.

**Limitations of the record (product defaults, no research behind any number here).** A child tapping at random still ends up "correct" within two tries this often:

| Choices | Repeats possible | No repeats |
| --- | --- | --- |
| 3 | 56% | 67% |
| 4 | 44% | 50% |

In Bede as built, a wrongly tapped choice stays tappable on the second try (the screen re-enables every choice and the server accepts the same choice again as the second miss), so the "repeats possible" column is what the code does; the owner treats "no repeats" as the realistic case either way. Kindergarten and grade 1 get three choices, grade 2 four. The one-recorded-round cap bounds this to three recorded answers per area per sign-in, and the record only picks the next practice domain, never a placement or a label.

Built in step 1 of [`K2_PRACTICE.md`](K2_PRACTICE.md) §9. (d) to (f) and (h) stay open below.

**The research behind (b) and (h).** [`K2_PRACTICE_RESEARCH.md`](K2_PRACTICE_RESEARCH.md) records the published work these defaults are consistent with, the one place they depart from it (only right answers count, where knowledge tracing models guessing), and recomputes the random-tap table above from the weights. It does not make any number here sourced: every weight stays a product default. The editorial-notice check for its six papers has not been done, so that document cannot be used to close (h) until the check's result is recorded there.

**Applied to math in step 3 (2026-11-16, owner brief).** The same weights and the same three rulings above (no early-evidence boost, outside the early-evidence window, one recorded round per area per sign-in) apply to the practical-math round: a right first try is an observation for the topic's existing K-2 skill at `confidence` 0.5 through `services/diagnostic`'s `process_evidence`, a right second try at 0.25, an answer shown nothing. That function gained the two keyword-only flags phonics' has, passed only by the practice route, so Bede's own check-ins and marked quizzes behave exactly as before. Step 3 was built before step 2 because step 2, handwriting, waits on (c). The random-tap table above applies to the number and compare questions (three choices for kindergarten and grade 1, four for grade 2); a building question offers every count the frame holds, so a random answer is right far less often. `oa.fact_fluency_20` is not recorded, since a round is untimed and fluency is recall speed.

**Building questions record counting only (owner ruling 2026-11-16, a product default).** A right Your turn answer to a question where the child puts counters on a ten-frame (count_build, add_build, subtract_build, bond_build, or any building question) is evidence for `cc.count_objects_20` alone, at the same weights and with the same no-boost and outside-the-window flags. It never updates the addition, subtraction, comparison or number-bond estimate the question was framed in, because the frame does the arithmetic for anyone who counts the boxes. A question where the child picks the answer still records the topic's own skill. Watch and Together record nothing, an answer that was shown records nothing, a retried answer records once, and with `RETAIN_MASTERY_PROFILES` off only the ledger row is written, naming counting. Built in #857 (`practical_math.recorded_skill`).

[`K2_PRACTICE.md`](K2_PRACTICE.md) specifies short Watch, Together, Your turn
practice for kindergarten to grade 2: phonics, handwriting, practical math,
spelling and copying a sentence first, then memory work. Map reading, from the
same design, shipped in #830. The specification cannot settle these, and each
changes what gets built. Items (a), (b), (c) and (g) are decided; (d) to (f)
and (h) remain open:

- **(a) The per-child setting's default.** *Decided above.*
- **(b) How much a Your turn answer counts toward the phonics and math estimates.** *Decided above.*
- **(c) The handwriting style.** **Decided (2026-11-29, owner):** the family picks the style per child in Parent Setup, so Bede never teaches a different letter form from the one used at home, and the **default is pre-cursive** (an italic-style print that leads into cursive). Ball-and-stick and continuous-stroke print are the other choices. Each style is its own stroke data, so pre-cursive is built first and the others follow. The recommendation had been ball-and-stick as the default; the owner chose pre-cursive. **Built** in step 2 of [`K2_PRACTICE.md`](K2_PRACTICE.md) (Letter Time), with all three styles: `SessionConfig.handwriting_script`, a per-child picker in Parent Setup for K-2 students, and stroke data per style in `services/k2_practice/handwriting_strokes.json`, drawn for this repository. The round never checks or scores the writing and records only that it was finished.
- **(d) How word lists are approved.** Each list, or a pattern once. *Recommended:* approve a list when it comes from the parent or a quiz; approve a pattern once for the built-in bank.
- **(e) A measured K-2 spelling skill.** *Recommended:* the work ledger only for now, and a K-2 spelling skill later as its own reviewed change, since a skill id is permanent once stored. **Built 2026-12-08 as that reviewed change**, for the learning-evidence coverage work the owner unfroze that day: `literacy`/`k2_spelling` (grades 1 and 2 only; kindergarten records no spelling), fed by Sound Time's new spelling step (letter tiles, the weights in (b), the replay ruling, no step without a voice), by Bede's lesson check-in, and by marked K-2 spelling quizzes. It is recorded by the code-checked spelling step and by marked quizzes, so it records by default. The id chosen is `literacy`/`k2_spelling`. See `docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md` §13.8. The id is permanent once stored, so the owner's review of that pull request is this ruling's record; until it merges, (e) stays open. The spelling step is not in the public demo (amendment to (g) below: it joins when the owner signs off a demo change). **Amendment 2026-12-10 (owner requirement: "It needs to be included at the appropriate level for grades 1-8. With phonics beginning early at K, I approve the sounding with phonics but an early spelling foundation is key there as well for 5 yr olds."):** kindergarten spells too. The same id, `literacy`/`k2_spelling`, is now recorded for grades K, 1 and 2 (no second id: kindergarten's sound-to-letter encoding is the first step of the line whose next step is spelling a short word, a child who moves up keeps one row, and an id is permanent once stored). Kindergarten's Sound Time spelling step is code-checked and tap-only, asks one of four kinds per lesson (the letter for a sound, the letter a pictured word starts or ends with, sound boxes), uses only letters and sounds the phonics domains already teach, and is never conventional spelling or a score; grade 2's words widened to the common long-vowel patterns. Spelling at 3-8 stays Bede's lesson check-in (each grade with its own level line) and marked quizzes, with no round of its own; 9-12 is intentionally not assessed (owner decision 2026-12-08, unchanged). `scripts/evidence_coverage.py` reports it per grade.
- **(f) Poems in memory work.** Record a ledger row, or nothing. Devotional text records nothing either way. *Recommended:* a ledger row that a poem was practised, never whether it was said right.
- **(g) The public demo.** **Decided (2026-11-17, owner):** include the already-built Number Time activity for counting, comparison, addition, subtraction and number bonds, entered through a direct demo action. Visitors may select among those authored topics; the server resolves level from the live demo session's validated K-2 grade. Attempts stay temporary and return `recorded=false`; demo math does not read or write household configuration, keys, ledger or mastery, demo progress/activity stores, or make model calls. This approves Number Time only, not the tutoring invitation or other practice areas, and does not imply saved learner progress. **Amended 2026-11-18 (owner):** Number Time speaks in Bede's own voice, in the demo as in the app, through the same text-to-speech path as the chat, with no other voice as a default. So the round's fixed lines (never the visitor's answers) now go to the configured speech provider, which the demo's Privacy Notice already names for Bede's spoken voice.
- **(h) Negative evidence for a shown answer.** *Recommended (the owner's wording):* an item that ends with the answer shown (missed twice) records weak negative evidence for that domain, smaller than the 0.25 second-try weight, its exact value a product default; not-understood speech and skipped items stay non-evidence, so a microphone problem never counts against a child. First confirm `phonics.process_evidence` can take a negative observation without changing other callers. To be built in a small separate PR with a test that a child guessing at random over many rounds never reaches "secure". Not built in #849. The guess-rate arithmetic behind it is in [`K2_PRACTICE_RESEARCH.md`](K2_PRACTICE_RESEARCH.md).

**Amendment to (g) (2026-11-19, owner): every K-2 foundation area joins the
public demo, with Bede's voice, as it is completed.** The direction is that the
demo shows the whole K-2 foundation, not Number Time alone. Each area in
`docs/K2_PRACTICE.md` is to appear in the public demo, taught in Bede's own
voice, once it is **completed and developed**:

- phonics and blending (Sound Time, in the demo since #883);
- practical math (Number Time, in the demo since #857);
- map reading (Map Practice, in the demo since #883);
- and, as each is built: handwriting (letter formation), spelling, copying a
  sentence, and memory work and recitation.

What this does and does not do:

- **It builds and approves nothing by itself.** Sound Time, Number Time and
  Map Practice are in the demo today (for kindergarten, grade 1 and grade 2
  visitors); the owner asked for Sound Time and Map Practice on 2026-11-19,
  and #883 added them under this boundary. The rest are specified, not
  built. "Completed and developed" means no area is added before it is built
  and has passed its own review. Each demo addition is its own change, and
  the owner signs off on it, as for every change under `demo/` and `site/`.
- **Bede's voice means Bede's voice in the demo too**: the chat's
  text-to-speech path, through the speech provider the demo's Privacy Notice
  names, and never the browser's or an on-device voice. Only each round's fixed lines
  are spoken, never what a visitor chooses or says.
- **The 2026-11-17 boundary carries over to every area until the owner changes
  it.** Attempts are temporary and tied to the visitor's session, and answer
  responses say `recorded=false`. A demo round never reads or writes household
  configuration, learner keys, the work ledger, mastery, or the demo's own
  progress and activity stores, and it makes no model call. Level comes from
  the visitor's validated K-2 grade. The demo keeps its own copies of each
  screen and its wire types, with a parity test against the family app's.
- **The tutoring invitation is a separate decision, not made here.** A round
  still opens from the demo's own action, not from `invite_practice` in a
  demo tutoring turn, until the owner rules on that.
- **The public copy follows each addition.** `site/` says exactly what the
  demo offers today and is updated in the same change as each addition. The
  demo's Privacy Notice and `docs/RETENTION_POLICY.md` are checked against what
  each added round stores and sends before it ships.

## 41. `[PRODUCT]` The pre-release repair loop guards main by detection, not prevention

**Status:** open · needs: the owner's written confirmation of `main_guard_detect_not_prevent`

The pre-release repair loop ([`release/REPAIR_LOOP.md`](release/REPAIR_LOOP.md))
runs its AI roles as Claude Code sessions under the owner's account, with no
API key and no model in CI. Those sessions push with the owner's own
authorization, and the live ruleset has no required checks, so nothing makes
a push to `main` impossible. The loop instead tells repair sessions to push
only to `release-repair/<cycle>/<task>`, validates every such branch with
trusted code, and runs a provenance audit on every push to `main` that fails
loudly on a commit that did not arrive through a merged pull request.

This option was chosen in the build session's design question. It is
recorded here as proposed, not as a signed decision: `owner_approval_ref` is
`null` until the owner confirms it. It does not meet the `demo-watchdog`
repair hold's condition ("a design that cannot push to main"), so that hold
and the event-driven merge hold stay in force. Closing this entry requires
either the owner's confirmation or a structural guard (for example, a
ruleset restricting updates to `main`).

## 42. `[PRODUCT]` The K-2 UX baseline, and where it meets Bede as built

**Status:** closed

**Decided (2026-11-16, owner).** The K-2 Early Learning Pilot UX checklist,
[`K2_UX_CHECKLIST.md`](K2_UX_CHECKLIST.md), is the design baseline for K-2
work, alongside [`K2_PRACTICE.md`](K2_PRACTICE.md). It was written for a
generic tablet pilot, and four of its assumptions conflicted with Bede as
built. The owner ruled on each:

1. **Deployment: both.** The school campus pilot and home families. Each
   consent route is verified on its own: school authorization and verifiable
   parental consent. The shared-device checks apply to both, since siblings
   share a family tablet too.
2. **Generative chat and the microphone are in scope.** The pilot includes
   Bede's tutoring chat, so the checklist's own rule applies: adding them
   reopens privacy, safety and UX review, which the chat, voice capture and
   transcription each need before enrollment. The K-2 practice rounds stay
   deterministic and send nothing to an AI provider.
3. **The palette is the brand's.** Each colour role maps onto the existing
   agnusdei.ai tokens, held to the checklist's contrast floors (4.5:1 for
   text). No second palette.
4. **Text resize reaches 200% app-wide.** The text-size control gains a 200%
   step, and every screen is verified at it. The public demo's copy changes
   only with the owner's separate sign-off.

Decision entry 40's rulings (the per-child default, evidence weight,
handwriting style, word lists, a K-2 spelling skill, poems, the demo) are
separate: (a) and (b) were ruled the same day, (c) on 2026-11-29, and (d) to (f) and (h) are still open. So are the checklist's own pre-enrollment decisions:
supported devices and assistive technology, the final collected fields and
vendors, and the pilot's learning objectives.

## 43. `[PRODUCT]` The local model Bede installs by default is non-Chinese; Qwen stays available

**Status:** closed

**Decided (2026-11-16, owner).** The local AI model Bede installs by default
comes from a developer based outside China. The Qwen 3 models, which were
the default until this ruling, stay available as an explicit installer
choice and are never chosen silently.

**Amended (2026-12-13, owner; entry 63):** the table below now has `gpt-oss:20b`
at the largest size, and the Qwen installer option is removed.

**Why.** Model provenance. A model trained under another country's content
rules may answer differently on topics the curriculum covers, such as
history, geography and religion, and a family that never chose a model
should get one whose developer works under the same broad expectations as
the rest of the product. This is a statement about where a model comes
from, not a finding about how any particular model behaves: nobody has
measured that here (entry 20).

**Selection criteria, in priority order:**

1. Native tool calling that works through Ollama's OpenAI-compatible
   `/v1/chat/completions`, since Bede's tutor depends on tool calls
   (`services/adapters/openai_compatible_adapter.py`). A model Ollama does
   not mark as supporting tools is out.
2. Spanish, because Bede has an `es` locale.
3. A developer based outside China (US or EU).
4. A permissive licence: Apache-2.0 or MIT, rather than a licence with
   attribution or acceptable-use obligations that would become product
   requirements.
5. Fits each hardware tier the installers already use.

**The default lineup** (`$OllamaModelTiers` in
`packaging/windows/Setup-Bede.ps1`, `ollama_model_for_tier` in
`packaging/unix/install.sh`, checked against each other and against the
docs by `homeschool-api/tests/test_local_model_default.py`):

| Tier | Ollama tag | Developer | Licence | Ollama download | Tools in Ollama | Spanish listed |
|---|---|---|---|---|---|---|
| 24 GB+ Apple silicon, or ≥20 GB VRAM | `gpt-oss:20b` | OpenAI (US) | Apache-2.0, plus OpenAI's gpt-oss usage policy | ~14 GB | yes | not checked here |
| ≥10 GB VRAM | `ministral-3:14b` | Mistral AI (France) | Apache-2.0 | ~9.1 GB | yes | yes (model card) |
| ≥5 GB VRAM | `granite3.3:8b` | IBM (US) | Apache-2.0 | ~4.9 GB | yes | yes |
| GPU under 5 GB, or no GPU and ≥16 GB RAM | `ministral-3:3b` | Mistral AI (France) | Apache-2.0 | ~3.0 GB | yes | yes (family listing) |
| No GPU, under 16 GB RAM | `granite3.3:2b` | IBM (US) | Apache-2.0 | ~1.5 GB | yes | yes |

The recommended vLLM model (`core/config.py`'s `LOCAL_LLM_DEFAULT_MODEL`,
offered and written by `setup.sh`) is
`mistralai/Mistral-Small-3.2-24B-Instruct-2506`, the full-precision build,
which needs about 55 GB of GPU memory and vLLM 0.9.1 or later (Mistral's
model card). The ~15 GB figure above is Ollama's quantised build of the
same model.

**How the picks were made.** Granite 4 (IBM, Apache-2.0) and Granite 4.1
(IBM, Apache-2.0, April 2026: 3B, 8B and 30B, tools in Ollama) were
compared. Granite 4's listed sizes looked inconsistent; the 3.3 GB figure
belongs to the 1B model's full-precision `1b-bf16` build, while the 2.1 GB
`micro`/`3b` tag is the 3B model quantised, so the two do not conflict.
Granite 4.1's 8B (~5.3 GB) fits a 5 GB card less well than `granite3.3:8b`,
and Spanish could not be confirmed for Granite 4.1 at all. Granite 4's 3B
(`granite4:micro`, ~2.1 GB, Spanish among its twelve languages) is smaller
than `ministral-3:3b` and is a reasonable alternative; `ministral-3:3b` was
preferred because Ollama marks it as accepting images, so a child's
handwriting and drawing submissions reach it, and Granite 4 is text-only.
Ministral 3 (Mistral AI, Apache-2.0,
December 2025, 3B/8B/14B, tools, 256K context) fills the gap between the 8B
and 24B tiers with its 14B, and its 3B replaces Qwen's 4B on machines with
16 GB or more. `ministral-3:8b` (~6.0 GB) was not used for the 5 GB tier
because it does not fit as well as `granite3.3:8b` (~4.9 GB).
`mistral-nemo:12b` (Mistral AI with NVIDIA, Apache-2.0, 2024) was
considered for the 10 GB tier and set aside for the newer Ministral 3 14B.
The `ministral-3` models need Ollama 0.13.1 or later.

**How these facts were checked, and what was not.** Tags, sizes, tool
support and licences were checked by web search against Ollama's library
listings, the models' cards and their developers' announcements, and by the
owner directly on 2026-11-16. Ollama's site and Hugging Face could not be
opened directly from the build session, so no figure here was read off the
live page by that session; the 9.1 GB size of `ministral-3:14b` comes from
the owner's check and a third-party listing. **No model was downloaded or
run in the build session.**

**Spanish check: NOT RUN.** `homeschool-api/scripts/spanish_local_model_probe.py`
sends Bede's real Spanish tutoring prompt and real tool list, through Bede's
own adapter, to each model in Ollama, and records per model whether it stays
in Spanish, makes a valid tool call and mixes in no English. It runs by
hand on a computer with the models downloaded, or by
`.github/workflows/local-model-pull-probe.yml`: the owner lifted the CI
download pause on 2026-11-21 for that one dispatch-only job, which pulls the
five tags, records each registry digest, size and licence, and runs this
probe (loopback only, no paid keys). `ministral-real-weights-probe.yml`
stays paused. Until it has run, every model's result is NOT RUN, and
no result is inferred. If a model fails, notably the 2B tier, that is
recorded as a failure, not met by lowering the bar.

**Qwen stays available.** `-ModelFamily qwen` (Windows), `--model-family
qwen` (Linux and macOS) or `BEDE_MODEL_FAMILY=qwen` select the Qwen 3 tiers
that were the default: `qwen3:32b`, `qwen3:14b`, `qwen3:8b`, `qwen3:4b`,
`qwen3:1.7b` (Alibaba's Qwen team, Apache-2.0). For vLLM, setting
`LOCAL_LLM_MODEL=Qwen/Qwen3-Coder-30B-A3B-Instruct` still works.

**Existing installations keep their model.** Updating Bede never pulls,
switches or deletes a model. Re-running an installer keeps the model `.env`
already names when Ollama still has it, unless a model family is asked for.
`LOCAL_LLM_MODEL` no longer has a default model name, so no installation is
switched to a new default by an update: an explicit name is used unchanged;
an unset name is filled from the local server's own model list when it
serves exactly one model (the older vLLM setup that left the name blank),
and is otherwise a configuration error naming the setting to add, never a
guess. The installers, `setup.sh` and the wizard all write the name
(`docs/PROVIDER_ADAPTERS.md`, "When `LOCAL_LLM_MODEL` is not set").

**Rules that came with this ruling** (owner, 2026-11-16): model files are
GGUF or safetensors only, never pickle-based weights and never
`trust_remote_code`; no China-hosted AI API; the model must not reach the
network while it runs, and only the download step may reach the model
library. `docs/SECURITY.md`'s "Local model files and network" section says
which of these Bede enforces and which it only recommends.

**Amendment (2026-12-04): enough context, and Macs sized by their memory.**
A freeze exception under entry 50 (a defect in the frozen release, found by
checking the hardware-to-model match). Two defects, one cause each:
- **Context.** Bede's first lesson turn is about 17,000-19,000 tokens and
  Ollama runs a model with 4,096 below 24 GB of GPU memory, which nothing in
  Bede raised. The API now gives a local Ollama model 32K of context by
  creating a copy of it with `num_ctx` set, the way Ollama documents, and
  sending lessons to the copy (`services/adapters/ollama_context.py`,
  `docs/PROVIDER_ADAPTERS.md`). This keeps the promise above: nothing is
  pulled or deleted, and the family's model is not switched, since the copy
  is the same model on the same files with more context. What changes is the
  name Bede sends (`<model>-bede-ctx32k`), and `ollama list` shows it.
- **Macs.** The installers only measured NVIDIA memory, so every Apple
  Silicon Mac got the RAM tiers. `install.sh` and the Mac app's
  `record-local-ai.sh` now size one by its shared memory: 48 GB and up as the
  20 GB GPU tier, 32 GB as 10 GB, 24 GB as 5 GB; 16 GB (the pilot Mac mini)
  and below are unchanged. The model table itself is unchanged.
- **Refusal, not a silent cut (added before approval).** When the context cannot
  be provided, the lesson is refused rather than sent to a 4,096-token model
  that would drop the constitution. A server that is not Ollama is not covered.
- **Not done.** NVIDIA thresholds still count only the model's files, so with
  32K of context a card at the bottom of its tier may run part of the model on
  the processor (slower, not broken); retuning them would change PC families'
  models and is left for a separate ruling. No model has yet been run through
  Bede's prompts on real hardware, so every quality result is still NOT RUN.

**Amendment (2026-12-06): signed model releases, Satellite-style (owner
ruling).** Privacy matters most and the owner's accounts are never used on a
family computer, so the local model is updated only from releases the owner
signs, read from a USB folder (no network, the default) or downloaded
anonymously from one owner-run server: no registration, account, licence key,
installation ID or report back, and Ollama itself fetches nothing.
`services/model_release.py`, `scripts/model_update.py`,
`scripts/model_release/sign_release.py`, `docs/LOCAL_MODEL_UPDATES.md`. Still
open: the owner's key (empty, so every release is refused), the release
server, and switching the Mac and Windows installers from Ollama's desktop
app, which checks ollama.com hourly, to the plain server with cloud features
off. Part of the #1011 candidate only; nothing here ships until that pull
request is approved.

**Amendment (2026-12-20): releases carry two signatures (owner ruling).**
Ed25519 and ML-DSA-65, both required, from the first key onward. Done before
the owner's key exists, so no family computer or release has to be migrated.

**Amendment 2026-12-10: the comparison round's Ministral 3 pin was moved
(owner instruction, after a dependency match).** Run 47940674655 (2026-12-07)
stopped at `ministral-3:3b-instruct-2512-q4_K_M` with `ARTIFACT_MISMATCH` after
the pull: the four layers (weights, licence, parameters, template) were the
pinned ones, and the manifest file's SHA-256 was `1814c22fd82a...`, not the
`f04aa1c738f6...` pinned on 2026-12-07 from the registry. Gemma 4 was not run.
The workflow's manifest pin for Ministral 3 is now the received
`1814c22fd82af275b2aa88073a99ba71c9030a11b7449571d407a4594d68034e`; its four
layer pins are unchanged and still checked as an exact set (every pinned layer,
and no other), and the 514-byte config blob the run pulled
(`12d848b3c47b...`) is pinned by its first 12 characters. Both manifest digests
and where each came from are kept in `scripts/qualification/model_pin.py`
(`PIN_HISTORY`). Exact artifacts stay the rule: any difference still stops the
run, now with a named reason (`layer_set_changed`, `config_changed`, or
`manifest_only`, which means every layer and the config match and only the
manifest file differs). The weights were not what moved. `.github/workflows/local-model-drift.yml` (weekly and on demand) asks
the registry for the two pinned manifests, a few kilobytes each and nothing
else, and says which of those it is, so the next change is seen before a run.
The Gemma 4 pin has the same exposure and is unchanged. This moves a pin; it
does not widen the comparison (same two models, same layers, same runner) and
does not authorize a run, which still needs the owner's approved commit.

**Correction 2026-12-11: the cause was the on-disk file, not a registry
republish.** The registry still serves `f04aa1c7...` for the Ministral 3 tag
(read again by the drift check, run 48711263719 on the corrected check, with the same layers and
config). `1814c22f...` is the manifest file Ollama v0.40.21 wrote into its own
store after the pull. The 2026-12-10 text above guessed otherwise and the drift
check inherited the guess, so it compared the registry with the on-disk digest
and reported drift that was never there. The two facts are now kept apart in
`scripts/qualification/model_pin.py`: `REGISTRY_MANIFEST` (what the read-only
drift check compares) and `ON_DISK_MANIFEST` (what the run's gate, the
workflow's `MODELS` pin, compares). The run's pin is unchanged. Gemma 4 e2b has
only a registry digest (no run has pulled it, so no on-disk file has been
observed). The three models of entry 59 likewise record the registry digest
only; their on-disk digest is not known, is not invented here, and is recorded
by the first pull.

**Related:** entry 20 (whether any local model is good enough to be Bede,
still open), `docs/UNIX_INSTALLER.md`, `docs/WINDOWS_INSTALLER.md`,
`docs/PROVIDER_ADAPTERS.md`, `docs/PARENT_SETUP.md`.

## 45. `[PRODUCT]` Stability code freeze for pilot v1.0

**Status:** closed

**Decided (2026-11-17).** The owner asked for the open pull requests to be
merged or closed and then reconciled under one stability code freeze, with the
build session deciding any tie and the owner authorizing implementation. This
entry is that freeze.

- **Scope.** Every merge to `main`, in every directory.
- **Baseline.** `065e82d5b02a49cf354a7d3b6c818bda3264b5fc`, `main` after #865,
  #851 and #867 landed. Anything already on `main` at that commit is inside the
  freeze; anything later must qualify as an exception.
- **What may still merge.** Only a change that fits one of these, and its pull
  request says which on a line of its own (`Freeze exception: <n>`):
  1. A security fix: a dependency patch, an audit allowlist entry with its
     reasoning, or a pull request opened by `security-patch.yml`.
  2. A fix for a red `main`, or for a gate that failed because of something the
     world did rather than something a contributor did.
  3. A fix for a defect that sample qualification or the repair loop found,
     with the WebKit reload crash first.
  4. Documentation or register text describing the system as it already is.
  5. A revert.
- **What it does not change.** `site/` and `demo/` changes still need the
  owner's explicit sign-off, exception or not. #862 stays on the owner's hold,
  and the pilot work on #837 lands only when the owner says so; the freeze
  decides neither.
- **Exit.** The owner's GO or NO-GO in the pilot v1.0 release decision packet
  (which is on #837 and not yet on `main`), or the owner lifting the freeze in
  writing. Review it on 2026-12-18 if neither has happened.

**Why it is recorded and not enforced.** Nothing makes a merge to `main`
impossible (entry 41), so a test could only check that this text exists, not
that the freeze held. The exception line in each pull request is what a
reviewer checks.

**Amendment, 2026-11-19: a sixth, standing exception for K-12.** The owner
ruled that Bede is K-12 and that the work to make it so is not held by the
freeze. This exception stands until the owner declares K-12 complete in writing.

  6. **K-12 completion.** A change whose purpose is to make Bede serve
     kindergarten through grade 12: accepting every grade K-12 in the server
     and the apps, and the content the upper grades need, which the owner has
     said is coming: grade 9-12 year plans and catalogs, the math, reading and
     other skill maps and their bands, DIBELS coverage for the upper grades,
     and the site, docs and tests that state or pin the grade range.

What it does not change, and what each pull request must still do:
- **No guardrail is relaxed.** The constitution, safeguarding and moderation,
  consent, privacy, security and the standing refusal to measure a child's
  faith apply to every grade exactly as they do to K-8.
- **`site/` and `demo/` still need the owner's explicit sign-off.**
- **A K-8 instrument is not stretched to cover an upper grade by renaming it.**
  Until its 9-12 content exists, it declines for those grades (the
  `DEMO_UPPER_GRADES` paths) rather than reporting K-8 results as high-school
  mastery; the pull request that adds the content removes that decline and its
  test in the same change.
- **The line is `Freeze exception: 6`** on its own line in the pull request,
  like the other five, and the pull request says which part of K-12 it
  completes.

The exception ends when the owner declares K-12 complete, or lifts it in
writing. The freeze's own exit (above) is unchanged.

**Amendment, 2026-11-20: the freeze is lifted.** The owner lifted the freeze in
writing ("lift the freeze first instead of continuing to build freeze
exceptions"), which is the exit this entry names. From this entry's merge,
`main` takes ordinary pull requests again and no pull request needs a
`Freeze exception:` line; exceptions 1-6, including the K-12 exception, are
retired with it because there is nothing left to except from.

What survives the lift, because it was never the freeze's:
- **`site/` and `demo/` still need the owner's explicit sign-off** before
  merge (the standing carve-out in `CLAUDE.md`'s Root-Cause Fixes workflow).
- **Held pull requests stay held.** #862 and the pilot work on #837 land only
  when the owner says so; lifting the freeze decides neither.
- **K-12 rules stand as ordinary rules.** The server accepts K-12, and a K-8
  instrument declines for grades 9-12 (the `DEMO_UPPER_GRADES` paths) until its
  upper-grade content exists; the pull request that adds the content removes
  the decline and its test in the same change (`CLAUDE.md`, "Grades: the server
  accepts K-12").
- **No guardrail changed.** The constitution, safeguarding, consent, privacy,
  security and the refusal to measure a child's faith were never relaxed by the
  exceptions and are not by the lift.
- The 2026-12-18 review date no longer applies.

## 46. `[PRODUCT]` Every feature speaks in Bede's own voice; the provisional local voice is Kokoro-82M (bm_fable)

**Status:** open · needs: the owner's acceptance on the pilot Mac. The voice itself is chosen, pinned and built, and the operator bundle carries it (amendment of 2026-11-30, later, below).

**Amended (2026-12-06, owner direction to make Spanish pronunciation a priority): Spanish is spoken as Latin American Spanish (lang `es-419`), not `es`.** Measured with the real espeak-ng and Kokoro: `es` is the Spain pronunciation, with the "th" sound in cielo, gracia, rezar and López, while the app's Spanish is deliberately Mexican (`docs/LOCALIZATION.md`). `es-419` says those with an "s", reads "ll" and "y" the Mexican way, and gives Nahuatl names their "ts" (Tonantzin, Cuauhtlatoatzin). Every phoneme it produces is in Kokoro's set. The voice (`bm_fable`), speed and model files are unchanged; only the language code moves, in `voice-service/bede-voice.json`, which the product voice and the demo read alike. The owner has not yet listened to it, so this stays open on the same acceptance as the rest of this entry.

**Amended (2026-11-30, owner direction, after the demo went live): speed 0.8.** "Change Kokoro setting model for voice to the next speed higher." The owner had listened to 0.7 and 0.8 before choosing 0.7; this moves both English and Spanish to 0.8, in `voice-service/bede-voice.json`, which the product voice and the demo read alike. Voice, language codes and pinned model files are unchanged. The measurements recorded below were taken at 0.7 and are left as they were. The child's Slow / Normal / Faster control still scales playback on top of this.

**Amended (2026-11-30, owner direction, latest): the public demo speaks in the
same voice.** "967 means both the demo and the product obtain the Kokoro spec.
Reversible as planned, but embedded in architecture." The demo's voice is
Kokoro (`bm_fable`, speed 0.7) as of this change, run inside the existing
Render service `bede-demo-api` rather than a new one: `deploy/demo/Dockerfile`
is the product API image step for step plus the voice in its own virtual
environment, behind the same hash gate, and `deploy/demo/start.sh` starts the
voice on `127.0.0.1:5000` in the background, then the API with the product
image's own uvicorn flags; the API never waits for it, so a missing or failed
voice leaves the demo text-first. `render.yaml` sets `TTS_PROVIDER=local`,
`LOCAL_TTS_URL=http://127.0.0.1:5000` and `BEDE_VOICE_THREADS=2`, and keeps
the `OPENAI_TTS_*` settings. **Reversible by one setting**: `TTS_PROVIDER=openai`
on the demo restores OpenAI's voice (tested); a product install has no such
setting and can never resolve to it (tested). The product API image gains none
of the voice's dependencies. The demo's transcription and text model stay on
OpenAI until 2026-12-31. The demo's frontend speaks a line a piece at a time,
like the app's (measured: 1,531 characters in 10 pieces, first sound 3.8 s,
7 to 16 ms between pieces). The demo's privacy copy (`demo/public/privacy.html`,
`privacy.es.html`, `site/privacy/index.html`) and `docs/VENDOR_DATA_FLOW.md`
now say the voice is produced inside Bede's own server, not by OpenAI. This
supersedes the earlier amendments' "the demo keeps OpenAI for voice" and "the
demo is not changed by this" for the voice only.

**Amended (2026-11-30, owner ruling, later): the provisional local voice ships
in this release, on by default. This SUPERSEDES every earlier amendment below
that made Piper, or `en_GB-alan-medium`, Bede's voice or left installed Bede
text-first by default.** No family update goes text-only.

- **The voice.** Kokoro-82M through `kokoro-onnx`, voice `bm_fable` at speed
  0.7, for English (lang `en-gb`) and for Spanish (lang `es`, the same voice).
  The owner listened to samples and chose this voice ("nearly identical to
  Bede"), then the speed. Latin is spoken through the normal path. **Greek is
  never spoken**: Greek-script text is left out of what the voice says and
  stays on screen, so it never reads out letter names or character codes; a
  line that is only Greek is silent.
- **Piper is retired.** Its engine, its `en_GB-alan-medium` pins and its
  sample-voice tooling (`scripts/voice/pin_bede_voice.py`,
  `scripts/qualification/local_voice/make_sample_voice.py`, the `voices/`
  mount) are removed, so nothing ships alan. Research found alan is not
  commercially clean: its dataset is "All Rights Reserved" and its lineage
  traces to a non-commercial voice.
- **Files, licence and lineage** (`voice-service/bede-voice.json`):
  `kokoro-v1.0.onnx` (SHA-256 `7d5df8ec…3636a6c5`) and `voices-v1.0.bin`
  (SHA-256 `bca610b8…f1fbf7d`) from the GitHub release
  `thewh1teagle/kokoro-onnx` `model-files-v1.0`, fetched at image build and
  kept only if every hash matches, otherwise none (text-first, the build never
  fails). Kokoro code and weights: Apache-2.0. kokoro-onnx: MIT.
  espeak-ng/phonemizer, used for grapheme-to-phoneme conversion:
  GPL-3.0-or-later, run only inside the separate voice-service program, as
  Piper was. Provenance caution, recorded verbatim: "Kokoro's model card says
  training included speech generated by closed TTS models from large
  providers; bm_fable's name matches an OpenAI preset. Unconfirmed. The owner
  chose this voice on 2026-11-30 with that caution stated."
- **On by default.** The `voice` compose service runs with no profile, and
  compose passes `LOCAL_TTS_URL=http://voice:5000`. On every deployment but the
  public demo, `TTS_PROVIDER` left at auto now picks the local voice when
  `LOCAL_TTS_URL` names one (it never did before), with no `.env` edit. A family
  who set `TTS_PROVIDER=none` stays silent. #964's rules stand: no cloud voice
  or transcription on a product install, never a fallback to a cloud voice. The
  installers ask no new question.
- **Privacy, unchanged.** The voice server logs no text (kokoro-onnx and
  phonemizer keep only their errors), keeps nothing after a request, serves
  only `/synthesize` and `/health`, sits on an `internal: true` network with no
  published port, runs read-only with hash-locked dependencies and with
  onnxruntime's telemetry turned off. Its one writable place is `/tmp`, which
  allows exec because phonemizer loads espeak-ng from a copy it makes there.
- **Memory, measured** (2026-11-30, 4-core x86-64, the image run as compose
  runs it): about 0.43 GB idle, about 0.6 GB on an ordinary line, a peak of
  about 0.87 GB on a 2000-character line spoken a sentence at a time (given in
  one piece, Kokoro peaked near 1.9 GB). `VOICE_MEM_LIMIT` defaults to 1536m.
- **Long replies.** The app speaks a line a piece at a time (sentence-sized,
  the first at most 120 characters), fetching the next while one plays, so a
  reply the local voice could not make inside the app's 20-second limit is
  still spoken: measured in real Chromium against the real API and the real voice on a 4-core x86-64 machine: a 1,531-character reply in 10 pieces, first sound 3.2 s after the reply appeared, 8 to 14 ms between pieces, all 10 played, the whole reply spoken in 133 s. A timed-out local piece is
  not retried. The demo is not changed by this.
- **The operator bundle carries the voice.** `build-bede-operator.yml` builds
  `bede-voice` from `voice-service/` (failing the release if the build kept no
  voice files), publishes it with the other release images and embeds it in
  `images.tar`; `packaging/build_operator_bundle.py` points the bundle's
  `voice` service at it.
- **onnxruntime telemetry.** The API's pinned onnxruntime 1.29.0 carries the
  same telemetry client as the voice's 1.32.0 (on first use it writes a device
  id and an event store under the home directory). The API turns it off too:
  `ORT_DISABLE_TELEMETRY=1` in its Dockerfile and set by `main.py` before
  anything imports onnxruntime (`tests/test_onnxruntime_telemetry_off.py`).

Built: `voice-service/` (`server.py`, `bede-voice.json`, `fetch_voice.py`,
`requirements.in`/`.lock.txt`, `Dockerfile`, `README.md`),
`services/voice_synthesis.py`'s `active_provider()`, `core/config.py`,
`docker-compose.yml`, `packaging/build_operator_bundle.py`; tests in
`tests/test_local_voice.py`. Checked with real synthesis on 2026-11-30
(`docs/VOICE_SETUP.md`, "Bede's local voice").

**Amended (2026-11-30, owner ruling): product installs are local-only for
voice and transcription. This SUPERSEDES the 2026-11-20 amendment and its
correction below wherever they let installed Bede speak in a cloud voice.**
No product install sends a line Bede speaks to a cloud voice, or a child's
audio to a cloud transcription service, whatever key is set and whether or
not `BEDE_FORCE_ADAPTER` is set. The one exception is the public demo, which
runs until its beta ends on December 31, 2026
(`docs/marketing/PUBLIC_DEMO_CLOSURE.md`); it keeps OpenAI for voice,
transcription and the text model, unchanged, and its closure on that date is
an operational step, not a switch in code. The ruling began the same day as
"local means local" (no cloud voice when the local model is forced) and was
widened before it shipped; forcing the local model still refuses a cloud
voice on any deployment, the demo included.
(2026-12-30: the demo now closes at the end of January 15, 2027; see entry 78.)

- **The demo is marked, not inferred.** `BEDE_DEPLOYMENT=public_demo` is set
  in `render.yaml` and nowhere else; every other deployment is a product
  install. `DEMO_PIN` (`is_demo_deployment`) was not reused, because
  `.env.example` documents it and a family could set it.
- **Voice.** On a product install `active_provider()` answers the local voice
  when `TTS_PROVIDER=local` and `LOCAL_TTS_URL` are set, and otherwise nothing:
  Bede is text-first. It never answers a cloud voice and never falls back to
  one when the local voice fails. `TTS_PROVIDER=openai` is refused at boot.
  `GET /tutor/voice` never reports `where: "cloud"` there, and Parent Setup's
  "not set up" card names the local voice or text-first as the next step,
  never an OpenAI key. The installers ask for no voice key.
- **Transcription.** `TRANSCRIPTION_PROVIDER=openai` is refused at boot on a
  product install, and `uses_local_model()` answers True there, so every
  audio path (`/voice/transcribe` and `/voice/stream/*`, which the chat mic and
  Orator's Studio use) stays on the machine.
- **Existing families.** An install that spoke through OpenAI because it had
  a key goes text-first after updating, until a local voice ships. Boot does
  not fail because `OPENAI_API_KEY` is set: the key may still serve the text
  model. Matching a local voice to today's voice is a separate task.
- **Which text model is primary does not matter.** A parent's in-app choice of
  primary provider (`core/provider_state.py`) changes nothing here.

Built: `core/config.py` (`bede_deployment`, `is_public_demo`,
`local_model_forced`, `cloud_audio_permitted`,
`reject_cloud_voice_on_a_product_install`, `reject_unknown_deployment`, and the
transcription check), `services/voice_synthesis.py`,
`services/transcription.py`, `setup.sh`, the setup wizard, and Parent Setup's
copy in both locales; `tests/test_product_install_local_only.py` drives the
real routes over HTTP with an OpenAI key set and fails on any outbound
request to OpenAI.

**Amended (2026-11-20, owner): the demo's voice is Bede's reference voice;
Piper is optional development only. This SUPERSEDES every earlier amendment
below that made Piper installed Bede's voice or forbade cloud speech in it.**
The current demo voice (OpenAI's) is Bede's reference voice experience,
including for installed Bede when cloud speech is configured (see the
2026-11-20 correction below).

- The demo is not switched to Piper and gets no voice selector. Installed Bede
  never automatically substitutes `en_GB-alan-medium` or any other voice.
- #875 is isolated as optional Piper development and testing: not the default
  voice, not an automatic fallback, not a launch dependency. Sample-voice
  tests verify integration mechanics and are never presented as verification
  of the actual alan voice or approval of its sound.
- If configured speech is disabled or unavailable, Bede stays text-first and
  fully usable, falls back to neither the browser's voice nor a different
  voice, and screen-reader behavior is untouched.
- Any future change to Bede's voice requires a separate proposal and the
  owner's approval after hearing the actual candidate voice.
- No model downloads, new hosting services, paid test calls or demo
  deployment changes were authorized by this direction.

Built: `active_provider()` picks OpenAI when `OPENAI_API_KEY` is set and
`TTS_PROVIDER` is empty, nothing otherwise, and Piper only for
`TTS_PROVIDER=local`; compose's `TTS_PROVIDER` and `LOCAL_TTS_URL` now default
to empty, the same as `config.py`'s, and the `voice` service is behind the
`piper` profile. Parent Setup describes the cloud voice as the usual voice
and Piper as an optional test voice. **Corrected (2026-11-20, owner, later): no new opt-in gate.** The earlier
suggestion to make installed Bede ship with speech off until a second
activation step is withdrawn, and is NOT a merge condition. The intended
experience is the working demo voice, immediately:

- **Configured and working.** An installation whose operator has put an OpenAI
  key in its settings (the installers write `OPENAI_API_KEY` when OpenAI is the
  chosen provider) starts with the reference voice available. Nothing else is
  turned on. The operator's own key is the configuration; the code cannot tell
  a valid key from a bad one until a line is spoken.
- **No credentials.** Bede stays fully usable in text. Parent Setup's voice
  card says setup is unfinished and how to finish it (add `OPENAI_API_KEY` and
  restart), and does not present the installation as voice-ready
  (`GET /tutor/voice` reports `reason: "not_set_up"`).
- **A temporary failure.** A line that fails or times out is silent; the
  session, chat and controls carry on. There is no switch to browser
  narration, Piper or another voice.
- **Deliberately off.** An operator turns speech off with `TTS_PROVIDER=none`;
  Parent Setup says so (`reason: "off"`), apart from the unfinished-setup case.
- **Piper alone** stays development only: it never replaces the reference
  voice, is never an automatic fallback and does not touch the demo.

**The one real configuration gap (reported, not built):** the installers ask
for an OpenAI key only when OpenAI is the chosen tutoring provider
(`setup.sh`, the wizard). A family that picks Claude, Mistral or a local model
has no key and so no voice, and neither installer offers a voice-only key. The
voice card and `docs/VOICE_SETUP.md` tell the operator what to add; changing
the installers is a separate decision and not part of #875.
The 2026-11-18 to 2026-11-19 text below is kept as history.

**Decided (2026-11-18, owner).**

1. **Bede's voice only.** Sound Time, Number Time, Map Practice, Practice
   Coach and any feature added later speak in Bede's own voice, the same one
   as the chat, and default to no other.
2. **The engine for installed Bede is Piper**, run as a separate local
   process: `voice-service/`, its own container, reached by the API only over
   HTTP (`LOCAL_TTS_URL`), with a distribution review before it ships.
3. **Never a cloud voice by default once a local voice is set up**, and never
   as a fallback when a local line fails.
4. **Silence instead of the browser's voice.** With no voice configured, or a
   line that fails, Bede is silent and Parent Setup says why. The browser's own
   speechSynthesis is no longer used in the installed app.

**Amended (2026-11-18, owner, same day).** For installed Bede only, Piper is
the voice to qualify, and there is no other: if Piper is unavailable, fails,
or no voice is configured, Bede continues without narration, keeps every
prompt and piece of feedback on screen, shows a clear voice status in Parent
Setup, and falls back to neither OpenAI's voice nor the browser's. **The demo
is left unchanged**: it keeps OpenAI's voice and its own browser path.
Verification makes no paid provider call and downloads no model, and physical
acceptance on the pilot Mac is the owner's alone.

**Amended (2026-11-19, owner).** Cloud speech is not permitted in the
product: installed Bede's voice is Piper, the distinctive and recognizable
Bede voice, or none. The demo uses OpenAI's voice. This replaces, the same
day, a proposal to use OpenAI's voice in installed Bede for the beta, which
was not built. Two further rules, from the owner's verification brief of the
same day:

- **No browser voice anywhere**, the demo included. A demo line that fails or
  times out is silent, as in the app. (The 2026-11-18 note that the demo
  "keeps its own browser path" is superseded.)
- **Where Bede's voice cannot speak, nothing is requested**, and the learner
  sees no voice error, key prompt or interruption; Parent Setup tells "not set
  up" apart from "set up but not answering right now", with a next step for
  each. Screen readers and other assistive technology are untouched.

Still open, as above: the distribution review and the per-voice licenses.
Until they clear, installed Bede ships text-first, which is the product
behaving as decided, not a fault.

**Amended (2026-11-19, owner, later the same day): Piper stays parked for the
beta.** Piper is the product's voice, and nothing ships to customers until
these are recorded here:

1. **The engine and its exact version.** Piper's engine is open source,
   maintained by the Open Home Foundation (OHF-Voice/piper1-gpl) under
   GPL-3.0-or-later. Bede pins `piper-tts==1.8.0`, hash-locked in
   `voice-service/requirements.lock.txt`. The GPL's distribution obligations
   are the counsel question above.
2. **The exact voice: its version and file hash**, for every English and
   Spanish voice. Voice models are separate from the engine, and Piper's GPL
   does not cover them. A voice that can be downloaded publicly is not
   necessarily licensed for commercial use or redistribution.
3. **For each voice, separately from the engine's GPL obligations:** its
   license, its training lineage, and its redistribution terms, read from
   the `MODEL_CARD` that came with that exact file. A newer listing or model
   card does not change the training history of a copy already in hand.

The owner cited Piper's November 2026 licensing guidance
(OHF-Voice/piper1-gpl commit 31c3011), which flags older `es_MX-ald` builds:
they were fine-tuned from an earlier `davefx` model with a restricted
training chain. Any Mexican Spanish candidate is checked against that.
Neither the guidance nor any voice's model card was read from this build
environment: that repository is outside this session's access, and the
voice repository is unreachable from it.

**Amended (2026-11-19, owner, latest): Piper ships now, with the voice.**
The owner overruled parking Piper for the beta: Bede's voice ships with the
model. It is English, male and distinctive, a monk persona, and that is what
must be maintained. The owner chose **`en_GB-alan-medium`**. Spanish lessons
are read in that same voice (one voice for both languages). This supersedes
the "parked for the beta" amendment above; the GPL distribution review is no
longer a precondition for shipping.

How it ships (`voice-service/`):

- `bede-voice.json` names the voice and pins the SHA-256 of its model, its
  config and its model card. `fetch_voice.py` downloads them while the voice
  image is built and keeps them only if every hash matches. If a hash is not
  pinned yet, the download fails, or a hash differs, it keeps nothing and the
  build carries on: Bede is then text-first, never speaking from bytes nobody
  verified. A family's install never fails because of the voice.
- The `voice` service runs by default (no compose profile), and compose
  points the API at it (`LOCAL_TTS_URL=http://voice:5000`). The server uses
  the built-in voice unless `BEDE_VOICE_EN` names another, reads Spanish in
  the English voice unless `BEDE_VOICE_ES` names one, and with no voice at all
  keeps running and reports none, rather than restarting forever.
- **The hashes are not pinned yet**: huggingface.co is unreachable from the
  build environment, so the voice's model card has not been read here either.
  `scripts/voice/pin_bede_voice.py`, run where it is reachable, prints each
  hash and the full card and writes the hashes; the license, training lineage
  and redistribution fields are then recorded from that card by hand.
  `tests/test_local_voice.py` fails while any hash is pinned and those fields
  are empty, so the voice cannot be pinned without its license on record.

**What has actually been tested.** No real Piper voice has been tested in
this repository. Every check here used sample voices built from code by
`make_sample_voice.py`, which have no license or lineage to review. The first
real voice to be reviewed is whichever copy the owner chooses; no download is
needed to start that review if the tested copy and its model card are
already in hand.

**How it is built.**

- `services/voice_synthesis.py`'s `active_provider()` picks the voice.
  Installed Bede is `docker-compose.yml`, which pins `TTS_PROVIDER=local`:
  Piper at `LOCAL_TTS_URL`, or none, never OpenAI even with a key present.
  `config.py`'s empty default (local if set, otherwise OpenAI) is what the
  demo (`render.yaml`, not compose) relies on, so the demo is unchanged; the
  divergence is named in `tests/test_compose_settings_passthrough.py`.
  `TTS_PROVIDER=local` with no URL boots and is silent. `core/voice_url.py`
  holds `LOCAL_TTS_URL` to this computer or its private network, judged from
  the literal text, and a bad value stops Bede at boot.
- `voice-service/server.py` is Bede's own server around Piper's library. It
  does not use Piper's bundled `piper.http_server`, which keeps the last
  sentence it spoke in memory, shows it at `/info`, and downloads voices at
  `/download`. This one logs no text, keeps nothing after a request, has only
  `/synthesize` and `/health`, and never reads one language in another
  language's voice. Its dependencies are hash-locked.
- The `voice` compose service (profile `local-voice`, off by default) sits on
  an internal network with no internet access and publishes no port.
- The installed app's `useTextToSpeech` no longer contains a browser-voice
  path. `bedesVoiceOnly.test.ts` fails if any app file speaks through the
  browser's voice, if anything in the demo but its own unchanged hook does,
  if anything outside the hooks requests `/tutor/speak`, or if a chat
  practice screen is handed anything but Bede's voice.
- `GET /tutor/voice` reports `configured`, `where` and `available` (the local
  voice's `/health`, no text sent, a voice for the session's language). The
  chat passes a round Bede's voice only when it is available, so with Piper
  down or absent a round is served without the items that work only by ear
  and continues on screen. Parent Setup's **Bede's voice** card shows one of
  four states: local, cloud, set up but not responding, or none.
- Piper logs pieces of the text it speaks (`Missing phoneme from id map:`),
  so the voice server keeps only Piper's errors.

**Verified (2026-11-18)** by `scripts/qualification/local_voice/run_local_voice_check.py`,
run by hand: the real API on SQLite with `TTS_PROVIDER=local`, a loopback
model stub, a sample OpenAI key in reach, and an HTTP(S) proxy that refuses
and records every outbound connection; real Piper in `voice-service/server.py`
with sample voices built from code (`make_sample_voice.py`: a real ONNX model
with Piper's interface that emits a tone, plus a variant that loads and then
fails every line); and one Sound Time round plus a chat reply in real
Chromium. All three cases passed with zero outbound attempts: **works** (13
lines returned as `audio/wav` and played), **fails** (every line silent, the
round and the chat went on with prompts and feedback on screen), **none**
(the round was served without ear-only items and went on). In every case the
browser's own voice was never called and no spoken line appeared in any log.
Three deliberate breaks each failed the check: the old browser-fallback hook
(the browser voice spoke the reply), OpenAI as a fallback after a failed Piper
line (28 refused attempts to `api.openai.com`), and the compose pin removed
(`/tutor/voice` reported a cloud voice and the API tried OpenAI). This proves
the plumbing, not how a real voice sounds; that, with a real voice whose
license is recorded, is the owner's acceptance on the pilot Mac.

**Verified again (2026-11-19)**, after the amendment, by the same check with
two more cases and stricter judgement: it now also records the text of every
line the page sends and what the child tapped. Five cases, zero outbound
attempts:

| Case | Lines the page sent | Played | Browser voice | Round and chat |
| --- | --- | --- | --- | --- |
| works | 14 (6 distinct) | 13, as Piper audio | never | finished; reply spoken |
| fails | 14 | none | never | finished; chat went on |
| none | **0** | none | never | finished; chat went on |
| disabled (`TTS_PROVIDER=none`, a Piper URL and an OpenAI key present) | **0** | none | never | finished; chat went on |
| hang (health answers, lines never do) | 15 | none | never | through Together and Your turn; chat went on |

The six distinct lines in **works** were the round's Watch line, its prompt,
three pieces of feedback and Bede's chat reply; none was a word the child
tapped. In **hang** the check's step budget ran out before the finish screen,
with every piece of feedback shown; each line was given up by the 20-second
client timeout. Six deliberate breaks each failed the unit tests: speaking
without asking whether the voice can speak, no line timeout, a failed status
check read as "yes", the browser voice put back in the demo, a round speaking
the child's choice, and a round told it can speak before the answer is known.

**What the review must settle.**

- Whether running Piper as a separate program in its own container, licensed
  GPL-3.0-or-later (`voice-service/COPYING`) and talking to Bede only over
  HTTP, is sufficient for how Bede is distributed: the installers, the Mac
  bundle, and any image that ships both. This is for counsel.
- Which voices. Each Piper voice is a separate model under its own license,
  and some are trained on datasets with research-only terms. Choose an English
  and a Spanish (Mexican) voice only after reading each voice's model card and
  recording its license here. This could not be checked from the build
  environment, which cannot reach the voice repository.
- Then: installers that fetch and verify the chosen voices, and set
  `COMPOSE_PROFILES=local-voice` and `LOCAL_TTS_URL` by default.

**What changes for families now.** Installed Bede with no local voice set up
is silent instead of speaking in OpenAI's voice or the browser's, including a
family with `OPENAI_API_KEY` set for tutoring; the card in Parent Setup says
so. The demo hears exactly what it heard before.

**Related:** entry 40(g), `docs/VOICE_SETUP.md`, `docs/K2_PRACTICE.md` §7,
`voice-service/README.md`.

## 47. `[PRODUCT]` St. Thomas Aquinas in Saints & Catechism, and an early exposure to the Summa in Logic

**Status:** closed

**Decided (2026-11-24).** The owner asked for Aquinas to be added to Saints &
Catechism and to Logic, with early exposure to the Summa Theologiae.

- **Saints & Catechism** (`services/aquinas_catalog.py`, rendered through
  `_CATALOG_NOTE_SUBJECTS`): his life as a story, from facts checked against
  Encyclopaedia Britannica, the Vatican's Saint of the Day for 28 January and
  EWTN, saying less where they disagree (birth "about 1225"; his family kept him
  at home "a long time"). Then one first-cause picture for each grade band:
  wonder at K-2 (never called a proof), the domino chain at 3-5, the five ways
  in one line each at 6 and up. The block is always present, so Bede can tell
  his story when the family or child brings him up. In the week of his feast
  (28 January) Bede opens the lesson with it, unless the parent's own note for
  the day points elsewhere.
- **Logic** (`services/logic_catalog.py`): at 3-5, one informal move, "What's
  the best reason against?", which is the habit the Summa is built on, practised
  on an everyday example. At 6-8, one item: the five-part shape of a Summa
  article (question, objections, on the contrary, I answer that, replies),
  worked on Aquinas's own article "Whether God exists?". This is the one
  religious example in the subject, and the one named exception to its rule
  against ruling on religious questions.
- **Bede explains why the proofs hold, and the conclusion stays the family's**
  (owner ruling, same day). Bede teaches the form first, then explains why the
  argument succeeds rather than why it might fail. That explanation rests on
  three points: the chain is one where each mover moves only while being moved,
  so no length of it explains motion without a first mover; the argument is
  about what keeps things moving now, not about when the world began; and it is
  not "everything has a cause". Bede answers the student's objections with
  Aquinas's own replies. At the same time it helps the child, and the parent if
  present, reach their own conclusion and beliefs freely: it explains, never
  pressures, and never treats agreement as the goal. Questions about the
  family's own faith go to the family and their pastor, priest or minister.
  Saints & Catechism follows the same rule.
- **Everything about the argument is a simplified retelling, never a
  quotation**, and each block says so and gives the reference (Summa
  Theologiae, First Part, Question 2, Article 3). Quoting the Summa word for
  word waits on checking the text against a published translation, which could
  not be fetched from the build environment. Until then, nothing claims to be
  Aquinas's own words.

`homeschool-api/tests/test_aquinas_content.py` pins the wiring, the stage
pictures, the feast week, the retelling labels and the Logic guardrails.


## 48. `[PRODUCT]` Essay Studio: a lesson activity for grades 6-12, separate from Practice Coach

**Status:** closed

**Decided (2026-11-28).** The owner asked for Essay Studio, a lesson-native
workspace for essay writing, analysis, formative evaluation and Socratic
coaching, with Bede as coach and the student as author, built on classical
writing practice. It is opened from the lesson like Sound Time and Number Time,
not placed inside Practice Coach, and adds no menu item, header control or
Practice hub. Practice Coach, Quiz Builder and Teacher Quiz Studio are unchanged.

- Grades 6-12, Language Arts and Living Books. Three progymnasmata exercises
  (narrative, refutation, thesis); the grade at which the rhetoric stage begins
  is a per-student setting, default 9, because schools disagree.
- Model first, from the student's own assigned book (no model passages are
  bundled); the opposing view stated fairly before it is answered, in
  refutation and thesis only; coaching one criterion and one question at a time,
  emphasis moving from clarity and form to reasoning to audience.
- Bede never writes the student's text; coaching writes nothing to the mastery
  record; one unfinished draft per student; `ESSAY_STUDIO_SAVE_DRAFTS` can make
  drafts session-only.
- Deferred: grades 3-5, a Practice Coach hand-off, teacher-authored prompts and
  models, oral delivery and the rest of the fourteen exercises. User-facing copy
  says "built on classical writing practice" and nothing stronger until a
  classical educator has reviewed the exercises and coaching prompts; that review
  is pending.

See docs/ESSAY_STUDIO.md.

**Amended (2026-11-28, phase 2).** The owner's phase 2 brief settled the
following; three items await a ruling and are marked.

- Grades 3-5 write their own fable, story or description in Essay Studio,
  each after reading a model (the fable first told back). Behind a parent's
  readiness confirmation (`essay_ready_to_write`); not yet ready means
  narration in the ordinary lessons. Narration is not an Essay Studio
  exercise.
- One placement ladder (fable, story, description; narrative, refutation;
  refutation, thesis). The grade sets the starting rung; a rung is secure when
  accepted as secure on two different days; support level and rung come only
  from accepted readings; the parent's override always wins.
- On finishing, Bede proposes a reading, pending until the parent accepts,
  edits or rejects it. Only accepted or edited domain ratings reach the
  existing composition update; grades 3-5 omit synthesis. No score,
  percentile, benchmark or timed task is shown to anyone.
- Ruling pending: argument domains in a separate "argument" mastery row; one
  accepted essay per student per day counts; the exact wording of the revised
  invitation prompt and the grades 3-5 coaching opening (not in the brief's
  text; builder wording stands in).
- Archive is the parent's usual action; Delete is separate and confirmed.
- Ratings are words everywhere a person sees them (not yet, developing,
  secure); numbers exist only on the way into the existing update. A day is a
  calendar day in the household's time zone, and a decision applies once even
  under a double click.
- The classical model map (progymnasmata, trivium, Charlotte Mason narration,
  Adler's Paideia; the Classic Learning Test as context only) is in
  docs/ESSAY_STUDIO.md with its departures, and awaits a classical educator's
  review.

**Amended (2026-11-29, refinement pass).** The owner's refinement brief:
Secure maps to 4.5 (Not yet 2, Developing 3) because at 4 a run of approved
Secure pieces settled below the 0.80 "secure" cutoff; the argument blend takes
decimal scores. The diagnostic package is unchanged by Essay Studio (a
`services/diagnostic/activity.py` source name added in phase 2 was reverted,
and a test reads the git diff against main and fails if an Essay Studio change
also touches `services/diagnostic/`). The composition vector is not a record of
what a parent approved, since narration updates it too; the parent's record is
Essay Studio's own Decided list (day, words, edits, whether it counted). Still
open for the owner: the two-step Delete token (it changes one existing test's
call), a per-student saved time zone, and the text of the invitation prompt and
the grades 3-5 coaching opening.

## 49. `[PRODUCT]` Three deployment profiles, and what each may reach

**Status:** closed

**Decided (2026-11-30, owner).** Every running Bede is one of three deployment
profiles, held by `Settings.deployment_profile` (`core/config.py`):

- `product`, a family's own Bede, the default when `BEDE_DEPLOYMENT` is unset;
- `public_demo`, set only by `render.yaml`;
- `school_pilot`, a school's own Bede under the existing pilot rules (the
  `educator` role, `BEDE_LOCATION_ID`, the local-only pilot paths).

`school_pilot` is **derived, not set**: a deployment is a school pilot when
`BEDE_LOCATION_ID` is set or `EDUCATOR_PILOT_ENABLED` is true. Those two
settings already identify every pilot and are what the pilot rules already
read, so deriving keeps today's pilot behaviour with no new line in any pilot's
`.env`, and one source of truth. `BEDE_DEPLOYMENT` accepts all three values, but
a value that contradicts those settings (a `product` with a location, a
`school_pilot` with neither, a `public_demo` with either) stops Bede at startup.

What each profile may reach (a cloud text model, a cloud voice, cloud
transcription, the local voice, email, the license server, Wikimedia images) is
listed in one place, [`DEPLOYMENT_PROFILES.md`](DEPLOYMENT_PROFILES.md), and
`homeschool-api/tests/test_deployment_profiles.py` reads that table and checks
each answer against the code, one test per profile.


## 50. `[PRODUCT]` Release freeze for the family and school pilots

**Status:** closed

**Decided (2026-12-03, owner).** After #1003 (tooltips on every icon, a distinct
Essay Studio icon) and #1004 (Shakespeare: all 37 plays, 13 sonnets, links to
the open texts) were checked against the browser journeys and merged, the owner
asked for "an overall freeze in the release so pilots can happen". This entry
is that freeze. It is a new entry, as `CLAUDE.md` asks, not a revival of
entry 45.

- **Scope.** Every merge to `main`, in every directory.
- **Baseline.** `d230fe7b7c17969c53a20fcf81e1bf76a4204bc6`, `main` after #1003 and #1004 landed. Anything
  already on `main` at that commit is the pilot release; anything later must
  qualify as an exception.
- **What may still merge.** Only a change that fits one of these, and its pull
  request says which on a line of its own (`Freeze exception: <n>`):
  1. A security fix: a dependency patch, an audit allowlist entry with its
     reasoning, or a pull request opened by `security-patch.yml`.
  2. A fix for a red `main`, or for a gate that failed because of something the
     world did rather than something a contributor did.
  3. A fix for a defect a pilot family or school found, or that the browser
     journeys, sample qualification or the repair loop found, on the frozen
     release.
  4. Documentation or register text describing the system as it already is.
  5. A revert.
- **What waits.** New features and new content, including the open pull
  requests at the baseline that are none of the above (among them #925, #984,
  #983, #991 and #994), and the curriculum integrity work proposed on
  2026-12-03 (signed content checked at startup, a lesson run with no network).
- **What it does not change.** `site/` and `demo/` changes still need the
  owner's explicit sign-off, exception or not. No guardrail moves: the
  constitution, safeguarding, consent, privacy, security, the K-12 rules and
  the refusal to measure a child's faith stand as they are.
- **Exit.** The owner lifting the freeze in writing, which records the pilots'
  outcome or the reason. Review it on 2027-01-15 if that has not happened.

**Why it is recorded and not enforced.** As entry 45 found, nothing makes a
merge to `main` impossible (entry 41), so a test could only check that this
text exists, not that the freeze held. The exception line in each pull request
is what a reviewer checks.

**Contextual safeguarding (#1035).** Implementation, branch pushes, and
existing automatic non-production previews are authorized for this scoped
change. Merge and production deployment are authorized after the recorded
acceptance requirements pass. Sample tests must not send real alerts or
modify production learner data. The privacy-only change does not implement
the requested contextual decisions. Recipient safety and institutional
reporting require reviewed policy; configuration alone does not establish
recipient eligibility. This note does not lift Pilot HOLD or change any
existing safeguarding rule. See `SECURITY.md` for the route inventory and
overlapping unmerged work.
**Amendment (2026-12-11, owner): music enrichment.** The owner granted, in
writing in the working session, a named exception for music enrichment: the
composer rotation and catalogue, links to public-domain recordings, and a Music
Practice round. Pull requests in this set say `Freeze exception: music
enrichment (owner, 2026-12-11)` and may merge during the freeze once their
checks pass. The freeze is not lifted, and no guardrail is relaxed. This
replaces an earlier 2026-12-04 amendment that numbered a sixth exception on the
strength of an owner message the repository could not confirm; that wording is
withdrawn, and the other items it named stay as they were. The recording links
carry that line too: `demo/` mirroring is approved for them, `site/` is not.

**Amendment (2026-12-08, owner): the learning-evidence coverage items.** The
owner lifted the freeze, in writing in the working session, for one named set
of changes, each to merge once its checks pass. Pull requests in this set say
`Freeze exception: 4 — owner lifted the freeze for the learning-evidence
coverage items (2026-12-08)`. The set is:

- the assessment methods document and the evidence coverage report (#1033,
  merged), with the owner's ruling that narration is never scored in Morning
  Time, Scripture and Saints & Catechism;
- marked 9-12 reading quizzes counting toward the high-school reading areas,
  with 9-12 spelling recorded as intentionally not assessed (owner reversal
  the same day; #1034);
- Logic, history and geography past K-2, picture study, music for 9-12, Latin
  and Greek, the three grade 8 courses (Movement & Health Literacy records
  health knowledge only, never fitness, the body or effort), and K-2 listening
  comprehension and spelling;
- recording when an answer was shown and whether an answer was spoken, typed
  or drawn, which waits for a separate owner decision because it stores new
  data about a child.

Two conditions came with the lift. Answers checked in code (the practice
rounds) ship on. Estimates built from Bede's own judgment of a lesson answer
ship switched off for the pilot behind one setting,
`NEW_EVIDENCE_ENGINES_ENABLED`, because no cut point has been reviewed by an
educator and a family on `make update` would otherwise see new, uncalibrated
rows mid-pilot. `site/` and `demo/` lines for these items still need the
owner's sign-off and are held as one batch. Nothing else in this entry
changes.

The same exception covers the demo mirror of Music Practice (grades 3-8, the
demo's work record only). `site/` is not part of it.

**Amendment (2026-12-13, owner): Catholic devotions.** The owner asked that
Bede align with Marian prayers of intercession and novenas to Jesus when a
parent or child selects Catholic, and that Morning Time follow the child's
local time of day. A freeze exception that ships in 1.0 (owner confirmed
2026-12-13/14). `services/devotions_catalog.py`: verbatim public-domain
prayers (Salve Regina, the Sub tuum, the Angelus, the Christmas novena), English
only because no Spanish source could be opened, for a Catholic `faith_tradition`
in Morning Time and Saints only, byte for byte unchanged for everyone else. One
optional `TutorRequest.local_hour` (the device hour at session start) was added
so the Angelus hours can be told from the three coarse buckets. Nothing is
tracked: no counter, tool, table or ledger row, and a novena's day is the
calendar date alone. The constitution is untouched. **Shipped scope and limits.** English only for the new prayers: Salve Regina,
Sub tuum, Angelus, the Christmas novena, the three litanies, and Rosary guidance
(15 traditional mysteries plus the Luminous titles in our own words). Spanish
sessions get only the existing verified Spanish Hail Mary and Memorare and a note
to use the family's own prayer book; this is not a Spanish feature. The Sacred
Heart and Holy Name novenas ship (Lasance 1904, cleaned from two scans; English
only). Divine Mercy: the Chaplet (1958 edition) and the Divine Mercy Novena — daily intentions with the Chaplet (nine intentions in Bede's words, then the Chaplet) are implemented in #1065 (entry 61). Further Spanish text waits on a professional native-speaker translation (`docs/translation/SPANISH_DEVOTIONS_BRIEF.md`; `SPANISH_DEVOTIONS`
stays empty until a text arrives with its translator, reviewer, date and rights
record). Worth knowing: the 1844/1899 texts are in "thee/thy" wording, and the
hour-to-prayer mapping, closing-prayer choice, litany-by-month choice and
invitation wording are Bede's own design choices.

Gating (owner, 2026-12-13): the devotions need both conditions, Saints &
Catechism in the saved plan AND a Catholic `faith_tradition`; either alone
enables nothing (the demo has every subject, so there the selection decides).
The opening and closing prayer also follow the device hour for a Catholic
family in Morning Time and Saints. Three litanies from the same 1899 book were
added (January, May, June). Not included: Sacred Heart, Holy Name and Divine
Mercy novenas (no text with a reuse basis opened; Divine Mercy provisional),
Spanish text for the new prayers (provisional: none with a clear basis found).

**Amendment (2026-12-26, owner): where a lesson stopped.** The owner's words:
"Put the held lesson fixes in but close out any new features outside of this
unless any pilot requests it. I authorize this exception." Two fixes ship in
1.0. A child's own session, or one ended by Log out, saves where the lesson
stopped: only Bede's last lesson question, never for a faith subject or a
prayer, safety or error line, nothing when the child said nothing, and only
with consent and learner access. A saved conversation no longer misses the next
subject's opening line. Nothing else new is added; a later feature needs a
pilot's request. What is still missed is listed in
`docs/release/KNOWN_LIMITATIONS_1_0.md`.

**Freeze lifted for two items (owner, 2026-12-30, in writing):** page uploads in
Ask Bede, reusing Practice Coach's upload checks, and a weekly parent report in
Progress that the parent adjusts through Ask Bede ("First in the next PR" and
"part of Progress/Diagnostic measurement now"). Everything else stays frozen.

**Today's plan: freeze exception awaiting the owner's confirmation.** A change
that lets a parent set one day's order, focus lines, their own off-screen
activities and a note to the child (docs/PARENT_SETUP.md, "Plan today") is a
new feature. No written owner exception for it is recorded here yet. It must
not merge until the owner confirms one in writing; this note does not confirm
it. It changes no scoring, record, time limit or safety check.

## 51. `[PRODUCT]` The moderation check fails closed

**Status:** closed

**Decided (2026-12-05, owner).** "A moderation timeout, malformed result, or
unavailable service must not be recorded as a clean safety result or release
unchecked generated content. The system should enter a bounded,
understandable fallback state." Until this ruling `services/moderation.py`
failed open: any failure returned `flagged=False`, the turn reached the tutor,
and the record could not tell an unchecked message from a clean one. The
campus pilot route (`routers/pilot_tutor.py`'s `_classify_local`) already
failed closed; the household tutor now matches it.

- **Unchecked is its own result.** A timeout (the 3-second budget), a provider
  error, or a reply that is not exactly `{"flagged": bool, "categories":
  [str], "confidence": low|medium|high}` is `status="unavailable"` with a
  `reason`, `flagged=None` and `should_block=True`. A damaged reply is no
  longer coerced into a low-confidence pass.
- **Nothing is generated from it.** `routers/tutor.py` stops the turn before
  the tutor is called, so no reply is produced from a message that was not
  checked. The app resends earlier messages as history and only the newest is
  classified, so the unchecked message is also removed from later turns'
  history (`services/moderation_fallback.py`, by digest, 30 minutes).
- **Bounded, understandable fallback.** The child sees a fixed line in the
  session's language asking them to try again in a moment. After three
  unchecked messages in a row for the same learner (`STREAK_LIMIT`) the line
  says checking is not working and asks them to let a grown-up know. A
  classified message ends the streak.
- **Recorded as unchecked.** `AuditEvent.MODERATION_UNAVAILABLE`
  (`reason=<timeout|error|malformed> streak=<n>`, never the message) and
  `AuditEvent.AI_BACKEND_FAILURE` (`cause=moderation_<reason>`), whose pooled
  rule emails the parent after three in ten minutes.

**What this costs.** A local model that answers the classifier slowly or out
of shape now stops lessons rather than letting them through unchecked. That
makes the classifier's latency and format compliance part of entry 20's model
evaluation.

The 3-second limit is the setting `MODERATION_TIMEOUT_SECONDS` (default 3.0,
1.0 to 20.0, passed through compose). A local-model install measures the
classifier's time and raises it if needed; it never switches the check off or
passes a message that timed out (`docs/PROVIDER_ADAPTERS.md`).

**Not changed here.** Picture checks (`services/content_screen.py`) and the
campus route already failed closed. Essay Studio and the parent sandbox did
not run this classifier; entry 54 closes that.

`tests/test_moderation.py`, `tests/test_moderation_router.py`; each guard was
verified by breaking it.

## 53. `[PRODUCT]` Emailing the session notes is off unless chosen

**Status:** closed

**Decided (2026-12-05, owner).** "Session-note emails: off by default for new
configurations; safety-alert settings independent and unchanged; preserve
explicit existing user choices." The end-of-session notes describe a child's
lesson and leave the computer for Resend, so sending them is a choice, not a
default.

- `SESSION_NOTES_EMAIL_ENABLED` (default false, passed through compose).
  `POST /tutor/email-summary` refuses with 403 `session_notes_email_off`
  before any summary is written, and `GET /tutor/email-summary/enabled` tells
  the summary screen whether to offer the form (on only with the setting and
  Resend both configured).
- **New configurations get it off.** The setup wizard and `setup.sh` write no
  line for it; both keep every `.env` line they do not decide, so a family
  that turned it on keeps it on a re-run. An installation that used the form
  before this setting existed made no explicit choice and now has it off until
  it adds the line.
- **Other alerts are unchanged.** The security and backend-failure alerts (and,
  until it was removed on 2026-12-28, the safeguarding alert) read `PARENT_EMAIL` and Resend as before and never
  this setting.
- **Keep everything on this computer** forces it off.
- The public demo keeps its one notes email (`render.yaml` sets it true).

`tests/test_session_notes_email.py`, `TutorSession.notesEmail.test.tsx`; each
guard was verified by breaking it.

## 54. `[PRODUCT]` Essay Studio and the test chats run the lesson's safety check

**Status:** closed

**Decided (2026-12-05, owner).** "Close the unreviewed safety-check bypass;
trace who can use each route, what content reaches it, which safeguarding
behavior applies; route-level tests including checker timeout/failure
behavior; don't assume adult-facing surface needs the same response wording as
a child lesson."

| Route | Who | What reaches the model | Before | Now |
| --- | --- | --- | --- | --- |
| Essay Studio coaching | a child, the demo | the essay's own words | safeguarding regex | regex and classifier; unchecked is a 503 ("could not look at your essay just now"), a blocked draft gets the child's redirect, a self-harm flag the safeguarding path and alert |
| Essay Studio reading for the parent (finish, ask again) | a child finishing, a parent | the finished essay | safeguarding regex | regex and classifier; unchecked or blocked makes no reading (the parent can ask again) |
| `/sandbox/chat` | a parent with SANDBOX_PIN | the parent's message | nothing | regex and classifier, adult wording |
| `/sandbox/educator-chat` | a teacher (passkey) | the teacher's message | safeguarding regex | regex and classifier, adult wording |
| `/sandbox/demo-chat` | anyone with a demo code | the visitor's message | safeguarding regex | regex and classifier, the child's wording |

- **One check, five routes** (`services/safety_gate.py`): the deterministic
  check, then `classify_child_message`, failing closed as in entry 51, with the
  same `MODERATION_UNAVAILABLE`, `MODERATION_FLAGGED` and `AI_BACKEND_FAILURE`
  events (`surface=<route>`, never the text).
- **Wording follows the reader.** A child (Essay Studio, the demo chat) gets
  the lesson's own lines: the redirect, the safeguarding line, and the bounded
  fallback that asks them to let a grown-up know after three unchecked
  messages. A parent or teacher testing Bede is told what a child would have
  seen in a lesson and why, the check's failure in plain words, and the 988
  line in case the words are their own. No alert is sent for an adult's own
  test message.
- **Not added:** the adversarial policy engine, which the test chats exist
  partly to probe, and which cannot steer Essay Studio's cleaned one-note
  coaching.

`tests/test_safety_gate_routes.py` drives every route through the real
classifier with a timeout, a provider error and a damaged reply; each guard
was verified by breaking it.


## 56. `[PRODUCT]` Observed recitation and essay work feeds mastery only through the educator

**Status:** closed

**Decided (2026-12-07, owner).** The owner ruled on a design for per-session
observations in Orator's Studio, Shakespeare practice and Essay Studio. The
design itself is kept outside this repository. Rulings, with the corrections
made the same day:

1. **Adult screens only.** The Orator's Studio ruling of 2026-12-03, "help,
   never a verdict", is amended for adult screens only. It stands for the
   child: no level, score, estimate or verdict on the child's screen, in the
   demo, or in any export a child can open. An adult sees the passage with
   each word marked said, missed, swapped or added, the aids used, the mode
   (spoken or typed), the criterion, and a proposed level labelled as a
   proposal. The child's attempt is never shown, because it is never stored:
   audio and the spoken or typed attempt stay on the never-stored list.
   Essay observations may sit beside text Essay Studio already keeps.
2. **A named freeze exception to entry 50, not a lift.** Scope: mastery
   traceability, meaning the per-session summary of code-checked answers
   across subjects (plus recitation and essay), the Mastery area's link back
   to source sessions, the adult observation view, and the demo. Demo changes
   need the owner's sign-off before they are published. A session is
   organised around mastery goals; the 2-hour session budget is a ceiling,
   not the measure of the day. Phase 1 starts once its request (files, tests,
   rollback) is on record, and each later phase is checked against this
   scope.
3. **The educator.** In a family install, the parent or guardian with admin
   rights. In a school, the assigned teacher; an administrator may view and
   reassign but never confirms on a teacher's behalf. In a school, the
   school's data authorization is a precondition: nothing is stored before
   it, the feature stays off for that school, and only the per-session
   summary of code-checked answers remains. Every decision records who made
   it, when, and whether the proposal was changed.
4. **Two recitation mastery areas, one view.** Shakespeare practice and
   Orator's Studio stay separate, each with its own evidence trail; evidence
   from one never feeds the other. One Mastery view lists both. Merging is
   revisited after validity checks show the rubrics agree. This ruling gates
   phase 2.
5. **Weight and calibration, provisional.** A confirmed observation counts at
   0.5, equal to the teacher-marked quiz weight. An unconfirmed observation
   counts 0; an edited one enters with the educator's value. The estimate
   stays labelled as calibrating until 5 confirmed sessions per skill. Neither
   number is validated; both are revisited after the agent-run agreement
   check and again after real educator review.

6. **Morning Time hands off to mastery time (owner direction, same day).**
   Morning Time is open discussion only: a prayer, a verse, a hymn or a poem
   touched lightly, never a lesson in depth, because depth there takes time
   from mastery. Once its opening is done, Bede encourages, and never forces,
   a move to the first subject in today's plan tracked toward a mastery
   outcome, named in code, and moves only on the child's yes. A question that
   needs depth is carried to the subject where it belongs. Nothing about
   Morning Time is scored, and the hand-off records nothing. This extends the
   poem finish line from #1024 and sits in phase 1 under ruling 2.

**Measurement limits.** Every observation is computed in code with no model
call. The essay word-sequence count uses spelling and mechanics rules only
(a word list, sentence capitals and end punctuation, a word written twice);
grammar and usage stay with the educator. Nothing names or measures timing,
speed, delivery, expression, enjoyment or talent, and prayer and devotional
Scripture never produce an observation. Each published standard the design
cites is checked against the publisher's current document before any outside
use.

**Phases.** 1: recitation observations shown to the educator, the
cross-subject session summary, and session references for the Mastery trail,
with nothing feeding mastery. 2: confirm, edit or reject, feeding the two
recitation areas (depends on ruling 4). 3: essay session measures beside the
existing proposed reading. 4: validity checks and adjusted cut points and
weights.

**Phase 1 request.** Behind one setting, `MASTERY_TRACE_ENABLED`, default
`false`; off, nothing is written and Bede behaves as before. Backend:
`core/config.py`, `core/database.py` (a `recitation_observations` table under
the student key), two new services (`recitation_observations.py`,
`session_summary.py`), `services/diagnostic/activity.py`, the Orator's
Studio, recitation, K-2 practice, map practice, diagnostic and tutor
routers, `student_deletion.py` and `student_export.py`, plus
`docker-compose.yml` and both `.env.example` files. App: `OratorsStudio.tsx`,
`RecitationPractice.tsx`, their API modules, two new Progress cards,
`TutorSession.tsx`, `api.ts` and both locale files. Demo (sign-off needed):
the Orator's Studio mirror the parity test requires, and a session summary
held in page memory only. Docs: this entry, `CLAUDE.md`,
`docs/PARENT_SETUP.md`, `docs/DATA_RETENTION.md`, and a new inventory row in
`docs/COPPA_READINESS_TEMPLATES.md`. Morning Time: `services/ai_service.py`, `services/poetry_catalog.py`. A
grown-ups' session view, labelled by who decided each row, on Progress and
in the demo. Tests: new
`test_recitation_observations.py`, `test_session_summary.py` and
`test_session_reference.py` and `test_morning_time_handoff.py`, component tests for the new cards and the
summary block, a scan that no child screen shows a level, and a demo test
that the summary is never sent or stored; each verified by breaking it.
Rollback: switch the setting off; or revert, leaving the new table with
encrypted rows that Delete all data still removes until a follow-up drops it.

**Further rulings, the same day.**

- **The demo.** The Orator's Studio change is mirrored into the demo copy on
  the phase 1 branch, unpublished and behind the setting. The demo's
  per-session view for grown-ups is a design only, not yet authorized to be
  built or published, and authorizes no timing or production-behavior
  change.
- **Missed answers.** The work ledger keeps its refusal of missed answers.
  The session summary shows answers right on the first try and after a hint,
  and a next step for each skill worked.
- **Lesson check-ins: a known exception.** Bede noting a skill during an
  ordinary lesson moves mastery on model output alone, at a confidence Bede
  chooses. That stays unchanged and outside phase 1, as the one recorded
  exception to "no mastery change from model output alone". It keeps its
  "Bede's judgment" label wherever an adult sees it, and the
  educator-decision guard is scoped to observations. A separate proposal
  follows phase 1.
- **Morning Time.** The hand-off above is inside the exception on its stated
  conditions, and does not broaden the exception beyond them. Morning Time
  stays 20 minutes.
- **Cited standards.** The NAEP and fluency-rubric figures the design first
  cited stay withdrawn. A standard is labelled unconfirmed until it is
  checked on the publisher's own page.
- **Word sequences.** The rule-checked word-sequence design is approved.
- **Sequence.** Phase 1 begins on its own branch once the owner confirms the
  exception list. No merge, publication or deployment is authorized by this
  entry. Renumber this entry at merge if another lands first.

## 57. `[PRODUCT]` Approved local model and runtime versions, verified before use

**Status:** closed

**Decided (2026-12-07, owner).** The policy below is adopted: approved model
and runtime identities, verified before use, with the last known-good
installation preserved. Implementing it in the installers is a separate,
minimal scope that is not yet authorized and needs a written freeze exception
(entry 50); until then the installers behave as described under "As built
today".

**Policy.** Bede uses approved model and runtime versions, verifies
them before use, and preserves a working installation when verification or an
update fails. This governs the home, educator and tutor installs. It is not a
prerequisite for model metadata retrieval or the comparison diagnostic run,
which go ahead under their own approvals.

**As built today.** `packaging/unix/install.sh` and
`packaging/windows/Setup-Bede.ps1` pull a model by its tag and never check a
digest, so a repointed tag would be accepted. Ollama itself is not pinned: the
Linux installer runs Ollama's install script, and the Mac and Windows installers
download the current desktop app, which updates itself. Only
`local-model-compare.yml` pins Ollama's version and the full model digests.

**Requirements.**
1. **Staging first.** A new model is pulled into a separate staging store by a
   Bede-run Ollama on a temporary loopback port. The installer checks that the
   manifest's SHA-256 equals the approved pin, that it lists exactly the
   approved layers, and that every file hashes to its own name. Only then are
   the files added to the live store, with no existing file overwritten, and
   `.env` names the model. A new runtime is checked against its release
   checksum the same way before it replaces anything.
2. **On mismatch, refuse.** The new artifact is not activated, the staging
   store is removed, and the adult is told what failed and what to do next
   (try again later, or contact support with the short code shown). The
   existing model and the shared model store are never deleted or edited.
3. **Last known-good.** The approved digest in use is recorded beside `.env`.
   An update that fails leaves that model and runtime in place and running. If
   the known-good model no longer matches its own pin, Bede does not use it: it
   stops before any lesson and says so, rather than tutor with unverified files.
4. **Who manages Ollama.** A Bede-managed Ollama is one the installer installed
   and recorded as such. An owner-managed Ollama is any other one. For an
   owner-managed one, Bede never installs, replaces or reconfigures Ollama,
   never changes its update setting, and only reads its model store. If the
   approved model is missing or does not match, Bede shows the exact name and
   digest and leaves the pull to the owner. A model the owner names
   (`--model`) is recorded as owner-chosen and unverified, never as approved.
5. **Separate claims.** A digest match means *integrity*: these are the bytes
   that were approved. It does not show *provenance* (the registry publishes
   no publisher signature, so the pin trusts what the registry served when it
   was read), *behaviour* (that is the qualification run's job), or *privacy*
   (that is `core/offline_boundary.py` and the deployment profile). No screen
   or document may call a verified model "safe".
6. **The network boundary, stated plainly.** "Keep everything on this
   computer" restricts the connections the Bede API process opens. It does not
   block the computer's other traffic: Ollama, Docker Desktop, the browser,
   the operating system and Ollama's own updater are outside it. Bede adds no
   firewall. Pulls happen only when the installer or an approved update runs.
7. **Schedule.** Full verification (every file re-hashed by the host
   installer) runs at install, at each approved update, and when the adult
   presses **Check the AI files**. At each Bede start, the launcher compares
   the manifest's SHA-256 and file sizes with the recorded pin, which takes
   seconds; a mismatch blocks lessons and offers the full check. Recovery is
   the same in every case: keep the known-good install if it verifies,
   otherwise stop with the next step named. No other periodic scan.
8. **Separate from the qualification work** (`ollama_model_metadata.py`, the
   comparison diagnostic), which keeps its own approvals.

## 58. `[PRODUCT]` Whether to offer an online version for families

**Status:** deferred · until: the owner lifts the release freeze (entry 50) and asks for an online family offering again

**Deferred (2026-12-07, owner).** No online family offering, and no hosting or
new infrastructure work. It is not to be added to avoid resolving local
qualification. The analysis below stays as the starting point.

**The question.** Some parents may want Bede without running it at home. Bede
today is a family install on the family's own computer. The only online
instance is the public demo, an evaluation that keeps a visitor's entries for
at most 6 hours and closes on 2026-12-31 (`docs/marketing/PUBLIC_DEMO_CLOSURE.md`).
There is no online version a family can keep its records in, and
`docs/DEPLOYMENT_PROFILES.md` (entry 49) has no profile for one.
(2026-12-30: that date is now January 15, 2027; see entry 78.)

**What stands in the way, as built.**
1. **A standing ruling.** Entry 46 makes every product install local-only for
   voice and transcription, and boot refuses cloud voice or transcription
   outside `BEDE_DEPLOYMENT=public_demo`. An online version needs either a new
   ruling permitting cloud AI, voice and transcription for children's lessons,
   or hosted local servers (Kokoro, Whisper, a local model) run by us.
2. **One household per deployment.** A deployment has one parent identity and
   one shared `CHILD_PIN`. Serving many families from one server is a rebuild
   of identity and data separation. One server per family works with today's
   code.
3. **Hosted sign-in is half-built.** `HOSTED_PROFILE` makes the server require
   a parent second factor and approved child tablets, but the app does not
   handle either refusal yet, so turning it on breaks sign-in
   (`docs/COPPA_READINESS_CHECKLIST.md` C-22, C-23).
4. **COPPA, with us as the operator.** Open: per-feature provider approval with
   expiry (C-09), proof that providers neither store nor train on child data
   (C-10), a retention bound for hosted child data (C-21, counsel sets it), a
   completed breach runbook and a practice run (C-30), and whether the recorded
   consent method is sufficient (counsel).
5. **Capacity and cost.** One API process per deployment, measured passing at
   10 concurrent lessons in a browser (`docs/CAPACITY.md`). A family on cloud
   AI costs us per lesson, which no current price was set against.
6. **Selling it.** Checkout is not live (plans are inquiry-only), and entry 50's
   freeze holds new features.

**Options.**
- **A. Do not offer it now.** Keep the family install as the product; revisit
  after the pilots (entry 50's review date, 2027-01-15). No work.
- **B. One hosted server per family.** Reuses today's code. Needs: the ruling
  in item 1, finishing C-22 and C-23 in the app, an approved provider list,
  counsel's answers in item 4, backups and deletion run by us
  (`docs/COPPA_OPERATOR_PROFILE.md` §4), and a price that covers AI and hosting.
- **C. One shared service for many families.** Everything in B plus the
  identity and data-separation rebuild in item 2. Largest; not before B is
  proven.

**What this entry does not change.** The family install stays local-only, entry
46 stands until the owner rules otherwise, and the public demo still closes on
its date. Nothing here is built, priced or published.

## 59. `[PRODUCT]` The local model lineup for a 24 or 32 GB Mac mini, and the order it fails over in

**Status:** closed for the lineup and the failover order; **open** for "qualified for release" (below)

**Decided (2026-12-11, owner).** Bede's local model for a 24 or 32 GB Apple
Silicon Mac mini is three pinned models, tried in this order, one at a time:

| Model (role) | Weights | Licence |
| --- | --- | --- |
| `gpt-oss:20b` (primary) | 12.8 GiB | Apache-2.0, plus OpenAI's gpt-oss usage policy |
| `ministral-3:14b` (second) | 8.5 GiB | Apache-2.0 |
| `gemma4:26b-a4b-it-qat` (failback) | 14.6 GiB (with its image projector) | Apache-2.0 |

If the primary fails for any reason that is about the model (not found, would
not load or out of memory, no answer in time, an empty reply), the second is
tried, then the third. `OLLAMA_MAX_LOADED_MODELS=1` stays, so a fallback swaps
the loaded model.

**Why Ministral 3 14B is the second.** The owner asked for "the Mistral
comparable model". The closest in size, `mistral-small3.2:24b`, has 14.1 GiB of
weights alone; a 24 GB Mac lets the GPU use roughly 16 to 18 GiB (an estimate,
not measured), which leaves too little for a long lesson. `ministral-3:14b`
(8.5 GiB) fits both sizes with room. `mistral-small3.2:24b` is recorded as a
noted alternative, not pinned.

**Amended (2026-12-13, owner; entry 63):** the shipping model is `gpt-oss:20b`
alone. The second and failback models stay pinned for comparison and are not
installed or configured.

**What is pinned.** Every digest and size is in
`homeschool-api/data/approved_local_models.json`, copied from what the registry
returned (Actions run 48708764299, `local-model-drift.yml` print mode, manifests
only), never typed. `local-model-drift.yml` now also checks all three each week,
read-only, beside the comparison's two. Entry 57's rules apply: a digest match
proves integrity, not provenance (the registry publishes no signature), behaviour
or privacy.

**What is built.** `LOCAL_LLM_FALLBACK_MODELS` (ordered, comma separated; needs
`LOCAL_LLM_MODEL`; empty is today's behaviour exactly) makes the local adapter
try the next model before any of the reply has gone to the child. It never
leaves the local server and never reaches a cloud provider. The parent's AI
provider status says which model is answering. The installers do not write the
setting yet: that needs a written exception under entry 50 and entry 57.

**Not decided here (legal).** The gpt-oss usage policy, as read on 2026-12-11,
is one sentence asking users to comply with applicable law; it lists no
prohibited uses and says nothing about children. Whether it affects a
children's tutoring product is for counsel. The registry's licence layer for the
Gemma QAT tag is 10174 bytes, not the 11358 bytes of the Apache text in
`gemma4:26b`; Google's own cards say Apache-2.0, and that layer's text has not
been read.

**Open: qualified for release.**
- **needs:** each model measured on the Mac mini at 24 GB and at 32 GB with the
  diagnostics (memory with a long lesson, time to first word, a model swap, the
  Spanish probe, and the time the moderation check takes on each model, which
  sets `MODERATION_TIMEOUT_SECONDS` (3 s by default, adjustable since entry 51;
  the check now fails closed, so a slower fallback model that exceeds it stops
  a lesson on "try again". Raise it on the Mac). None measured yet. Nothing is qualified, and no screen or
  document may say it is. The 1.0 release stays held until it is.

## 60. `[PRODUCT]` The first Locuto capability: a proposal-only message draft

**Status:** closed

**Decided (2026-12-07, owner).** Register `PrepareUserReviewableSendDraft` as the
first and only capability in `services/locuto_ipc/capabilities.py`, and add a
static, clearly labeled "Locuto preview" to the public demo. The owner gave
explicit sign-off for both, as entry 50 requires for `demo/` and for features
while the release freeze stands. Entry 50 is not lifted by this entry.

- **What it does.** A parent selects a few messages in Locuto and types an
  instruction. Bede returns one proposed draft, in the parent's voice, for the
  parent to read, edit, and send from Locuto. Nothing here can send, store, or
  call another tool. The schema is exactly `bede-ipc-spec.md` §5.1 in the Locuto
  repository: input `{conversation, instruction, excerpt, max_words}`, output
  `{draft}` and nothing else.
- **Containment, each with a test** (`tests/test_locuto_draft_capability.py`):
  inference only through `resolve_local_only()`; a missing or unreachable local
  model is `Unavailable`, never a fallback; the input schema is closed and
  bounded and is checked before any model call; selected text is data inside
  tags it cannot close; the word limit is enforced in code; an output over
  `max_response_bytes` is an `Error` with no body.
- **The listener stays off by default.** Entry 60 does not change the `locuto`
  compose profile or `LOCUTO_IPC_ENABLED=false`. No paired Locuto exists to call
  it, Locuto's own compliance review (its `agents.md` §6) is open, and the
  socket-ownership fix stays deferred. Turning it on by default is a further
  decision.
- **Not authorized here.** A pilot; Locuto's measurement requirement (packet
  12); any second capability, each of which needs its own spec on Locuto's side
  and its own entry. Three guard tests that pinned the registry empty now pin it
  to exactly this one capability.
- **The demo preview is removed (amended 2026-12-31, owner).** The static
  "Locuto preview" this entry added to the public demo is no longer part of it.
  The capability and the listener are unchanged.
- **Rollback.** Remove the registry entry and `draft_capability.py`, and restore
  the three guard tests to assert an empty registry. The listener being off
  means nothing needs migrating.

## 61. `[PRODUCT]` Catholic source content: reuse basis, not hosting site

**Status:** closed

**Decided (December 2026, owner).** The owner's three messages,
quoted exactly as written and in order. They replace the earlier paraphrase of
this entry, which is removed; where anything else in the repository restates
them differently, these words govern.

> Catholic source content does not require a separate permission request or owner sign-off merely because it is Catholic, devotional, or hosted on a publisher's website. Public-domain texts, texts covered by an applicable licence, and texts with another documented lawful reuse basis may be included without obtaining additional written permission. This supersedes any earlier blanket permission-request requirement for Catholic content in this or future releases. Evaluate the specific wording, translation, and edition—not merely the website hosting it. A website copyright notice does not, by itself, establish ownership of an underlying public-domain prayer. Equally, a traditional prayer's age does not establish that a modern translation is public domain. Do not label permission "granted" when no grant exists. If the reuse basis remains unresolved, record that uncertainty and use an established alternative rather than treating every prayer as requiring correspondence. Source accuracy, attribution and applicable licence terms remain in force. Catholic track/selection gating and release scope are unchanged.

> Prefer public-domain Catholic texts and texts with an existing licence or standing permission covering Bede's actual use. Do not seek additional written permission when an established basis already covers that use. Attribute each bundled text by title, author or translator where known, edition/date, source URL, page or section, and reuse basis. Preserve any required notices and attribution in the distributed application or accompanying materials as well as the repository, where the applicable terms require them. Do not classify a text as restricted merely because the hosting website has a general copyright notice. Equally, do not classify it as freely reusable merely because it is publicly readable or lacks an express permission warning. Where the source explicitly requires written permission for the intended reuse, comply with that requirement or find another independently established source. Do not mark permission granted without evidence. For Divine Mercy, continue targeted research into the complete novena's specific wording, translation, publication history, and any applicable standing grant. Keep tag preparation moving in parallel, and resolve all open queries to prepare for the release edition.

> Apply it per text, translation, and edition. Keep source authenticity, transcription accuracy, reuse basis, and pastoral review separate. Do not mark any of those verified solely because another has passed. Divine Mercy remains required for this release. Continue the targeted source and standing-permission research while preparing the tag and release packet in parallel. Do not substitute a summary, link, or newly composed prayer for the required complete novena. This policy does not alter the Catholic-selection-plus-Saints-in-plan gate, eligible-subject restrictions, language rules, or no-tracking requirement. It also does not authorize sending a permission request or claiming an unresolved reuse basis is established.

**How the code and docs carry it (factual notes, not part of the quotation).**
Each bundled text has an attribution record (`ATTRIBUTIONS` in
`services/devotions_catalog.py`, and `homeschool-api/third_party/CATHOLIC_DEVOTIONS_SOURCES.md`,
which ships in the image). `docs/CONTENT_CONTRIBUTING.md` 6b gives each text four
separate statuses (source authenticity, transcription accuracy, reuse basis,
pastoral review) and infers none from another. Pastoral review is recorded as
"not required (owner standing rule)" and is never a gate. The permission-record
gates in `services/devotions_catalog.py` (`DIVINE_MERCY`, `SPANISH_DEVOTIONS`)
stay, so a text whose basis rests on a grant is added as data only with a
complete record. The complete nine-day Divine Mercy novena is required for this release (the Divine Mercy Chaplet is a second, separate required release item) and its reuse basis
is unresolved; what has been researched is in `docs/CONTENT_CONTRIBUTING.md` 6b.

**Scope note and owner acceptance (2026-12-13 UTC (December 12, 10:32 PM CST); outside the quotation).** The Divine Mercy
Chaplet and the Divine Mercy Novena — daily intentions with the Chaplet are two separate 1.0 deliverables, both implemented in #1065. The
owner accepted the nine-day format on 2026-12-13 UTC (December 12, 10:32 PM CST) as the complete novena deliverable for 1.0:
each day's intention in Bede's own words, checked against two independent sources, followed by
the Chaplet using the 1958 text; Good Friday through the Saturday before Divine Mercy Sunday.
This supersedes any earlier requirement to include the Diary's daily prayer wording. The
Chaplet's basis is the 1958 edition recorded in `docs/CONTENT_CONTRIBUTING.md` 6b (a reasoned
basis, not a certainty); the novena's intentions are Bede's own words. Product boundaries:
Catholic selection and Saints & Catechism in the saved plan; offered only within Morning Time
or Saints & Catechism; verified text in the session's language only, never an English fallback
in a Spanish session; an invitation, never pressure or a promised outcome; Bede never asks for
private intentions; no tracking or scoring of prayer. The request to the Marian Fathers
(`docs/permissions/DIVINE_MERCY_PERMISSION_REQUEST.md`) is archived, unsent, not needed for the accepted 1.0 format; the acceptance changed the required format and did not establish rights in the excluded Diary translations.

**Amendment (2026-12-13, owner).** If a child or parent, Catholic or not, asks to
pray or to learn the Chaplet of the Divine Mercy or the Rosary, Bede should not refuse.
Bede is given the verified words in Morning Time, Scripture & Bible Study and Saints &
Catechism for every family, and how it responds is its own judgement under the
constitution: "Nothing static, his judgement is dynamic but based on his
constitution." No fixed behaviour rule is added to the prompt. Only the unasked
invitation stays limited to a Catholic selection with Saints & Catechism in the plan.
Found on the public demo, where Bede answered "I can't pray alongside you" for lack of
any text; implemented as `prayers_on_request_note` (`tests/test_prayers_on_request.py`).
The same session showed a second defect: asked about the novena in Scripture & Bible
Study, Bede moved on to Living Books. The `suggest_next_subject` tool no longer invites
leaving a subject because the conversation "belongs" elsewhere, and the Novena's nine
intentions are among the verified words given there.

**Amendment (2026-12-13, owner).** Two further defects from the public demo: a requested
novena was turned into a lesson, and Bede announced a "Novena to the Holy Face of Jesus" it
did not hold. Every bundled novena is now given on request on any day, with how a novena is
prayed (the Sign of the Cross, the opening prayer, that day's part, waiting until the person
is ready), and Bede is told never to name or begin a novena or prayer it does not hold. The
Holy Face novena is added from the owner's sources: the 1887 *Manual of the Archconfraternity
of the Holy Face* (public domain), on request only. The owner chose to include this in 1.0 on a
new release candidate (option B).

**Amendment (2026-12-14, owner).** Evening prayers on request, in any subject: "Use a short set
of verified evening prayers, each text from a public-domain source with its attribution, as was
done for the novenas: a simple Night Prayer- not invented derived from source; the Guardian Angel
prayer; a short evening examination (“what was good today, where did I fall short, thank
God”). Let Bede offer them when asked in any subject, not only the three faith subjects, without
ever starting a lesson around them. Keep the standing rules: nothing about prayer is counted or
scored, it's prayed rather than taught, and a Spanish session gets Spanish texts only where a
verified one exists." Built in `services/devotions_evening.py` from Gahan (1844) and Lings
(1899); see `docs/CONTENT_CONTRIBUTING.md` 6b.


## 62. `[PRODUCT]` The computer a family install is built for

**Status:** closed for the hardware target; **open** for the local model that meets it (below)

**Decided (2026-12-13, owner).** Quoted exactly as written:

> Remember, we are targeting up to 32GB of memory on a machine, we don't expect a machine to have less, and enough space, at least 20GB capacity available on an I7 quad processor or more capable host.

Read as: a family install is built for a computer with **32 GB of memory**
(no smaller machine is expected), **at least 20 GB of free disk space**, and a
**quad-core Intel Core i7 or better**.

**What follows from it (factual notes, not part of the quotation).**
- The local model has to run on that floor, which may have no graphics card
  the model can use, so the model is chosen for that machine and not for a
  larger Mac. The 48 GB Mac mini measurements in
  `docs/release/RELEASE_RECORD_1.0.md` section 4 are faster than the floor and
  are informative only.
- Bede's images and the model together must fit in 20 GB. Entry 59's three
  models (12.8, 8.5 and 14.6 GiB of weights) do not fit together, so a floor
  machine holds one model, not a failover chain.
- `packaging/unix/install.sh` and `Setup-Bede.ps1` still choose a model by
  memory tiers below 32 GB and pick `mistral-small3.2:24b` at 48 GB and above.
  Matching the installers to this target is part of choosing the model.

**Open: the local model for this target.**
- **needs:** the owner's choice of one model, measured on a 32 GB machine at
  this floor (time to first word for Bede's largest first turn and for a
  follow-up, memory, and the disk space with Bede's images). Entry 59's
  "qualified for release" stays open until then, and the 1.0 release stays held
  until it is.

---

**Amended 2026-12-13 (owner): the 32 GB measurement no longer holds 1.0.**
"Lift the measure on a 32GB computer, as we don't have one available at the
moment in a Mac." This replaces only the hold in the last bullet above. The
family computer this entry names is unchanged, and Bede has **not** been
measured on it: every model measurement for 1.0 is from a 48 GB Apple silicon
Mac, so nothing may say that 32 GB, 24 GB or an Intel processor is tested.
Entry 59's "qualified for release" stays open. Measuring on a 32 GB machine
remains to be done when one is available.

## 63. `[PRODUCT]` One shipping model: gpt-oss:20b, with Kokoro

**Status:** closed for the choice; **open** for qualification

**Decided (2026-12-13, owner).** "Keep the shipping model only the highest
performance pinned open weights with Kokoro." Asked to settle the scope, the
owner chose: machines under 24 GB keep the smaller models they had; the change
goes into 1.0 now, lifting the release freeze (entry 50) for it; and the Qwen
installer option is removed.

- A 24 GB or larger Apple silicon Mac, or a 20 GB+ NVIDIA card, gets
  `gpt-oss:20b`, with no fallback models. Every other size is unchanged.
- "Highest performance" is read as the best of the pinned models on the
  measurements of 2026-12-13, not the fastest: `gemma4:e2b-it-qat` answered
  sooner and called no tool.
- Bede's voice is Kokoro, as before (entry 46). Nothing changes there.
- An existing installation keeps the model it already uses.
- **Pictures.** `gpt-oss:20b` takes text only. On a computer that gets it, with
  no other provider configured, Bede cannot read a child's drawing or lesson
  photo. The models it replaces could (`mistral-small3.2`, `ministral-3`).
- **Not qualified.** `gpt-oss:20b` did not pass Run 1 on `eb72ded8` (a tool
  call in 1 of 4 first turns; 37 to 45 s to the first word, none in Spanish),
  it has not been run on a 24 or 32 GB Mac, and in the API session test its
  safety check often exceeded `MODERATION_TIMEOUT_SECONDS` (3 s), which stops
  a lesson. That setting is unchanged here.
- The gpt-oss usage policy question in entry 59 is still for counsel.
- This makes a new release candidate: the installers are rebuilt and Run 1 and
  the Mac checks repeated.

**Amendment, 2026-12-13: a second model for pictures (candidate).** Owner: "We
need another model that does photos and music, specially that is open weight.
Prepare that candidate with the release."

- `LOCAL_LLM_PICTURE_MODEL=gemma4:12b` (Apache 2.0, the license Ollama ships
  with it) reads pictures; `gpt-oss:20b` still teaches. The content check is
  answered by the picture model; a lesson turn gets its description, written
  under the constitution. Empty changes nothing.
- **Placed by default, not offered** (owner: "No opt in, default only for best
  model placement"): the Mac installer pulls and sets it on Apple silicon with
  48 GB or more, beside `gpt-oss:20b`. Smaller Macs, Linux and Windows get no
  picture model, so `gpt-oss` there still cannot read a picture.
- **Lesson turns** (owner: "further optimize model runs before shipping"):
  a local model is offered only the
  tools the app accepts in that subject. On the 48 GB Mac, over 30 diagnostic
  turns each: 15 right with the old settings, 24 with low thinking, 28 with
  low thinking and the shorter list, and no empty reply in either. Cloud providers are unchanged.
  A second 30 turns through the committed code, with Kokoro speaking, got 25
  right: 4 of the 5 misses were a hint where praise was due, and no turn saved
  math skill evidence.
- **The parent's switch** (owner: "There has to be some toggle-able reasoning
  switch"): low is the default, with a 500 to 2,000-token limit as each call
  sets it. Parent Setup offers medium ("Think longer about each reply"), per
  child, off by default, with a 2,000-token limit. Medium was made the default
  for a time ("Medium should be the default as well"). The owner then set low
  for this candidate (2026-12-13: "Keep low as the lesson default for this
  candidate"). The math check stays at medium.
- **Both measured.** Over 30 turns each with every tool: low 26 right, median
  first word 1.5 s; medium 24 right, 4.8 s; high 19 right, 22 s and 5 empty
  replies, so high is not offered. With the shorter tool list and Kokoro
  speaking, 30 turns each in one run: medium 29 right, median first word 4.7 s
  and first sound 6.5 s; low 28 right, 1.9 s and 3.8 s; none empty. Both had
  replies of 16 to 20 s. One run of this size does not separate them on
  correctness.
- **Slow replies fall back to low** (owner: "If Bede's aware of the lesson turns
  being slower, switch to low reasoning mode (suggested)"): where a parent chose
  medium, after two replies in a row that take over 8 s to start, that sitting
  uses low (`services/lesson_pace.py`). Opening turns are not counted.
- The two loaded models took 27.5 GB with a 32k context. Measured only on a
  48 GB Mac.
- **Not measured on entry 62's target.** Entry 62 (the same day) builds a family
  install for 32 GB and a quad-core i7 or better, and holds 1.0 until the model
  is measured there. Every measurement here is from a 48 GB Apple silicon Mac,
  so none of it meets that condition.
- **Music is not covered.** `gemma4:12b` and `gemma4:e2b` heard speech but not
  tones: neither told rising from falling notes reliably, counted them or
  named a tune.
- **Math progress on the local model.** `gpt-oss` saved no math evidence in any
  measured turn. After a household math reply is sent, the exchange is now asked
  about in a separate, constitution-led call, and code keeps only a listed skill
  and outcome, at medium. Code, not the model, decides that a right answer after
  help is `hint_dependent`, and records nothing for a hint request or "I don't
  get it". The grade's skill list is authoritative: addition is not on grade 3,
  so those two written cases expect nothing. 20 of 20 written exchanges and 12
  of 12 held-out hint cases matched (the hint cases were 6 of 12 before the fix;
  one non-answer was fixed after first scoring them). About 5 s after the reply.
  Owner: "Medium seems like a great benchmark to get to the targets required."

---

## 64. `[PRODUCT]` Play It Back: a melody the child plays or sings, checked in code

**Status:** closed for building it; **open** for qualification with real voices and instruments

**Decided (2026-12-13, owner).** Asked whether to build a "play it back" melody
exercise into 1.0, with the app recording the child, pitch detection hearing
the notes and code checking them: "Yes, and a slight gamification nod to
getting it right! That relieves the dopamine response for music lovers." A
named exception to the release freeze (entry 50).

- Grades 3-12, Art & Music in the plan, opened from Bede's Music Practice card.
  Not in the public demo.
- Pitch detection (`librosa`, already a dependency) hears one note at a time.
  Code compares the notes, any octave. No model hears, judges or words it.
- The reward is in the round only: each note lights as it is matched, and a
  right melody gets a short fanfare and sparkle. No score, streak or timer.
- **Nothing is recorded about the child**, since Bede does not score musical
  talent. The recording is checked as audio, read in memory and dropped.
- The written-music round (Music Practice) stays silent, as before.
- Tried on generated tones only.

## 65. `[PRODUCT]` Lesson reasoning is chosen reply by reply; a checked answer outranks the model

**Status:** closed for the design; **open** for qualification on the 32 GB family computer (entry 62)

**Decided (2026-12-13, owner).** "Implement adaptive reasoning. Start new
sessions at low for a responsive opening. Move to medium for substantive
teaching ... Do not require a failed child-facing reply before moving to
medium." And: "Treat discovery feedback as a major correctness defect." This
replaces entry 63's "low for this candidate".

**Which level (`services/reasoning_policy.py`), highest first:**

1. A sitting whose replies have been slow stays at low
   (`services/lesson_pace.py`: two replies in a row over 8 s to start).
2. The parent's "Think longer about each reply" switch: medium for every reply.
   It outranks the per-turn choice below. It does not outrank the slow guard,
   which the owner asked for where medium was chosen.
3. Otherwise, from the turn: low for an opener, a greeting, moving about or a
   plain acknowledgment ("yes" only after "ready?"); medium for an answer, a
   child who asks for help, a drawing and any other talk.

The level is chosen before the reply, needs no failed reply, and is logged at
debug as level and reason only. The math check stays at medium.

**What an answer is owed (`services/discovery_feedback.py`).** Where code can
check the arithmetic (`services/answer_check.py`, see the amendment below), its
verdict is final: the app says it before the model speaks, a right answer never
draws a hint card and a wrong one is never celebrated. Everywhere else the model
judges, with a note on the child's message. Praise records nothing: mastery and
hint history are decided where they were.

**Amendment (owner decision, freeze exception 3): the checker gets smaller.** No
new parsing rules for more phrasings. Code decides right or wrong only when both
Bede's question is one plain sum and nothing else (a fixed lead such as "What
is" or "Cuánto es", and a fixed how-ask such as "and how did you get it?",
allowed) and the child's whole message is a plain number (punctuation and a
fixed lead such as "it's" or "es" allowed). Every story-problem, "groups of",
"each", half and double reader, and every reading of a child's reasons, is
removed. Everything else gets no verdict from code, and the model judges
(entry 71). A single letter or sign is
never decided by code to be no answer unless the question is a plain sum. A model can be wrong; this
decision accepts that rather than have code be wrong.

**Cache.** The tool list and system prompt do not change with the level or the
verdict; a local server takes about 16 s to read a lesson prompt it has not
seen.

**A tool call that cannot be used** never fails the turn: missing or "None"
arguments render no card, and an unreadable call from the model server is asked
again, then without tools, unless words are already on screen.

**Amendment (2026-12-14, owner): who may shift it, and how far.** The owner asked
to "incorporate anything adaptive ability-wise to shift model or toggle model
selection by user (student) or parent up to medium if required to shift up or
down based on their experience." With one shipping model, what shifts is the
reasoning level, and medium stays the ceiling for every path. The precedence is now:

1. The learner's own choice for the sitting (`TutorRequest.reply_depth`:
   "quicker" low, "deeper" medium), when the plan allows it
   (`SessionConfig.student_reply_choice`, default on). It outranks the slow guard:
   the learner is the one waiting.
2. The parent's "Quicker" (`SessionConfig.reply_depth`): low for every reply.
3. The slow guard, which now also shifts back up: after it drops a sitting to low,
   three replies in a row that start within 4 s return the sitting to the
   turn-by-turn choice (`services/lesson_pace.py`, `FAST_SECONDS`,
   `FAST_IN_A_ROW`; the gap between 4 s and 8 s keeps it from flipping).
4. The parent's "Deeper": medium for every reply.
5. The turn-by-turn choice above.

`reply_depth` replaces the on/off switch as Automatic, Quicker or Deeper;
`deeper_replies` is still read as Deeper and kept in step. The learner's control
is a row in the lesson's More menu, kept for the sitting only (never stored).
`tests/test_reply_depth_choice.py`, `tests/test_lesson_pace_route.py` (the real
route against a recording model server), `ReplyDepthControl.test.tsx`,
`ParentSetup.replyDepth.test.tsx`.

## 66. `[PRODUCT]` The API image no longer carries PyTorch: the speaker encoder runs in NumPy

**Status:** closed; **open** for qualification of the rebuilt installer on the physical Mac (the earlier installer evidence no longer applies to it)

**Decided (2026-12-16, owner).** "I want the size work in 1.0, which means a rebuild and a restart of installer acceptance." The family install's download was too large.

The API image was the bulk of the download (about 2.3 GB compressed). PyTorch and its dependencies were 800 MB of it, there only because `resemblyzer`, the speaker-verification library, imports torch; its `webrtcvad` dependency also made the image carry a C compiler (about 100 MB more).

* Voice sign-in only ever called `embed_utterance`, a 3-layer LSTM over 40-band mel spectrograms. `services/speaker_encoder.py` runs exactly that network in NumPy, from the unmodified Resemblyzer 0.1.4 weights stored as plain arrays (`third_party/resemblyzer/`, Apache-2.0 licence kept, source and conversion recorded in its README). The weights file is checked against a pinned SHA-256 before use and loaded with `allow_pickle=False`; any mismatch fails closed, as before.
* **Embeddings are unchanged**, so the thresholds (0.82 / 0.68) and every enrolled profile (stored with `method: "resemblyzer"`) stay valid. Measured against the original torch model on sample voices: cosine 1.0, largest difference 3e-7. `tests/test_speaker_encoder.py` keeps that equality in CI without installing torch, using embeddings saved from the original model.
* Removed: `torch` and the NVIDIA CUDA stack, `resemblyzer`, `webrtcvad` and the in-tree `webrtcvad.py` shim (the shim existed only for it), `gcc` and `python3-dev` in the image. The two lock files were pruned of exactly those packages and what only they required; every other pin and hash is unchanged.
* Not done, and why: the five Bede images were not merged into one (the bytes are the same), and optional parts such as voice were not made on-demand (that changes what the product does, not just how it ships). `deploy/demo/Dockerfile` follows the product image (a test requires it to), so the hosted demo drops torch too.
* Found on the way, fixed in the same change: with the container as production runs it (read-only, no home directory), librosa's numba cache had no writable location, so computing a voice spectrogram raised `cannot cache function ... no locator available` and voice sign-in failed closed in the shipped `c829cc09` image. `NUMBA_CACHE_DIR=/tmp/numba` (the container's tmpfs) is now set in the Dockerfile.

## 67. `[PRODUCT]` Annual is $1,999; the family page shows both prices

**Status:** closed

**Amended by entry 69 (2026-12-21):** the Family Membership is yearly only:
$1,999 a year, kept while they renew, for the first 100 families who apply and
onboard (support included for up to one year), and $2,599 a year from the
first year for every family after them, with a $999.00 deposit option. There
is no monthly offer.

**Decided (2026-12-16, owner).** "The family page needs to show both monthly
and annual." The Family Membership is **$199/month, or $1,999/year**, so paying
yearly saves $389 ($199 x 12 = $2,388), about 16%. This amends entry 10's
$2,149/year and its $239 saving. The per-child figures stay $199, $99.50,
$66.33 and $49.75, since they come from the monthly price.

- How it was reached, the same day: first monthly at 30% above the annual
  price per month ($233), then "have it stay at $199/month, not $233/month. The
  annual is $2500. This needs to reflect a discount." Twelve months at $199 are
  $2,388, so a $2,500 year would have cost more than paying monthly. After a
  brief return to $2,149, the owner set "annual is $1999" and confirmed it
  means $1,999 a year with monthly at $199.
- The family page on licensing.agnusdei.ai shows both prices whether or not
  checkout is open. While it is not open, the page says so and offers only the
  free trial. Only the annual plan has a checkout; a monthly checkout is a
  separate change.
- The Stripe annual price, when it is created, is $1,999 USD per year
  (`docs/LICENSE_SERVER_SETUP.md` section 1). None exists yet; checkout answers
  503.
- `license-server/src/routes/storefront.ts` holds the two prices and computes
  the saving. `license-server/test/routes/storefront.test.ts` checks them
  against `docs/marketing/membership-pricing.html` and fails if the yearly
  price stops being cheaper than twelve months.
- `docs/marketing/membership-pricing.pdf` still shows $2,149/year until it is
  regenerated from the HTML.

## 68. `[PRODUCT]` Post-quantum posture: no PQXDH or KEM exchange in Bede

**Status:** closed

**Decided (2026-12-19, owner).** Asked whether Bede can be PQXDH compliant or
post-quantum, the owner accepted this answer: do not add PQXDH or any KEM
exchange to Bede. PQXDH is a key agreement for end-to-end messaging, and Bede
does not do end-to-end messaging.

- **Data at rest.** Bede relies on symmetric encryption, AES-256-GCM. Grover's
  algorithm leaves AES-256 at roughly 128-bit effective strength, and Shor's
  algorithm does not apply. `docs/THREAT_MODEL.md` ("Post-quantum cryptanalysis
  of Bede's own data-at-rest encryption") and `docs/DATA_CLASSIFICATION.md`
  ("Quantum tolerance") carry the reasoning.
- **Locuto IPC link.** A local Unix-domain socket (`services/locuto_ipc/`),
  checked by peer credentials at the OS level. It has no key exchange, so there
  is nothing to make post-quantum.
- **LAN HTTPS.** Caddy terminates TLS with its internal CA (`tls internal` in
  the `Caddyfile`), and the `Caddyfile` sets no key-exchange group. On
  2026-12-19 the image that `caddy:2-alpine` resolved to (Caddy 2.11.9, built
  with Go 1.27.3) was run with the unmodified `Caddyfile`. A default Go client
  negotiated TLS 1.3 with `X25519MLKEM768`, and a client limited to X25519 and
  P-256 connected with `X25519`. So the key exchange is hybrid when the client
  offers it and classical otherwise. That result belongs to the image. The tag
  floats, no digest pins it, and no test asserts a minimum Caddy version, so a
  future pull could change it. Only the amd64 image was tested. A digest pin is
  a separate task.
- **Demo and API traffic.** It rides the hosting provider's TLS, which Bede does
  not control.
- **Message-layer work.** It belongs to Locuto. Its `SECURITY.md` ("Post-quantum
  boundary at RC1") lists what is still open there.

The two classical asymmetric uses named in `docs/THREAT_MODEL.md` (license
signing and Caddy's local CA) stay as that document scopes them.

**Depends on this.** Any copy that describes Bede as post-quantum, or as
PQXDH-compliant, is wrong against this entry.

**Amendment (2026-12-20, owner).** Two changes, both inside this entry's
ruling: Bede still adds no PQXDH and no key exchange of its own.

- **LAN HTTPS names its groups.** The `Caddyfile` now sets
  `curves x25519mlkem768 secp384r1 x25519 secp256r1`, so the hybrid comes
  first because the file says so rather than because of a default in the
  image. P-256 stays last, at the owner's direction, so devices that have not
  migrated still connect. Checked with live handshakes against the
  `caddy:2-alpine` image of 2026-12-19 (Caddy 2.11.9), amd64 only: a hybrid
  client got `X25519MLKEM768`; P-384-only, X25519-only and P-256-only TLS 1.3
  clients connected; a TLS 1.2 client with P-256 connected; TLS 1.1 was
  refused. A client that offers both X25519 and P-384 may get X25519.
  `tests/test_pq_tls_posture.py` pins the order and `scripts/check_pq_tls.sh`
  checks a running server. Caddy's own local CA is unchanged (P-256), as is
  the floating image tag.
- **Model releases carry two signatures.** `services/model_release.py`
  requires both an Ed25519 and an ML-DSA-65 signature on every release, so
  neither algorithm alone is enough to forge one. This was done before the
  owner's release key exists, so no family computer has anything to migrate.

License signing is unchanged and stays as this entry scopes it.
`docs/LICENSE_HYBRID_SIGNATURE_DESIGN.md` is a draft for review, not a
decision. Bede is still not "post-quantum" or "PQXDH-compliant": those words
stay wrong against this entry.

## 69. `[COMMERCIAL]` The 1.0 Family offer: a founding price for the first 100 families, a regular price, a deposit, and tax at checkout

**Status:** closed

**Decided (2026-12-21, owner).** The 1.0 Family Membership is a yearly
subscription for one household (up to six children, as today), replacing
entry 67's flat $1,999/year:

- **Founding families: $1,999 a year, kept while they renew.** The first 100
  families who apply and onboard pay $1,999 a year for as long as their
  membership renews. The founding price includes up to one
  year of support.
- **Every family after the first 100: $2,599 a year** (259900 cents), from the
  first year on.
- **A $999.00 deposit** may start a founding membership, with the remaining
  **$1,000** credited toward the first year. The balance is due seven days
  before the confirmed onboarding date. That is the due date only. It does not
  authorize charging a saved payment method automatically.
- Prices are shown and stored before tax. Existing subscriptions are not
  re-priced.
- **No monthly offer.** The monthly plan in entry 67 is withdrawn and is not
  shown anywhere.
- **Approved restrictions on the founding price:** a successful deposit before
  January 15, 2027, Central time (America/Chicago), with onboarding from
  January 22, 2027. Still to settle before checkout opens: how the first 100
  are counted and who qualifies, and how the limit and deadline are enforced.
- **Tax at checkout is in 1.0, under a named freeze exception to entry 50.**
  The owner granted it on 2026-12-21, and pull requests in this set say
  `Freeze exception: checkout tax`. Checkout is to calculate tax from the
  buyer's address and refuse a sale whose tax cannot be established, and it is
  to be checked in Stripe test mode on staging across all 51 jurisdictions
  before production checkout opens.
- **The tax classification is the owner's decision**, recorded with its
  evidence; no professional sign-off is required.
- **Settled separately, before checkout opens:** how the balance is requested,
  how the deposit and its tax are credited, the refund, cancellation,
  rescheduling and renewal terms, when a membership starts, and who has
  already had the founding price (trials and complimentary licences).
- **Amended by entry 70 (2026-12-21 Central time):** a founding place is
  reserved by a successful $999 deposit before the deadline, not by applying
  or by trial sign-up; a household may end its free trial early to make that
  reservation; a balance unpaid by its due date refunds the deposit in full
  automatically and releases the founding place; founding renewals use a
  dedicated recurring $1,999 price; support continues with each paid renewal. Entry 70 also sets the trial,
  reminders and money-back guarantee. Not built.
- **Not changed.** Quarterly billing stays after 1.0. The 1.0 software
  candidate (`d1cdcb97`) is unaffected; this is licence-server and checkout
  work.

---

## 70. `[COMMERCIAL]` Family trials, explicit purchase, refunds and renewal recovery

**Status:** closed

**Amended December 22, 2026 by the owner.** The following policy applies to
new family trials at the separately authorized commercial launch. Existing
subscriptions retain the terms each adult accepted. The original decision
below remains the historical record. This amendment controls where they differ.

> No card is required to start a trial. Trial expiry never initiates a charge.
> An adult must explicitly authorize the first purchase. Subsequent annual
> renewals occur only under the terms accepted at purchase.

- **Trial and purchase.** Allow one 720-hour trial per verified household
  from successful activation. Show the exact end in Central time. Keep both
  reminders. Silence, a missed notice, expiry and uninstall never authorize
  payment. After expiry, existing records remain readable and exportable.
  Replacing a device or changing email does not restart eligibility.
- **Reservation.** A trial alone reserves no place. A separate successful
  $999 deposit strictly before midnight Central at the start of January 15,
  2027 reserves one of the first 100 qualifying household places. The
  remaining trial continues. Credit the deposit toward $1,999, leaving
  $1,000 due seven days before confirmed onboarding. Retain the missed-balance
  refund, continuing founding rate, $2,599 standard rate and renewal support.
- **Guarantee.** Count 30 days from the later of completed first membership
  payment and effective paid activation. A qualifying full refund includes
  the credited deposit and applicable refundable tax. End the refunded access
  on completion. A partial refund, dispute or late failure requires review.
- **Renewal.** Measure both periods from the failed renewal due time. Continue
  lessons for seven days, then pause new lessons and retain viewing and export.
  Protect the founding rate for 30 days. Release it only after a successful
  final notice, confirmed nonpayment and clearance of Bede or provider error.
  Intentional nonrenewal ends at the paid-through date.
- **Schools.** A verified organization uses its own contracted purchasing,
  assignment, renewal and reporting rules. Household checkout grants no
  institutional rights or access to student records.

### Phase 3 verification recorded December 23, 2026

[PR #1138](https://github.com/agnusdei-ai/bede/pull/1138) implemented
household trial controls, positive payment verification, invoice-specific
refund handling and renewal recovery on its review branch.
[Commit c94d865](https://github.com/agnusdei-ai/bede/commit/c94d865dbb04b9f787593f45424117b95391b1c0)
passed all nine GitHub Actions workflows, including the
[backend](https://github.com/agnusdei-ai/bede/actions/runs/51284427512) and
[frontend](https://github.com/agnusdei-ai/bede/actions/runs/51284427590)
regression suites. Local results included 732 licensing tests across 47
files, both TypeScript checks, 75 isolated checks and 160 targeted backend
tests. These counts describe different runs and overlap. The final backend
correction aligned a test with the existing audit privacy contract while
retaining the parent notification assertions.

The application tests used SQLite, signed test events and isolated provider
and mail substitutes. The earlier Stripe sandbox transactions tested pre-tax
mechanics separately. No live charge, production deployment, release acceptance
or Phase 4 execution is recorded here. The verified identity binding, legacy
account mapping, migration 0011 rehearsal, staged webhook and cancellation
verification, and tax decisions remain outstanding. Checkout stays closed.

### Original decision and implementation notes as of December 21–22, 2026

**Decided (2026-12-21 Central time, owner).** The owner first ruled the trial,
reminders and guarantee at about 18:00 Central, then approved the policy
package below the same evening. These are owner decisions, not proposals.
This amends entry 36 and entry 69.

- **The trial.** A household starts the free 30-day trial with a card on
  file. It lasts exactly 30 × 24 hours from successful activation, and its
  exact end is displayed in Central time. No
  payment is taken during the trial. The licence server decides when the
  entitlement ends; the application's existing documented offline and grace
  behavior is unchanged.
- **Conversion.** If the household has not cancelled when the trial ends, it
  is charged its annual price, plus tax. The standard price is $2,599 a year;
  a qualifying founding household's price is $1,999 a year, paid through the
  deposit and balance below. Whatever price an automatic conversion will
  charge is disclosed before the household authorizes it.
- **Founding places.** A successful $999 deposit before the approved deadline
  reserves one of the first 100 qualifying household places. Trial sign-up
  alone reserves nothing. A household may explicitly choose to end its trial
  early and enter the paid founding reservation. The deposit is credited
  toward the $1,999 annual membership, leaving $1,000 due seven days before
  confirmed onboarding.
- **An unpaid balance refunds the deposit automatically.** If a household
  that paid the $999 deposit has not paid the $1,000 balance by its due date,
  set by the onboarding process, the deposit is refunded in full
  automatically and its founding place, if it holds one of the first 100, is
  released for another household. (Owner ruling, 2026-12-21 Central time.)
- **Founding renewals.** A qualifying household keeps $1,999 a year while it
  renews continuously, through a dedicated recurring founding price (subject
  to engineering verification), not the once-only $600 coupon.
- **Reminders.** One goes seven days before the trial ends. The final one goes
  at 9am Central on the last eligible business day that still gives at least
  one business day's notice. Business days are Monday to Friday in Central
  time (the owner's earlier answer), excluding observed US federal holidays. A reminder is a notice, not a
  cancellation deadline: the household may cancel at any time until the trial
  ends.
- **A failed reminder delays the charge.** Sending is retried, and the full
  notice interval runs from the successful send. "Sent" means sent
  successfully, which does not guarantee it reached the inbox.
- **Two outcomes, kept apart.** Cancelling before the trial ends produces no
  membership charge (the owner's review instruction of the same evening; how
  this applies to a household that has paid a deposit is flagged below). Separately, a request within 30 days of the
  first membership charge refunds the full amount paid toward that membership,
  including applicable tax and any credited deposit: the 30-day money-back
  guarantee. Access ends when the refund completes, and a founding place is
  released, with no automatic right to reclaim it.
- **Support.** The support included in the membership continues with each
  paid renewal, with no separate support charge after year one.
- **Two guarantees.** This money-back guarantee is a different promise from the
  mastery guarantee in the FAQ and `services/outcomes_evidence.py`. Neither
  amends the other.

**Superseded.** Entry 36's no-card trial, single reminder and "nothing
auto-charges"; the notice-then-24-hours-then-card order in
`license-server/src/conversion.ts` (decision-36 era conversion design); entry
69's "first 100 families who apply and onboard" (a place is now reserved by
the deposit) and its "up to one year of support" for renewing founding
households; and, as policy, the once-only introductory discount #1119
encoded. This entry does not change #1119's code: the once-only coupon stays
in place, tracked below as an implementation mismatch, until a separately
authorized change replaces it. Entry 69
(merged in #1118) had already made the founding price $1,999 a year kept while
renewing, a substantive pricing change superseding entry 67's flat $1,999 a
year and entry 10's figures through it.

**Not specified by the owner, flagged rather than filled in:**

- **The founding deadline's boundary.** The offer stands as entry 69 states
  it: a successful deposit "before January 15, 2027", Central time. Whether
  that means before 00:00 Central on January 15 or some other boundary needs
  an explicit owner decision; this entry does not extend or interpret it.
- **When a membership starts** for a converting household and for a founding
  household (at the charge, at onboarding, or otherwise).
- **Cancelling after a deposit only:** what happens to a deposit when a
  household asks to cancel before the balance is due (an unpaid balance at
  its due date is settled above).
- **A deposit while the trial continues.** The owner's ruling on an unpaid
  balance speaks of "a $999 deposit made during the trial", while the approved
  package says no payment is taken during the trial and the deposit is made by
  choosing to end the trial early. Which applies is for the owner to confirm.
- **How a refund is requested** (the channel).
- **What "credited" means for tax** when the deposit counts toward the
  membership.
- **The wording of the disclosures** at card collection, in each reminder and
  at the founding reservation, and how cancellation is offered from each.
- **Compliance with the automatic renewal laws that apply is unresolved.**
  This entry claims no compliance and makes no professional sign-off a
  required step; the owner decides how it is resolved.

**For engineering to recommend and verify:** the dedicated founding price in
Stripe; atomic counting of founding places with duplicate protection; how the
deposit and its tax are credited at conversion; reminder delivery tracking,
retries and operator alerts; refund execution, tax reversal and repeat-safe
processing; the observed-holiday calendar and its tests; how the family's
computer follows the licence server's expiry under the existing offline
behavior.

**What this does not do.** It changes no product behavior and authorizes no
merge, implementation, deployment, Stripe change or checkout activation. Card
collection, conversion, the reminder schedule, refunds and the founding
reservation are each a separate change the owner authorizes, and checkout
stays shut until the owner opens it. Today's trial takes no card, sends one
reminder and converts nothing. The 1.0 candidate (`d1cdcb97`) is unaffected.

**Copy and code that now disagree, tracked for correction rather than
approved:**

- `site/faq/index.html`'s `#guarantee` answer ("can cancel their learning plan
  at the end of a full month") does not describe this money-back guarantee.
  It stays as it is until the trial and guarantee are built; changing it is a
  separate `site/` change with the owner's sign-off, in the same release.
- ~~The licence server's pricing and its runbook still carry the once-only
  introductory discount.~~ Corrected (2026-12-22, a separately authorized
  licence-server change under the checkout-tax freeze exception): two yearly
  Family plans, the founding price on its own recurring Stripe price and the
  standard price, no coupon and no monthly plan, in
  `license-server/src/pricing.json`, `docs/LICENSE_SERVER_SETUP.md`, the
  License Server section of `CLAUDE.md` and `docs/SOC2_PAYMENTS.md`. Checkout
  stays shut, and which plan a checkout sells is still undecided.
- `license-server/src/conversion.ts` encodes the superseded
  notice-then-24-hours-then-card order.
- The trial emails in `license-server/src/email/resend.ts` say no card is on
  file.
- The founding-price check (`introductoryAlreadyUsed` in
  `license-server/src/routes/storefront.ts`) counts any past Stripe
  subscription, so a household whose card trial was cancelled would be
  refused the founding price; under this entry a place is reserved by the
  deposit instead.

**Owner rule (2026-12-26): Bede makes up nothing that may not be true.** Where an answer rests on
fact (dates, figures, problems, events, quotations) Bede states only what is true and says when it
is not sure; imagined problems and stories are presented as imagined. This spells out, in the
tutoring rules, the constitution's "never fabricate certainty, evidence, mastery, or authority"; the
sealed constitution file is unchanged. An instruction lowers the risk and cannot remove it: in
short sample lessons on one test Mac Bede accepted fewer wrong answers with it, but still accepted
some. Nothing in the repository counts factual errors yet.

**Owner direction (2026-12-28): what a child discloses is contained.** It never locks a family out,
changes its license or asks Agnus Dei to review the household, and it is not emailed to a parent. The
alert to the parent's address was removed, not switched off. Flagged messages, trick attempts and refused
pictures no longer count toward the general alarm that emails it. Emailed session notes are paused in
code until sensitive content can be kept out of them reliably. Saved conversations and essay drafts are unchanged; audit entries and
lesson notes changed later that day (below). A school's own safeguarding contact, if it names one, is still emailed.
Bede does not provide human monitoring, emergency help or a promise that an adult will be told. School
notification, retention, legal and professional review questions stay open.

**Two touch patterns added (2026-12-28).** A person touching the child, or a friend, brother, sister, cousin
or classmate, when that child says it is unwanted, and a mention of a child's private parts being touched or
shown, now get the supportive reply (`services/touch_concern.py`). They add to the older checks, catch common
wordings only and are not a definition of abuse. Who is notified does not change. Ordinary friction, care or
a safety hold (a sibling's grab, a nurse, a hand held to cross the street) gets the same reply when the child
says they dislike it, and so do many lines quoted from a book or story. The patterns look for a touch and
words of dislike close together and cannot tell what the dislike is about, so "my mom hugged my brother and
made soup and he didn't like it" gets it too.

*What the software does by itself, as of this change.* It is not a completed safeguarding workflow:

| Where | Older patterns | The two new patterns |
|---|---|---|
| Family install | No email | No email |
| School install, lessons and essays | Emails `SCHOOL_SAFEGUARDING_EMAIL`, if set, on the first message | No email from the new patterns; recorded as `not_emailed`, and nothing is queued or reviewed. If the model also finds self-harm in the message, with medium or high confidence, the older email is sent |
| Classroom tutor (`routers/pilot_tutor.py`) | No email | No email |

It sends nothing to child-protection services or police. That describes the software only. It is not a policy
for every case and not a conclusion about whether the owner, a school or a parent must report, or how soon.
Those duties are unresolved and need legal advice.

*Kept, and not shown to a family (2026-12-28, owner).* The person a child names may be the parent. Bede's own
controls do not delete or change a safety entry, and in a family install `GET /admin/audit` leaves it out, along
with the check's own entry from the same message. A school administrator's view is unchanged. What the entry holds,
and what this does not protect against, is in `docs/RETENTION_POLICY.md`: whoever administers the computer can
still remove it. A new entry holds no words from the child, so it is not a preserved conversation.

*Writing made for a parent.* When a fixed rule matched in the conversation, or Bede gave its supportive reply, code
(`services/disclosure_privacy.py`) stops the end-of-lesson notes before the model is asked. The parent sees the
line shown whenever notes cannot be written. No resume point is saved, and a later narration record in that subject keeps its
scores without the model's words. A disclosure that no check recognized is not caught.

*Exposure that remains.* The child's words can still be in the AI model the install uses, later turns of the same
subject, a saved conversation (off by default, kept 90 days), an essay draft, backups and the records export. A
parent can read and delete the saved conversation and the draft.

*Not decided here.* How long safety entries are kept; whether any of the child's words should be preserved, and
who could read them; whether an independently held copy is wanted; and how leaving these entries out fits a
parent's right to review and delete a child's information and section 6 of the consent notice, which needs legal
advice.

*Not decided here.* Whether and when a school is told of the new patterns, and how the three rows above should
agree.

## 71. `[PRODUCT]` A two-step judge: a verdict on the answer before the reply

**Status:** closed

**Decided** (2026-12-28, owner). A two-step judge for 1.0, and: judge the
reasoning directly. Never prepare or solve answers ahead of time, no
self-check pass, no answer keys.

**Why.** A reply written in one step often agreed with a wrong answer the same
model marks wrong when that is all it is asked (grade 12 sample questions on
one test Mac: 8 of 25 wrong answers affirmed in the reply, 0 of 25 when only
judged).

**What it does (`services/answer_judge.py`).** Where the child answered a
question and code has no verdict (entry 65), one call goes before the reply to
the provider the lesson tries first, never a backup: right, wrong, partial,
open, unsure or not an answer. It carries the constitution. On right or wrong
the app says so itself and an opening sentence that contradicts it is dropped.
It writes no record, estimate or evidence. A failure, a timeout or a reply that
is not exactly the closed form leaves the reply to judge for itself.
`ANSWER_JUDGE_ENABLED=false` switches it off.

**Measured, and what changed after.** On the real local model the first build
called 0 of 135 wrong answers right and confirmed 72 of 75 and 60 of 60 right
answers. The same run marked opinions right 2 times in 5, showed the stock hint
often, and showed celebration cards that claimed a method the child never
stated. The judge is now told an opinion is never right or wrong; a bare answer
gets no celebration card; a reply with nothing to show is asked once more; hints
are told never to hold the answer; and the arithmetic checker is smaller. None
of those changes has been measured on the local model.

**What it costs.** One more model call on most turns, so a later first word.
The campus tutor receives no earlier turns, so its judge sees no question and
the app says no line there.

---

## 72. `[PRODUCT]` One Mac mini is the qualification machine for 1.0; other hardware is not benchmarked

**Status:** closed

**Decided (2026-12-22, owner).** Benchmarking hardware is not part of release
readiness. The qualification machine for 1.0 is one Mac mini: model Mac16,11
(2024), Apple M4 Pro, 48 GB memory, 1 TB storage, macOS 26.7.1. The owner's
ruling is that it is enough to qualify hardware under 64 GB. Measuring other
machines may follow the pilots.

- **No longer required for release or a pilot:** measuring the 32 GB classroom
  and 64 GB campus Mac mini configurations, and publishing a capacity figure
  for each.
- **Outside this ruling:** the 64 GB / 4 TB campus configuration is not under
  64 GB, so this machine does not qualify it.
- **Not changed:** security, disk encryption, backup and a tested restore stay
  required (`docs/MAC_MINI_BUNDLES.md`), as do the 1.0 acceptance checks on
  this machine (`docs/release/MAC_ACCEPTANCE_1.0.md`). Only measured capacity
  is quoted.
- `core.mac_bundle_qualification` stays as an optional tool. No code changes.

This extends the 2026-12-14 ruling in `docs/release/RELEASE_RECORD_1.0.md` ("No
32 GB measurement hold and no new hardware requirement") to every
configuration and to the pilots.

---

## 73. `[COMMERCIAL]` Canceling the contract in the first 30 days

**Status:** closed

**Decided** (2026-12-28, owner). A family leaves within its first 30 days with a self-service form, not
an email to us. The adult types their name, confirms "My family will not be enrolling in Bede", and
presses **Cancel my contract**. The contract is canceled, the payment is refunded in full, and no later
installment is owed. An optional question asks what we should know or improve.

**What it does (`license-server/src/billing/contract_cancellation.ts`).** The family proves the purchase
with a one-time emailed link or its license key. Opening a link or a page changes nothing. The signed form
is recorded first, then renewal is stopped and read back, then one full refund is requested. A second press
reopens the same record. The page and email say "started" until Stripe confirms the refund, and access
continues until then. The 15-minute job finishes anything interrupted and alerts the owner when a person is
needed. The 30 days are entry 70's. After them, only renewal can be canceled.

**With no activation on record,** the 30 days count from the payment, which is when the key was sent. An
installation that never checks in looks the same as one never used. After a renewal they are always over.

**Left to the owner.** A dispute, an earlier refund, or more than one paid invoice within the 30 days. The
request is kept and the owner is alerted; nothing is refunded.

**Not covered.** The two-installment founding purchase is not sold, so its refund is not built. An installed
app that does not check in with the license server does not learn that access ended. Checkout stays closed.

## 74. `[COMMERCIAL]` Self-service checkout for the $2,599 family plan

**Status:** closed

**Decided** (2026-12-28, owner). Sell the standard family plan first, $2,599 a year before tax, and make every
step automatic and self-service. A paid membership no longer needs the independent adult check. It needs three
things: a one-time code sent to the buyer's email, the buyer confirming they are an adult and the parent or
guardian, and payment through Stripe. Free trials keep the independent adult check and stay closed. The $1,999
founding price and the $999 deposit stay closed until the 100-family limit and the January 15, 2027 deadline are
enforced.

**What it does.** The buyer signs in with a code (`src/identity/buyer.ts`), which proves an email address and
nothing else. The trial code never reads it. `/account` then does everything after payment: the key, the
paid-through date, the card, an overdue renewal, and a payment that matched no order. The first 30 days follow
entry 73 and a failed renewal follows entry 70.

**Keys now last for the paid year plus 7 days.** They were signed for five years, so an installation that never
checks in would have kept working long after a membership ended. Each renewal makes a new key, emails it and shows
it on `/account`. Older keys still name the same membership. Complimentary keys are unchanged.

**Chosen here, for the owner to change.** Codes are 8 digits, last 10 minutes and allow 5 tries, with 1 a minute,
5 an hour and 10 a day for one address from one network, and 20 an hour and 60 a day from all networks, so a
stranger on one network cannot lock a family out. A stranger with many networks still could for a while; the
license key and `/cancel` keep working. One network can have codes sent 30 times an hour and 100 times a day to
all addresses together, so a school sharing one network could reach that. A sign-in lasts an hour. One email address is one family. Cards only. The
renewal notice goes out 30 days ahead. A payment that matches no order can be refunded by the family after 10
minutes. Ending an overdue membership ends access at once and voids the unpaid bill. Stripe starts the new year about an
hour before it charges; turning off renewal in that hour ends the membership then, with no charge. A family can turn renewal back on from `/account` until the paid year
ends. If Stripe cannot be reached after a family asks to end a membership, the request is kept and finished
within minutes of Stripe answering. The 7 days after a failed renewal are kept even if Stripe gives up sooner. A renewal paid
partly or fully from account credit counts as paid. A renewal payment that does not match gives no year: the
family can refund it, which ends the membership. If the membership has already ended, it is refunded without
asking. A disputed payment is left to the bank. Member emails are retried until they are no longer true. An offline installation keeps
working until its signed date after a refund.

**Ships closed.** Production lists no plan to sell, so checkout answers 503. The settings that open it are in
[`LICENSE_SERVER_SETUP.md`](LICENSE_SERVER_SETUP.md), "Open the $2,599 checkout". It has been tested against a
mock Stripe only.

## 75. `[PRODUCT]` Bede runs on its own Docker Engine, never Docker Desktop

**Status:** closed

**Decided** (2026-12-29, owner: "remove Docker desktop, as we are using the Docker engine instead. if this requires
repackaging with the installer, so be it"; 2026-12-30: "Zero docker desktop can ship with this product"; 2027-01-01,
a standing order: "Docker desktop is no longer part of the installation and release", because "we cannot redistribute
Docker Desktop cross-platform as part of Bede's distribution"). Bede never downloads, opens, asks, uses or requires
Docker Desktop, on any computer. Its installers bring Docker Engine themselves, in a small Linux environment that
belongs to Bede. **This is not an option to bring back:** `homeschool-api/tests/test_bede_engine.py` fails when a file
outside this record and the dated test records names it.

**What was in the repository** (checked 2027-01-01, every commit on every branch). No Docker Desktop file was ever
stored here, and no release was published. Earlier installers downloaded it from its maker onto the family's own
computer; that code is removed. Past commits are not rewritten: they hold code, never the program, and every test
result and approval names a commit that rewriting would erase.

**Chosen here, for the owner to change.** On a Mac the virtual machine is Colima, with every part pinned by SHA-256 and
downloaded once (about 500 MB) rather than packed into the installer. It can see only Bede's folder. It starts
when the Mac's owner signs in. It takes up to 6 GB of memory, or 8 GB on a Mac with 24 GB
or more.

**Classroom access keeps its one-address rule.** macOS refuses port 443 on a single network address to an ordinary
program, so launchd listens on the chosen private address and hands connections to Bede on loopback. Publishing on
every address would have been simpler and was not done.

**The engine hides a home device's address from Bede** on a Mac and on Windows, so Bede's own "home devices only"
check cannot tell devices apart there. What keeps others out is the one private address and, on Windows, the
firewall rule.

**A Bede set up by an older version is left alone** (2027-01-01, replacing the rule that it stayed on Docker Desktop).
Its records are not in Bede's own engine. Bede tells it by its own files: anything a finished setup or a backup leaves in
its folder, without `.bede-engine`. Setup, opening, backing up, restoring and removing all stop there, change nothing,
and ask the family not to delete or uninstall anything and to write to us. No other program is asked, so "could not
tell" can no longer be taken for "no records". What Bede cannot know: if that whole folder was deleted, setup starts a
new, empty Bede; the old records are not touched.

**On Windows** the engine is the official Docker Engine image, pinned by digest, run by Windows' own WSL 2 and
packed inside the installer (about 115 MB), so nothing is downloaded for it. Windows may ask for approval once, and
may need one restart, to turn WSL on. It needs Windows 10 version 2004 or later. It sees only Bede's folder and
cannot run Windows programs. Home devices reach Bede on the computer's one home address; the firewall rule admits
the local network only.

**What was checked** (2026-12-30). On throwaway computers in CI, the engines run Bede's real compose file, networks,
egress gate, database and web server, with stand-ins for the images Bede builds: HTTPS from the computer and from its
home address, the model reached only through the gate, the app shut off from the internet, and all of it again after
the engine is stopped and started. The Mac run is on an Intel Mac.

**Updates to the engine itself, open.** A new Bede brings a new `docker` command and Compose to a Mac, and carries a new
engine file on Windows, but **neither replaces the Docker Engine already running**: that lives on the same disk as the
records. Until a tested replacement exists, a security fix to Docker Engine reaches new installations only. The
replacement is the same step as the move below: seal a backup, make a new engine beside the old one, restore, compare,
and only then switch.

**Moving an older Bede, not built.** The way is a sealed backup made with the older version **before** the new one is
installed, then Restore in the new one. With the new version already installed the older Bede cannot be opened or backed
up from Bede's window, so it is done with our help. Nothing is moved without the family.

**Licenses.** The Windows installer carries the engine, so it also carries `engine-licenses.txt`: every package in it,
with its version, license and source revision, written when the engine is built. Some are under the GPL, whose source
has to be offered by whoever ships them; how Bede offers it is the owner's to settle, with counsel, before release. On a
Mac the parts are downloaded from their own projects and are not shipped by Bede.

**Not covered.** Linux already used Docker Engine. Release 1.0's frozen build is unchanged; this applies to the
next one, after a run on a real Apple silicon Mac and a real family Windows computer.
---

## 76. `[PRODUCT]` The public demo stores nothing

**Status:** closed

**Decided** 2026-12-30 by the owner: "The demo must not store any data", and it
operates differently from the core product. The public demo's database is held
in memory only, it writes no audit entry or AI usage record (so a safety match
there is not recorded), and it keeps no web access log. The child still gets
the supportive reply. Family and school installs are unchanged.

Records written before this stay in the demo's Postgres database until a
separate decision; nothing deletes them.

---

## 77. `[DESIGN]` Only one part of Bede can reach the internet

**Status:** closed

**Decided** 2026-12-30 by the owner: harden the containers "so it avoids any non local internet threats and
vulnerabilities". An installed Bede's containers have no route to the internet, except one small gate that passes
connections only to the services that family set up. Bede also answers only devices on the home network.

**A family configures nothing (owner, 2026-12-30).** What the gate opens follows from what the family already set up,
so there is no firewall, port or allow list for a parent to fill in. Bede stays an open ecosystem: Locuto's listener
and a tool server the parent names work from behind the walls with nothing else to open
(`homeschool-api/tests/test_network_walls.py`). Both stay off until turned on, as before (entry 60 for Locuto).

**Chosen here, for the owner to change.** The gate (`homeschool-api/core/egress_gate.py`) uses the API's own image
rather than a third-party proxy. It is never given a key. A family's own VPN addresses (100.64.0.0/10) count as home.
Only the API and the database jobs can find the database.

**Limits.** A hosted database needs its network opened (`BEDE_DATABASE_INTERNAL=false`, written by setup and by
`make start`), and on that install the API can reach the internet through it. A device that arrives by a public IPv6
address looks local to Caddy, because Docker hides it. A child's tablet still fetches picture-study images from
Wikimedia itself. The public demo runs elsewhere and is unchanged.

---

## 78. `[PRODUCT]` The public demo stays open through January 15, 2027

**Status:** closed

**Decided (2026-12-30, owner):** "extend the demo to January 15th". The demo closes at the end of that day in
Central time (`2027-01-16T06:00:00Z`), as it was going to on December 31, 2026.

**Supersedes** the December 31, 2026 closing date wherever this register gives it (entries 46 and 58). Those entries
keep their original words as the record. Nothing else about the demo changes.

**Still open.** Zero data retention and the Mistral training switch were to be confirmed before the demo closed. No
confirmation is recorded, and two more weeks of the demo do not settle it
([`VENDOR_DATA_FLOW.md`](VENDOR_DATA_FLOW.md)).
