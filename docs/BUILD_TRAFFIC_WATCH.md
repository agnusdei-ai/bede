# Watching what our builds contact

A poisoned package usually gives itself away by sending something out. Our
Linux test builds now run [Harden-Runner](https://github.com/step-security/harden-runner)
(v2.24.1, Apache-2.0), which records every address a job contacts.

**It reports and never changes a build.** It runs with `egress-policy: audit`,
and the step is marked so that its own failure cannot fail the job. One
exception is built in and cannot be turned off: it may block addresses
StepSecurity has tied to an active attack.

## Where it runs

Only in jobs with a read-only token, no secrets and no deployment environment:
the smaller backend tests, the license server tests, the install rehearsals,
the ARM image build, and the license server's pre-deploy check.
`homeschool-api/tests/test_build_traffic_watch.py` holds the list.

It is **not** in the jobs that publish images, sign installers or deploy. The
tool has full control of the machine it runs on, and those jobs hold keys. The
watched jobs build the same API, app and voice images, so they show which
addresses a release build needs without putting a key beside the tool.

It is also not in the main backend, app and demo tests or the dependency audit.
Their own guards forbid any step that is allowed to fail. The image builds
install the same packages.

Mac and Windows builds are not covered. The free version can only watch there.

## What leaves GitHub

StepSecurity, the company behind it, receives the repository and job names, the
addresses contacted, and details of the processes and files involved. In
watch-only mode this cannot be switched off. Our repository and build logs are
already public. No family, learner or customer data is in these jobs, and
nothing is installed on a family's computer.

## Reading the results

Open a run on GitHub, then the link in the job summary. An address nobody
recognizes is worth a look before anything else merges.

## Moving to blocking

After about two weeks of normal runs, turn the addresses seen into an allowed
list and switch one job at a time to `egress-policy: block`. Start with the ARM
image build, which no merge waits for. Then decide whether the publishing jobs
get it too. The test above has to change with each step, on purpose.

## Updating it

Review the new release, then change the commit in the workflows and in the test
together.
