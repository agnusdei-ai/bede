import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { publicationEvidence, isBranchBuild, SUPERSEDED, RateLimited, rateLimitWait, headersFor, github, TemporaryLookupFailure } from "./publication-gate.mjs";

const sha = "a".repeat(40);
const names = ["FAQ copy, PDF and native print cancellation", "FAQ export parity (firefox)", "FAQ export parity (webkit)"];
function fixture() {
  const workflow = { id: 10, state: "active", path: ".github/workflows/faq-reader.yml" };
  const run = { id: 123, run_attempt: 2, workflow_id: 10, path: workflow.path,
    head_sha: sha, head_branch: "main", head_repository: { full_name: "agnusdei-ai/bede" },
    event: "push", status: "completed", conclusion: "success", html_url: "https://github.com/agnusdei-ai/bede/actions/runs/123" };
  const jobs = { total_count: 3, jobs: names.map(name => ({
    name, head_sha: sha, status: "completed", conclusion: "success",
    steps: [{ name: "Retain FAQ evidence even on failure", status: "completed", conclusion: "success" }],
  })) };
  const artifacts = { total_count: 3, artifacts: ["", "firefox-", "webkit-"].map((engine, id) => ({
    id, name: `faq-reader-${engine}123-2`, expired: false, size_in_bytes: 200,
    expires_at: "2030-01-01T00:00:00Z", workflow_run: { id: 123, head_sha: sha },
  })) };
  let time = 0;
  const state = { workflow, run, jobs, artifacts, main: sha, runs: [run] };
  const calls = [];
  return Object.assign(state, { options: {
    now: () => time, sleep: async ms => { time += ms; },
    timeoutMs: 2000, intervalMs: 1000,
    get: async path => {
      calls.push(path);
      if (path === "actions/workflows/faq-reader.yml") return state.workflow;
      if (path === "git/ref/heads/main") return { object: { sha: state.main } };
      if (path.includes("/runs?")) return { workflow_runs: state.runs };
      if (path.includes("/jobs?")) return state.jobs;
      if (path.includes("/artifacts?")) return state.artifacts;
      throw new Error(`Unexpected endpoint: ${path}`);
    },
  }, calls });
}

test("publication requires all three successful jobs and current-attempt evidence for the exact main SHA", async () => {
  const f = fixture();
  const result = await publicationEvidence(sha, f.options);
  assert.equal(result.runId, 123);
  assert.equal(result.attempt, 2);
  assert.equal(result.artifacts.length, 3);
  assert.ok(f.calls.includes("actions/runs/123/attempts/2/jobs?per_page=100"));
});

test("wrong branch, SHA, repository, event or workflow cannot authorize publication", async () => {
  for (const change of [
    { head_branch: "feature" }, { head_sha: "b".repeat(40) }, { event: "pull_request" },
    { event: "merge_group" }, { workflow_id: 999 }, { path: ".github/workflows/other.yml" },
    { head_repository: { full_name: "someone/bede" } },
  ]) {
    const f = fixture();
    Object.assign(f.run, change);
    await assert.rejects(publicationEvidence(sha, f.options), /deadline/);
  }
  const f = fixture();
  f.main = "b".repeat(40);
  await assert.rejects(publicationEvidence(sha, f.options), /current canonical main/);
});

test("missing, pending or failed runs block; older green runs cannot override a newer failure", async () => {
  for (const mode of ["missing", "queued", "failure", "cancelled", "skipped", "newer-failure"]) {
    const f = fixture();
    if (mode === "missing") f.runs = [];
    else if (mode === "queued") f.run.status = "queued";
    else if (mode === "newer-failure") f.runs.push({ ...f.run, id: 124, conclusion: "failure" });
    else f.run.conclusion = mode;
    await assert.rejects(publicationEvidence(sha, f.options));
  }
});

test("skipped jobs, failed uploads, missing jobs and truncated results block", async () => {
  for (const change of [
    f => { f.jobs.jobs[0].conclusion = "skipped"; },
    f => { f.jobs.jobs[0].steps[0].conclusion = "failure"; },
    f => { f.jobs.jobs[0].head_sha = "b".repeat(40); },
    f => { f.jobs.jobs.pop(); },
    f => { f.jobs.total_count = 101; },
    f => { f.artifacts.total_count = 101; },
  ]) {
    const f = fixture();
    change(f);
    await assert.rejects(publicationEvidence(sha, f.options));
  }
});

