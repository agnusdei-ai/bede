# Release close-out, 2026-12-01

Candidate: `main` at `476627548cbaabce5777688d40f15126db33830f`
(merge of #980, "Lesson header and More menu", 2026-12-01 06:25 UTC).

## The owner's release criterion

"A parent can set up a lesson, a child can participate without a blocking
obstacle, and the parent can review useful evidence of what the child
understood."

Must resolve before release: a failure that prevents a core learning journey;
a confirmed security or privacy issue; controls that cannot be reached or
operated; a deployment that does not contain the accepted build; misleading
learning, availability or pricing claims.

## Verdict

**READY.** The owner named `476627548` as the release candidate. The
cross-platform browser journeys were the one missing piece of evidence, and
they passed on this exact SHA: run 46662206239, all five jobs green
(observed, not reported by a builder). Every part of the owner's criterion is
now covered by a passing check on the candidate; see the mapping below.

No must-resolve item is open. The `frontend-dependency-audit` gate is red on
the candidate because of advisories that are not reachable in what families
run (see Dependencies). They are fixed after the candidate by #985, which is
not part of this release. The FAQ cancellation wording is in #983, awaiting
the owner's review.

## What passed on the candidate SHA

| Check | Run / job | Result |
| --- | --- | --- |
| Production deployment regression: wizard-end-to-end | run 46590280183, job 142446252817 | PASS |
| Production deployment regression: full-stack-boot (licence ACTIVE, tablet trust page, runtime roles, Postgres backup/restore recovers lost data, "keep everything on this computer") | run 46590280183, job 142446365175 | PASS |
| compose-config-validation | job 142446146392 | PASS |
| homeschool-tutor-tests (lint, type-check, vitest) | run 46590280114, job 142446245865 | PASS |
| demo-tests | job 142446245915 | PASS |
| license-server-tests | job 142446245945 | PASS |
| FAQ reader release gate (copy/PDF, Firefox, WebKit) | run 46590280100 | PASS |
| CodeQL (JavaScript/TypeScript, Python) | run 46590280170 | PASS |
| Python lint, nomenclature, main provenance audit, dependency evidence (SBOM) | runs 46590280222, 46590280212, 46590280213, 46590280132 | PASS |
| Live site security headers (push and scheduled) | runs 46590280092, 46592035095 | PASS |
| Cross-platform browser journeys, dispatched on `476627548` | run 46662206239: macOS desktop (Chrome, Edge, WebKit, Firefox) job 142694538703, 7 min; Windows desktop (Chrome, Edge, Firefox) job 142694539074, 9 min; macOS mobile (WebKit, Chromium) job 142694539101, 5 min; Ubuntu boundary, including a phone at 200% text (Chrome, Firefox, WebKit) job 142694539219, 16 min; Ubuntu desktop (Chrome, Firefox) job 142694539220, 6 min | PASS |
| Workers Builds: bede (site and demo pages) | check run 142448384124, Version ID 2259905f-203c-4264-939d-78e897e7e505 | PASS |
| frontend-dependency-audit | job 142446245969 | **FAIL** (see Dependencies) |

## What is NOT RUN on the candidate SHA

- **Backend regression tests** (`api-tests`, `dependency-audit`,
  `lockfile-freshness` and the rest). The workflow's change filter did not
  fire: no file under `homeschool-api/` or `render.yaml` changed between
  `8ac6e37c7` and the candidate. On `8ac6e37c7` every job passed
  (run 46554644216, `api-tests` job 142326685747, `dependency-audit` job
  142326685665). The backend tree is identical, but the run is not on this SHA.
- The publication gate script was not run from this sandbox; the Workers
  build that runs it succeeded on the candidate.
- The live sites (agnusdei.ai and the demo) could not be fetched from this
  sandbox.

## Journey-to-criterion mapping

| Part of the criterion | Covered by | On the candidate |
| --- | --- | --- |
| Parent sets up a lesson | wizard-end-to-end + full-stack-boot (install, licence, stack); browser journeys (parent sign-in, Parent Setup save); homeschool-tutor-tests (ParentSetup component suites) | Install path PASS; browser journeys PASS (run 46662206239); component tests PASS |
| Child participates without a blocking obstacle | browser journeys (child sign-in, session start, lesson turn, practice, essay, no horizontal scroll, all platforms); homeschool-tutor-tests and demo-tests (components in jsdom) | Browser journeys PASS on all five platforms, including a phone at 200% text (run 46662206239); component tests PASS |
| Parent reviews useful evidence | browser journeys (Practice Coach review and approve, essay reading accept); `api-tests` (diagnostic summaries, work ledger, evidence routes) | Browser journeys PASS (run 46662206239); `api-tests` NOT RUN on this SHA (PASS on `8ac6e37c7`, same backend tree) |

## Dependencies

GitHub reports 3 open Dependabot alerts; the repository's own npm gate
reports 5 on the same lockfile. All are in `homeschool-tutor/package-lock.json`.
The demo, license server and Python lockfiles have none (`dependency-audit`
passed on `8ac6e37c7`; the npm gate reports 0 for demo and license-server).
`.github/audit-allowlist.json`'s `npm` list is empty.

| Package and version | Advisory | Severity | Ships | Reachable | Fixed version | Smallest fix | Classification |
| --- | --- | --- | --- | --- | --- | --- | --- |
| react-router 8.3.0 | GHSA-2rq8-3rm6-2w8f, DoS via route-manifest expansion during SSR document rendering | high | App bundle | No. The app renders on the client with `BrowserRouter` (declarative mode); there is no server rendering. | 8.5.1 | Lockfile bump to 8.5.1 (inside the declared `^8.3.0`) | Documented limitation; fix recommended |
| react-router 8.3.0 | GHSA-qhgm-jj2j-75wj, prototype pollution in the vendored turbo-stream deserializer | high | App bundle | No. turbo-stream decodes framework-mode single-fetch data; declarative mode never calls it. | 8.5.1 | Same bump | Documented limitation; fix recommended |
| react-router 8.3.0 | GHSA-mjj8-rxh9-q8f5, XSS in server-rendered meta-refresh redirect HTML | moderate | App bundle | No. The meta-refresh document is produced only by server rendering. | 8.4.0 | Same bump | Documented limitation; fix recommended |
| cross-spawn 7.0.6 | GHSA-ghv9-86vm-4v8m, command injection on Windows when spawning batch files | critical (npm audit) | Build tooling only, via `@capacitor/cli` → `@ionic/utils-subprocess` and `eslint` | No. Runs on a developer machine during `cap sync`/lint with arguments we author; not in any bundle or image. | Not determined from this sandbox (no Dependabot alert; the advisory API is out of scope here) | Upgrade if a fix exists, else allowlist with this reason | Documented limitation |
| glob 14.0.3 | GHSA-qxr8-q827-836c, `ignore` patterns lack the brace-expansion limit | moderate | Build tooling only, via `@capacitor/cli` → `rimraf` | No. Patterns are ours, at build time. | Not determined from this sandbox | Same as above | Documented limitation |

The gate is red on `main` because these advisories were published after
`8ac6e37c7` (where the same gate passed). Per the repository's rule a red
audit means upgrade or record why it is unreachable; deleting the gate is not
an option. The react-router bump is a lockfile-only change.

## Deployment state

- **Render demo API** (`srv-d98o4dtaeets73f7btgg`): live deploy
  `dep-dc72930jo6nc73b1it50` is at `8ac6e37c7` (#977), finished 01:37 UTC.
  No backend file changed between that commit and the candidate, so the
  running API contains the accepted backend build.
- **Cloudflare site and demo pages** (`Workers Builds: bede`): built
  successfully on the candidate `476627548`, completed 06:30 UTC.

## Claims on the public pages

- The homepage no longer says "public beta through October 31, 2026". On the
  candidate, `site/index.html`, `site/homeschool/index.html`, the FAQ and
  `demo/public/launch.html` all say the demo beta ends December 31, 2026,
  which is still in the future. The FAQ states it is not a launch date.
- No published price was found; the FAQ says pricing is sent on request.
- For the owner to review (not edited here):
  - `site/faq/index.html` "Can homeschool families cancel their learning
    plan?" says families "dissatisfied because their learning outcomes have
    not been achieved can cancel ... at the end of a full month." That reads
    as cancellation being conditional on a reason, and monthly, while the
    plan of record (`docs/PAYMENTS_AND_CANCELLATION.md`) describes
    cancellation without a condition and an annual membership.
  - `site/index.html` and `site/homeschool/index.html`: "Families begin with
    30 days at no charge." The trial term is 30 days in code; with the public
    offer inquiry-only, confirm the trial is actually being offered through
    inquiries.
  - `site/privacy/index.html` says "Last reviewed 2026-10-20" while the demo
    Privacy Notice was updated 2026-11-30.

## Documented limitations (accepted by the owner)

- The subject name truncates on a phone at 200% text.
- Orator's Studio moves into More on short screens.
- The speed row stacks at large text sizes.
- Spanish strings are pending native-speaker review.
- The live demo speed-row check was not run from this sandbox.
- The dependency findings above, as classified.
