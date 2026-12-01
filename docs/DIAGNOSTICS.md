# Diagnosing a problem you cannot reproduce

This is the "what is actually happening on that device" guide. It covers
the always-on diagnostics both front-ends carry, how to read them, and what
each line means.

It exists because of a specific failure. On 2026-08-04 the public demo
could not start a session, and the only thing anyone could see was:

> Could not reach the server. It may be waking up after being idle.

That message was wrong, and confidently wrong. The server was healthy, the
database was fine, and the request had never been sent — a
Content-Security-Policy mistake meant the browser refused to connect to the
demo's own backend, and refused it *before* issuing the request. Nothing
appeared in the server logs, because nothing reached the server. The
investigation spent hours on DNS, CORS, credentials and the database.

The browser had known the answer the whole time and said so. Nothing in the
app was listening.

## What is collected, always

`demo/src/diagnostics.ts` and `homeschool-tutor/src/hooks/diagnostics.ts`
(twins — see either file's header) install four observers at boot, before
React mounts:

| Line | Meaning |
|---|---|
| `→ POST https://host/path` | A request was issued |
| `← 200 POST https://host/path (123ms)` | …and this was the response |
| `✗ POST https://host/path (12ms) page=https://site TypeError: Failed to fetch` | …or it failed, with the **raw** error and the page's own origin |
| `CSP BLOCKED directive=… blocked=… source=…` | A Content-Security-Policy refused something |
| `UNHANDLED REJECTION …` / `UNCAUGHT …` | An error nothing caught |
| `RESOURCE FAILED <script> https://…` | A script/image/stylesheet failed to load |

**A `→` with no matching `←` or `✗` is an unresolved request**, not proof
of a CSP failure. It may be waiting for response headers or blocked in the
network path. A `CSP BLOCKED` entry identifies an actual policy refusal.

This is genuinely always-on. Entries go to `debugBus`'s 100-entry ring
buffer, which nothing reads until you open the panel, so the cost when
unused is one array push per event. Nothing here changes app behaviour —
every handler observes and then re-throws or passes through untouched,
asserted by `demo/src/diagnostics.test.ts`.

## How to read it

**On the device (no tools needed).** In the App, the lesson's top bar has a
**More** menu whose last row, **Show debug panel**, opens `DebugOverlay` — a
fixed, monospace, screenshot-able panel. In the demo it is in the adult
controls menu. This is the path to give a parent or a beta tester: *"tap
More, then Show debug panel, screenshot it, send it to us."*

**From a console**, when you have one:

```js
__bedeDebugEntries()
```

Returns the buffer as structured objects. Added specifically for the
self-hosted case, where a family is on their own LAN, nobody can SSH in,
and the fastest support instruction is one line to paste.

## Privacy — what is deliberately NOT recorded

A debug panel is screenshot-able by design, and this is a children's
product, so the buffer is built to be safe to photograph:

- **Query strings are stripped.** Only `origin + pathname` is logged. A
  request to `/pod/configs?student=Emma` records `/pod/configs`. Pinned by
  test.
- **Headers and bodies are never recorded** — so no `Authorization`
  token, no narration, and **nothing the child said or typed**.
- Nothing is transmitted anywhere. The buffer lives in memory in that one
  tab and dies with it. It is not sent to a server, not persisted, and not
  included in feedback submissions.

**One exception, stated precisely rather than glossed.** The pre-existing
voice tracing in `useTextToSpeech.ts` records a 42-character preview of
**Bede's own generated speech** — `TTS speak() gen=3 text="Now, what do you
notice about…"` — so it can tell two utterances apart and spot the same one
spoken twice. That is lesson content, and it is Bede's half of the
conversation, never the child's. It predates the diagnostics described here
and is unchanged by them.

It matters because `__bedeDebugEntries()` adds a *new way to reach* that
buffer (the on-screen overlay already displayed it). The exposure is not
wider — same data, same tab, same origin, and the CSP permits only
first-party scripts — but "screenshot this and send it to us" may include a
line of what Bede was saying. Worth knowing before you give that
instruction to a family, and worth re-checking if anyone ever adds the
child's transcript to a log line.

If you extend this, keep that property. The moment the buffer can contain a
credential or a child's words, "screenshot it and email it to support"
stops being safe advice.

## Reading a CSP failure specifically

This is the case that motivated the file, and the one hardest to recognise
without help, because every other symptom points somewhere else: the server
sees no request, the network looks fine, and the app reports a generic
connection error.

```
→ POST https://bede-demo-api.onrender.com/auth/demo-code
✗ POST https://bede-demo-api.onrender.com/auth/demo-code (2ms) page=https://agnusdei.ai TypeError: Failed to fetch
CSP BLOCKED directive=connect-src blocked=https://bede-demo-api.onrender.com/auth/demo-code source=…/index.js:262
```

`directive=connect-src` names the exact policy at fault. The fix is in
`site/_headers` (for the demo and marketing site) or
`homeschool-tutor/nginx.conf` (for a self-hosted deployment), **not** in
application code.

One trap worth knowing, because it is what caused the outage: **a browser
enforces every CSP it receives.** If two policies are delivered, the
effective policy is their *intersection* — a second, narrower rule can
never widen the first, only narrow it. `site/_headers` is therefore
deliberately a single rule covering all paths; see its own comment, and
`homeschool-api/tests/test_site_headers.py`, which fails if a path ever
becomes matched by two blocks setting the same header again.

## Reading a refused cross-origin request (CORS)

The other failure that looks like an outage from the device. A
real iPhone (Chrome on iOS) loaded the public demo, got a 200 from
`GET /auth/locales`, and then a 400 on both `OPTIONS /auth/demo-code`
preflights, while the watchdog's own preflight got 200. The visitor saw only
"Could not reach the server". Starlette's CORS check refuses a preflight with
400 when the Origin, the requested method, or a requested header is not
allowed, and used to log nothing, so the cause could not be told.

The API now writes one line for each refused preflight
(`core/middleware.py`'s `LoggingCORSMiddleware`, logger `bede.cors`). In
Render, open `bede-demo-api`, Logs, and search for `cors.`:

```
WARNING bede.cors: cors.preflight_refused reason=origin origin="https://evil.example" method="POST" requested_headers="content-type" refused_headers="" path="/auth/demo-code" ua="CriOS/iOS" instance="srv-abc.p7"
INFO bede.cors: cors.origin_not_allowed origin="https://evil.example" method="GET" path="/auth/locales" instance="srv-abc.p7"
```

| Field | Meaning |
|---|---|
| `reason` | Which check refused it: `origin`, `method`, `headers` or `private-network`, comma-separated when several did. It matches the text of the 400 body exactly. |
| `origin` | The `Origin` the browser sent. Compare it with `CORS_ORIGINS` character for character, including scheme, `www.` and any trailing slash. |
| `method` | The `Access-Control-Request-Method` the browser asked for. |
| `requested_headers` | The header **names** it asked to send, lowercased. |
| `refused_headers` | The subset not on the allow list (only `authorization` and `content-type` are added beyond the CORS-safelisted ones). |
| `ua` | Browser and platform only, such as `CriOS/iOS`. Never the full user-agent string. |
| `instance` | The same value as the `X-Bede-Instance` header (see `core/instance_id.py`). |

What to do with each reason:

- **`origin`** — the page was served from an origin `CORS_ORIGINS` does not
  list. Match it with the `page=` value on the device's `✗` line in the
  DebugOverlay: both should name the same origin. Add it to `CORS_ORIGINS`
  only if it is really ours.
- **`method`** — a client asked for a method `main.py` does not allow
  (GET, POST, DELETE). Either the client is wrong or the allow list needs a
  deliberate change.
- **`headers`** — the browser asked to send a header not on the allow list.
  `refused_headers` names it. A browser or an extension adding its own header
  is a likely cause on one device and not another.
- **`private-network`** — the browser sent a Private Network Access preflight,
  which the API does not allow.

`cors.origin_not_allowed` (info level) is the same finding for an ordinary
request, which the browser then refuses to hand to the page. It is written at
most once per origin every 10 minutes per process, so a crawler sending a
foreign Origin cannot fill the log.

What the lines never hold: header values (no `Authorization`, no cookie),
bodies, query strings, or client addresses beyond what Render's own request
log already records. Every value has control characters stripped and is
length-bounded, and each value is quoted, so a hostile `Origin` cannot forge a
second log line or a second field. Logging changes no CORS decision: the
response is Starlette's own. `homeschool-api/tests/test_cors_refusal_logging.py`
drives all of this through the real `main.app`.

## The watchdog loop (unattended)

`.github/workflows/demo-watchdog.yml` runs `scripts/sample_journey.mjs`
every 30 minutes against the live demo, across desktop and two emulated
Android viewports — all three in one job, sequentially, because the
journey takes seconds per device and the Playwright install dominates.
It drives a real Chromium through the real first journey — load `/bede/`,
accept consent, click "Generate my code" — and reads back the diagnostics
buffer above.

### When the watchdog is red and the demo is fine

Check this before investigating the demo. On 2026-08-06 the workflow
reported failure for four hours while the demo was healthy: GitHub's
hosted runner pool never assigned a runner, so the jobs sat queued for
one to two hours each and were then cancelled having never started. In
the notification email that is indistinguishable from a real outage. On
the run itself it is unmistakable:

| Runner starvation | A real demo outage |
|---|---|
| Job conclusion `cancelled` | Job conclusion `failure` |
| `runner_id` 0, `runner_name` empty | A real runner is named |
| **No logs at all** — no step ever ran | A failing step, with the report printed |
| Ragged queue times (1h4m, 1h9m, 2h4m) | ~45 seconds |
| Another workflow cancelled in the same window | Only this one is affected |

That last row is the quickest tell: on 2026-08-06 `keep-demo-warm.yml`,
whose entire job is one `curl`, was cancelled the same way at 17:43. No
change to this repository could have caused that.

Nothing here can fix GitHub capacity. What the workflow does about it is
avoid making it worse — one runner request per tick rather than three, a
real `timeout-minutes` on both jobs, and a `check` that is superseded by
the next tick instead of wedging behind a run that never started. The
repair agent is correctly unaffected either way: its gate requires
`needs.check.result == 'failure'`, and a starved job is `cancelled`, so
it stays skipped. Never widen that to `!= 'success'`.

### One dropped connection is retried once, and nothing else is

`scripts/demo_watchdog_run.py` runs the journey for each device. A device
that fails is run once more, after 30 seconds, only when its report shows
a transient load or connection failure:

- the page answered with a gateway error (502, 503, 504, 408, or
  Cloudflare's 520-524) or with nothing at all, or
- a request failed at the transport level (a reset, a timeout, a failed
  name lookup),

and nothing in the report points at a deterministic cause. The following
are never retried:

- a failed check with no transport failure;
- a server error from the API;
- a policy refusal of the backend call;
- a CORS-shaped `net::ERR_FAILED`;
- a journey that left no readable report.

A device that passes the second time reads **passed on retry** in the run
summary. Both attempts are kept: `journey-report-<device>.attempt-1.json`
and `journey-report-<device>.json`. A device that fails the second time
fails the run, in the same run. A device is green only if one full journey
succeeded, so the retry cannot make a broken demo pass.

Added after 2026-11-18 18:15. The desktop check failed because the
connection was reset while its browser loaded the demo's main script. The
other two devices passed seconds later, as did every following run, and
the owner was emailed that the demo was broken.

**Why a browser and not another `curl /health`.** `keep-demo-warm.yml`
(removed 2026-11-30, once the demo's paid plan stopped it sleeping)
curled `/health` every 10 minutes and reported healthy right
through the 2026-08-04 outage. It could not have caught it: curl does not
evaluate CSP, does not send an `Origin` header, and does not enforce
CORS, and the failure lived entirely in those layers.

### Step 4: can picture study actually show a picture?

Added after every picture-study card on the demo was found blank — the
deployed CSP forbade both origins `VisualAidCard.tsx` needs, and the
session-start check could not see it because a session started fine.

**It does not drive Bede into calling `show_visual_aid`.** That would make
the watchdog depend on a model's choice: non-deterministic, several paid
LLM turns every 30 minutes, and flaky in a check whose entire value is
that it only goes red for real. The failure it guards against was
deterministic and had nothing to do with the model. So the probe performs
exactly what the component performs — the same summary lookup, then the
image that lookup returns — **inside the real page**, and is therefore
governed by the real deployed policy. That last part is the point: this
repository's `site/_headers` can be correct while the deployment serves a
stale or overridden header, and only a request made from the deployed
origin can tell the difference.

**One catalog entry, not all 23.** The failures being guarded against (a
policy that forbids the origins, a changed Wikimedia API shape, a changed
image host) show up on any entry. Validating every `wiki_title` is catalog
hygiene and belongs in a test, not in something that runs 48 times a day.

**The distinction that keeps it honest**, and the reason it is safe to run
unattended:

| Observation | Whose problem | Watchdog |
|---|---|---|
| A CSP violation naming wikipedia/wikimedia | **Ours.** No request was sent; waiting fixes nothing. Repairable from this repo (`site/_headers`). | **Fails**, `failedStep: "picture-study-csp"` |
| Lookup or image failed, no violation | Not ours — Wikimedia unreachable, slow, or an article renamed. The demo stays usable; the card falls back to its caption. | **Passes**, and says so in the summary |

Failing on the second row would wake a repair agent for someone else's
outage and teach everyone to ignore the alert. `report.pictureStudy`
carries the full evidence either way — `violations[]` with the exact
directive and blocked URI, plus `imageHost`, so a Wikimedia host change
names itself rather than having to be guessed.

On failure the report goes to an agent driven by
`.github/agent-prompts/demo-repair.md` — a versioned, reviewable file
rather than a string in YAML, because it is the part of an unattended
loop most worth reading in a diff.

**What the loop may and may not do.** A deliberate departure from the
convention every other workflow here follows (`contents: read`,
`workflow_dispatch` only — see `adversarial-probe.yml`), and bounded:

| | |
|---|---|
| **May edit** | `site/_headers`, `homeschool-tutor/nginx.conf`, the check script |
| **May never edit** | the constitution; auth/encryption/identity/policy; moderation and safeguarding; **any test**; the workflow or the prompt |
| **May never** | merge — it opens a PR and stops |
| **May never** | open more than one PR per run |

A failing test is a finding to report, never an obstacle to remove. If a
fix would need anything on the forbidden list, the agent stops and
reports — a correct outcome, not a failure. An unattended agent with
commit rights over child-safety code is precisely the insider-compromise
surface this product exists to defend against.

**It reports even when it changes nothing**, states what it could not
verify from CI, and opens an issue rather than coding a workaround when
the cause lives in Render, Cloudflare, or DNS.

**Operational note:** the repair half needs `secrets.WATCHDOG_API_KEY`
(dedicated and separately revocable). Without it the detector still runs
and still reports; only the automated repair is skipped.

## A turn ends when the chat screen goes away

A lesson turn in flight is cancelled when the chat screen closes: on logout,
on a move to another page, and when another learner's session replaces it.
Before this, the request, its reader and its retry loop (up to about 25
seconds, `services/api.ts`) kept running after the screen had gone, and the
reply was written into whatever session the app held by then.

The cancel is deferred by one tick and dropped if the screen comes straight
back, because React's development StrictMode unmounts and remounts once on
load.

A change of learner or session while the screen stays up ends the turn the
same way, and the new session gets its own opening message. A turn that was
cut off writes nothing more once the session in the app is no longer its
own: no reply text, no error message, and no "finished" mark. Logging out
and starting a session each clear the "Bede is replying" mark themselves,
since the cut-off turn no longer does.

`SocraticChat.unmount.test.tsx` covers a request still waiting, a reply
still streaming, no retry after leaving, the StrictMode case, a learner
change with the screen up, no late write into a replacement session, and
the mark being cleared on logout.

This was found while auditing stream cleanup for the macOS WebKit crash
after an API restart. It is a cleanup fix, not a fix for that crash: a page
reload already ends every request, and no before-and-after WebKit run has
been made. The demo's chat has the same gap and is unchanged here.

## A turn lost to a dropped connection

This is what it looks like in a trace, from a real 5G phone mid-lesson:

```
[782496ms] streamTutorChat local_date=2026-09-08 local_time_of_day=afternoon
[782496ms] -> POST https://bede-demo-api.onrender.com/tutor/chat
[795437ms] x POST https://bede-demo-api.onrender.com/tutor/chat (12941ms) TypeError: Load failed
```

`TypeError` is the tell. `fetch()` rejects with one for every
transport-level failure and with nothing else — a 404, a 500 and a refused
request all resolve normally and are read from `res.status`. So a
`TypeError` means **no response was received at all**: the request never
reached a server, or the connection died before any headers came back. The
message is browser-specific and means nothing beyond that ("Load failed" on
Safari, "Failed to fetch" on Chrome, "NetworkError when attempting to fetch
resource." on Firefox).

Note the 12,941ms. This is not a fast failure a reader will re-try through
impatience; it is thirteen seconds of "Bede is thinking..." followed by an
error.

**What used to happen next was nothing.** The turn was gone. The child's own
answer had been sent and discarded, the bubble where Bede's reply belonged
read `Load failed`, and the next thing to speak was the 60-second idle timer
sending `[CONTINUE]` — which invites the child to carry on as though they
had never answered. In the trace that prompted this, the child had just said
"I was coughing the whole day."

**What happens now**, in `services/api.ts` and `demo/src/api.ts`:

```
[  ...  ] streamTutorChat retrying after network failure (attempt 1/6, waiting 1000ms)
[  ...  ] streamTutorChat offline after network failure (attempt 2/6); waiting up to 24000ms for the connection to return
```

The turn is reissued, with the child's own message unchanged, up to six
times. The waits double from one second (1s, 2s, 4s, 8s, then 10s), about 25
seconds in all (`TUTOR_RETRY_BUDGET_MS`, counted from the first failure). An
earlier version gave up after three attempts 600ms apart, about two seconds,
which is shorter than a tunnel, a lift or a cellular handoff. When the
browser reports it is offline (`navigator.onLine === false`) the next
attempt waits for the `online` event instead of knocking, inside the same
budget: that is the second log line above. Seeing a retry line is the whole
diagnosis: the connection dropped and Bede covered it. Seeing it repeat and
then an error means the connection stayed down for the whole 25 seconds.

**A reply cut off before it finished is not shown as finished.** Every
stream the apps read ends with a `{"type": "done"}` event. A body that just
stops before it was cut off in transit, and the parser (`parseSSEStream`)
used to end quietly, so half a reply looked complete. It now throws
`StreamTruncatedError` (`utils/networkFailure.ts`, mirrored in `demo/src/`).
Before any of the reply is on screen, the turn is retried like any other
dropped connection (`retrying after a stream cut off before it finished`).
After, the reader sees the translated connection message, never the error's
English text.

**A silent connection is retried.** The server sends a keep-alive every 15
seconds for as long as it is working on a turn, and any byte resets the
client's silence timer. So 35 seconds of complete silence (`TUTOR_SILENCE_MS`,
two missed keep-alives plus slack) means the connection is gone, and asking
again is the only way the child gets an answer. This replaced a rule that
never retried a stall: a demo trace showed the response headers arrive and
then no byte at all for 60 seconds, and the turn simply failed. Like every
other retry it happens only before any of the reply is on screen.
`tests/test_tutor_stream_keepalive.py` pins the keep-alive this depends on.

**What it deliberately does not retry**, each for a reason worth keeping:

| Case | Why not |
| --- | --- |
| A 4xx/5xx | A decision the server actually made. Repeating it asks to be refused twice and spends a family's tokens doing it. |
| A failure after the first chunk | Text is already on screen; a retry would restart a sentence under someone reading it. |
| An abort | The child navigated away, or the next turn superseded this one. Nothing should be reissued on their behalf, including while waiting to come back online. |
| A response-header deadline (`Request timed out`, 60s) | No response arrived in time, but the server may already have accepted the turn. Abort the client wait without replaying potentially accepted work. |

The existing 60-second body-read stall limit remains separate from the new
60-second response-header deadline. Cancellation also closes the SSE reader.
These limits prevent an indefinitely waiting client; they do not prove that
a disconnected model request stopped executing on the server.

**And the reader no longer sees the browser's own words.** `Load failed` in
a chat bubble reads as Bede breaking, and names nothing anyone can act on;
one report of exactly this had a family looking for a fault in the app when
the answer was a weak signal. `readerFacingError` (`utils/networkFailure.ts`,
mirrored in `demo/src/`) substitutes the translated
`chat.turnNetworkFailed` / `chatScreen.turnNetworkFailed` for a dropped
connection or a cut-off stream, and leaves every other error's own text
alone, since those are our sentences and were written for a reader.

**A retried turn records the child's work once.** The server saves the
child's work while it builds the reply, so a retry that reached it after an
earlier attempt had already saved something used to save it again: the
parent's Progress page then showed work done once as work done twice. Each
turn now carries a `turn_id` that every retry of it reuses, and each piece of
work in the turn is saved by one attempt only, marked once it actually saved: a
save that failed or never ran is left for the retry. The retry still answers
the child in full. See `docs/RELIABILITY.md`.

The same predicate, `isNetworkFailure`, answers both questions — what to say,
and whether trying again is reasonable — and is shared with the voice path,
which reached this conclusion first for the request that opens a voice
stream (see `docs/VOICE_SETUP.md`). Guards: `services/tutorRetry.test.ts`,
`demo/src/tutorRetry.test.ts`, `demo/src/networkFailure.test.ts`.

## Related

- **Voice-specific tracing** — `docs/VOICE_SETUP.md` covers the mic/TTS
  pipeline's own log lines, which predate this file and remain the right
  reference for "the microphone is behaving strangely."
- **Server-side** — `GET /health` reports whether the API can actually
  reach its database and returns 503 when it cannot; a failed probe logs
  `Health check FAILED — database unreachable: <ExceptionType>: <detail>`.
  See `docs/DEMO_HOSTING.md`'s health-check section for why an
  always-200 health check hid this same outage.