test("missing, empty, expired, wrong-run and stale-attempt evidence block", async () => {
  for (const change of [
    f => { f.artifacts.artifacts.pop(); },
    f => { f.artifacts.artifacts[0].size_in_bytes = 0; },
    f => { f.artifacts.artifacts[0].expired = true; },
    f => { f.artifacts.artifacts[0].expires_at = "invalid"; },
    f => { f.artifacts.artifacts[0].expires_at = "1960-01-01"; },
    f => { f.artifacts.artifacts[0].workflow_run.head_sha = "b".repeat(40); },
    f => { f.artifacts.artifacts[0].workflow_run.id = 122; },
    f => { f.artifacts.artifacts[0].name = "faq-reader-123-1"; },
  ]) {
    const f = fixture();
    change(f);
    await assert.rejects(publicationEvidence(sha, f.options));
  }
});

test("API failures and disabled workflow fail closed", async () => {
  const f = fixture();
  f.workflow.state = "disabled_manually";
  await assert.rejects(publicationEvidence(sha, f.options));
  f.options.get = async () => { throw new Error("API unavailable"); };
  await assert.rejects(publicationEvidence(sha, f.options), /API unavailable/);
});

test("a GitHub rate limit is waited out inside the deadline, then evidence is still required", async () => {
  const f = fixture();
  const get = f.options.get;
  let refusals = 2;
  f.options.get = async path => {
    if (refusals > 0) { refusals -= 1; throw new RateLimited(403, 500); }
    return get(path);
  };
  const result = await publicationEvidence(sha, f.options);
  assert.equal(result.runId, 123);
  assert.equal(refusals, 0);
});

test("a rate limit that outlasts the deadline refuses publication", async () => {
  const f = fixture();
  f.options.get = async () => { throw new RateLimited(403, 60 * 60 * 1000); };
  await assert.rejects(publicationEvidence(sha, f.options), /rate limit.*publication refused/);
});

test("only a real rate limit is waited out; any other 403 still refuses at once", () => {
  const h = values => new Headers(values);
  assert.equal(rateLimitWait(403, h({})), null);
  assert.equal(rateLimitWait(404, h({ "x-ratelimit-remaining": "0" })), null);
  assert.equal(rateLimitWait(403, h({ "x-ratelimit-remaining": "0", "x-ratelimit-reset": "100" }), 90000), 11000);
  assert.equal(rateLimitWait(403, h({ "retry-after": "7" })), 7000);
  assert.equal(rateLimitWait(429, h({})), 60000);
});

test("the read key is optional, and a refused lookup always blocks publication", async () => {
  const calls = [];
  const token = "mock-secret";
  const request = status => async (url, options) => {
    calls.push({ url, options });
    return new Response(null, { status });
  };
  // Without a key: a public repository answers; a private one gives 404, which refuses.
  const answered = await github("actions/workflows/faq-reader.yml", { token: "", request: async (url, options) => {
    calls.push({ url, options });
    return Response.json({ ok: true });
  } });
  assert.deepEqual(answered, { ok: true });
  assert.equal("Authorization" in calls.pop().options.headers, false);
  for (const status of [401, 403, 404]) {
    await assert.rejects(github("actions/workflows/faq-reader.yml", { token: "", request: request(status) }),
      new RegExp(`HTTP ${status}.*Publication refused`));
    assert.equal("Authorization" in calls.pop().options.headers, false);
  }
  assert.equal(calls.length, 0);
  for (const status of [401, 403, 404]) {
    await assert.rejects(github("actions/workflows/faq-reader.yml", { token, request: request(status) }),
      error => error.message.includes(`HTTP ${status}`) && !error.message.includes(token));
  }
  assert.equal(calls.length, 3);
  for (const { url, options } of calls) {
    assert.equal(url, "https://api.github.com/repos/agnusdei-ai/bede/actions/workflows/faq-reader.yml");
    assert.equal(options.headers.Authorization, "Bearer mock-secret");
    assert.equal(options.redirect, "error");
  }
  assert.equal(headersFor("t0ken").Authorization, "Bearer t0ken");
});

test("transient GitHub failures are classified without leaking credential details", async () => {
  for (const status of [500, 502, 503, 504]) {
    await assert.rejects(github("git/ref/heads/main", {
      token: "mock", request: async () => new Response(null, { status }),
    }), TemporaryLookupFailure);
  }
  await assert.rejects(github("git/ref/heads/main", {
    token: "mock", request: async () => { throw new TypeError("mock"); },
  }), error => error instanceof TemporaryLookupFailure && !error.message.includes("mock"));
});

