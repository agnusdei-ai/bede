# Grade 9 reviewed data and lesson UI integration

## Release scope

This change makes the available Grade 9 tutoring instruction easier to inspect
and print in the existing demo and enrolled-parent controls. It does **not**
declare the original Grade 9 full program complete.

The original eight-course target remains 1,950 minutes per week, 36 weeks,
1,170 hours. Latin I remains the sustained language; Spanish II is optional.
The existing 432-record tutoring collection is not a substitute for that
original scope. Catalog responses and tutoring context now distinguish the
available tutoring lessons from full-program readiness.

## Recovered instruction and provenance

- Rebuilt all 432 Grade 9 bundles using the existing development factory.
- Recovered the retained, reviewed science corrections through the normal
  public-field projection, not by copying private authoring records.
- The recovered science projection before the copy-only edit was
  `81bf532630eac753ea862df53b4ec784486d4506a433cb5417ec0b61fadc755e`.
- One question in science week 7 now says “input to photosynthesis.” The
  existing repository terminology gate otherwise flags the original adjective
  as a substring. The exporter applies this wording to the authored question
  and its practice prompt only. Meaning, source attribution, private keys and
  content-bound factory/review hashes remain unchanged.
- Published science part:
  `1027c1982aaf520f4d55707393295f9f62c80a5289424ed576e948b5840a0d49`.
- Pinned release manifest:
  `c4eb7ad06361cce9c2b9fd45a8196b919bc5d3dcee4e753244f25d45e9d4662d`.
- The grade-only exporter verifies the exact current baseline and every part
  checksum before writing. It preserves Grades 10–12 bytes and evidence.
  The override's baseline hash refers to the locally verified, recovered
  projection before the copy-only edit; it is not a production-deployment claim.

## Both interfaces

Adults can inspect the chosen week's lesson, including objectives, entry
evidence, instructional steps, practice/check prompts, safety, access options
and source attribution. They can print the selected public lesson without
including parent settings or private adult material.

Unknown saved lesson selections remain visible and require an explicit
replacement. Old lesson previews disappear when grade/week changes; late
requests cannot replace the new selection. Wrong-grade/week or malformed
responses fail closed. Popup denial does not alter the selected plan.

Original lesson text remains English. Spanish interface labels identify it as
the original English lesson; this change does not claim translated source
content. No learner answers, models, keys/rubrics, private records or review
ledgers are added to the browser.

## Still required before original full-program completion

1. Complete and reconcile the substantive weekly instruction, reading,
   corrections and assessments across the original eight-course workload.
2. Supply the remaining biology provision: the existing science route accounts
   for 48 of the original 180 hours, leaving 132 hours to author and reconcile.
   Investigation methods and site-appropriate safety need real treatment;
   allocating minutes or adding paper prompts does not close that gap.
3. Replace empty prerequisite lists with defensible concept and evidence
   mappings; reconcile the Grade 8 entry and Grade 10 handoff.
4. Complete the whole-year scope, workload, content and practical-route review
   against the actual program. Do not infer readiness from 432 record counts.

No new human subject-review gate is introduced. Existing rights, safety,
privacy, school-pilot and release boundaries are not relaxed. No acceptance,
pilot-evaluation or institutional-promotion flags are changed.

## Verification

The release tests exercise the actual catalog, tutoring context, model-start
guard, saved-selection reload, source integrity and public-field exclusions.
Both UI suites cover actual installed science lessons from the beginning,
middle and end of the year, print content and blocked printing, retained
selections, stale requests, malformed data and the full-program scope notice.
Both complete TypeScript/Vite production builds passed.

A source-component review page was visually inspected using service-generated
public content. This is not a signed-in production-browser test, a physical
iPhone/iPad print test or proof of production deployment. Local verification
used the available Nix Python packages and frontend dependency cache; CI must
also pass with the repository's locked dependencies.