test("transient lookup retries are bounded and still require real evidence", async () => {
  const f = fixture();
  f.options.timeoutMs = 4000;
  const original = f.options.get;
  let remaining = 2;
  f.options.get = async path => {
    if (remaining-- > 0) throw new TemporaryLookupFailure("temporary");
    return original(path);
  };
  assert.equal((await publicationEvidence(sha, f.options)).runId, 123);
  let attempts = 0;
  f.options.get = async () => { attempts++; throw new TemporaryLookupFailure("temporary"); };
  await assert.rejects(publicationEvidence(sha, { ...f.options, timeoutMs: 10000 }), /retry limit reached/);
  assert.equal(attempts, 3);
});

test("transient failures cannot wait past the evidence deadline", async () => {
  const f = fixture();
  let attempts = 0;
  f.options.get = async () => { attempts++; throw new TemporaryLookupFailure("temporary"); };
  await assert.rejects(publicationEvidence(sha, { ...f.options, timeoutMs: 500 }), /before the deadline/);
  assert.equal(attempts, 1);
});

test("main moving during evidence lookup blocks publication", async () => {
  const f = fixture();
  const get = f.options.get;
  f.options.get = async path => {
    const value = await get(path);
    if (path.includes("/artifacts?")) f.main = "b".repeat(40);
    return value;
  };
  await assert.rejects(publicationEvidence(sha, f.options), /Main changed/);
});

test("existing build runs the guard before dependencies, output removal and assembly, without a bypass", () => {
  const source = readFileSync(new URL("../build_pages_site.sh", import.meta.url), "utf8");
  const guard = source.indexOf("node scripts/faq-browser/publication-gate.mjs");
  assert.ok(guard > 0);
  for (const step of ["npm ci", "rm -rf publish", "cp -r site/* publish/"]) {
    assert.ok(guard < source.indexOf(step));
  }
  assert.match(source, /set -euo pipefail/);
  assert.doesNotMatch(source.slice(guard, source.indexOf("echo \"Building demo")), /\|\| true|SKIP|BYPASS/);
});

test("Wrangler itself invokes the guard without changing the Worker or static assets", () => {
  const source = readFileSync(new URL("../../wrangler.jsonc", import.meta.url), "utf8");
  const config = JSON.parse(source.replace(/^\s*\/\/.*$/gm, ""));
  assert.deepEqual(config, {
    name: "bede", compatibility_date: "2026-07-01",
    build: { command: "node scripts/faq-browser/publication-gate.mjs" },
    assets: { directory: "./publish" },
  });
});

test("a superseded main commit is refused with its own message, never published", async () => {
  const f = fixture();
  f.main = "b".repeat(40);
  await assert.rejects(publicationEvidence(sha, f.options), /superseded by a newer main commit/);
  assert.match(SUPERSEDED, /Nothing from this build is published/);
});

test("only a named branch other than main is a branch build; absent, blank and main run the full gate", () => {
  assert.equal(isBranchBuild({ WORKERS_CI_BRANCH: "claude/some-feature" }), true);
  assert.equal(isBranchBuild({ WORKERS_CI_BRANCH: " feature " }), true);
  for (const value of [undefined, "", "   ", "main", " main "]) {
    assert.equal(isBranchBuild({ WORKERS_CI_BRANCH: value }), false, JSON.stringify(value));
  }
  assert.equal(isBranchBuild({}), false);
});

test("the real command skips a branch build with exit 0 and runs the full gate otherwise", () => {
  const script = new URL("./publication-gate.mjs", import.meta.url).pathname;
  // GitHub's answer for a repository it will not show, so no network is needed.
  const refused = "data:text/javascript," + encodeURIComponent(
    "globalThis.fetch = async () => new Response(null, { status: 404 });");
  const run = branch => {
    const env = { ...process.env, GITHUB_READ_TOKEN: "" };
    delete env.WORKERS_CI_BRANCH;
    if (branch !== undefined) env.WORKERS_CI_BRANCH = branch;
    return spawnSync(process.execPath, ["--import", refused, script], { encoding: "utf8", timeout: 15000, env });
  };
  const skipped = run("claude/some-feature");
  assert.equal(skipped.status, 0);
  assert.match(skipped.stdout, /branch build; nothing is published from a branch/);
  for (const branch of ["main", "", undefined]) {
    const result = run(branch);
    assert.equal(result.status, 1, String(branch));
    assert.match(result.stderr, /HTTP 404.*Publication refused/, String(branch));
    assert.doesNotMatch(result.stdout, /branch build; nothing is published/, String(branch));
  }
});

test("both build entry points still invoke the gate unconditionally; the skip lives inside it", () => {
  const script = readFileSync(new URL("../build_pages_site.sh", import.meta.url), "utf8");
  assert.doesNotMatch(script, /WORKERS_CI_BRANCH/);
  assert.doesNotMatch(readFileSync(new URL("../../wrangler.jsonc", import.meta.url), "utf8"), /WORKERS_CI_BRANCH/);
});
