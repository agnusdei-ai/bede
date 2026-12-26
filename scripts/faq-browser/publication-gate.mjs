import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const repository = "agnusdei-ai/bede";
const workflowPath = ".github/workflows/faq-reader.yml";
// A newer main commit publishes in its own build, so this one is stale, not broken.
export const SUPERSEDED = "Only the current canonical main revision may be published: this commit has been superseded by a newer main commit, whose own build publishes. Nothing from this build is published.";
const requiredJobs = [
  "FAQ copy, PDF and native print cancellation",
  "FAQ export parity (firefox)",
  "FAQ export parity (webkit)",
];

// GitHub's answer to "too many unauthenticated requests from this address".
// Cloudflare's build machines share addresses, so the 60-an-hour limit can be
// spent by others before this build asks (seen on 5238ef9b, 2026-12-13: HTTP
// 403 within a second). It is a "not yet", never evidence: the gate waits for
// it inside its own deadline and still refuses once the deadline passes.
export class RateLimited extends Error {
  constructor(status, waitMs) {
    super(`GitHub rate limit (HTTP ${status})`);
    this.waitMs = waitMs;
  }
}

export function rateLimitWait(status, headers, nowMs = Date.now()) {
  const retryAfter = Number(headers.get("retry-after"));
  const reset = Number(headers.get("x-ratelimit-reset"));
  const limited = status === 429
    || (status === 403 && (headers.get("x-ratelimit-remaining") === "0" || headers.has("retry-after")));
  if (!limited) return null;
  if (Number.isFinite(retryAfter) && retryAfter > 0) return retryAfter * 1000;
  if (Number.isFinite(reset) && reset > 0) return Math.max(reset * 1000 - nowMs, 0) + 1000;
  return 60000;
}

// Optional: a READ-ONLY GitHub token set as a Workers Builds build secret
// (GITHUB_READ_TOKEN), so this build has its own allowance instead of the
// shared one. It is sent only to api.github.com and only to read; no deployment
// credential is used. Unset, the gate asks without one, as before. A token
// GitHub rejects (expired or revoked, HTTP 401) is dropped for that request
// with a warning, so an expired token never blocks publication by itself.
export function headersFor(token) {
  const headers = { Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28" };
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

async function github(path, token = (process.env.GITHUB_READ_TOKEN ?? "").trim()) {
  const response = await fetch(`https://api.github.com/repos/${repository}/${path}`, {
    headers: headersFor(token),
    signal: AbortSignal.timeout(15000),
    redirect: "error",
  });
  if (response.status === 401 && token) {
    console.warn("GITHUB_READ_TOKEN was rejected (expired or revoked?); asking without it.");
    return github(path, "");
  }
  const waitMs = rateLimitWait(response.status, response.headers);
  if (waitMs !== null) throw new RateLimited(response.status, waitMs);
  if (!response.ok) throw new Error(`GitHub evidence lookup failed (HTTP ${response.status}); publication refused.`);
  return response.json();
}

// Workers Builds sets WORKERS_CI_BRANCH to the branch it is building. Only a
// NAMED branch other than main is skipped; an absent, blank or "main" value runs
// the full gate, so a missing variable can never turn the gate off.
export function isBranchBuild(environment = process.env) {
  const branch = (environment.WORKERS_CI_BRANCH ?? "").trim();
  return branch !== "" && branch !== "main";
}

export async function publicationEvidence(sha, {
  get = github, now = Date.now,
  sleep = ms => new Promise(resolve => setTimeout(resolve, ms)),
  timeoutMs = 12 * 60 * 1000, intervalMs = 60000,
} = {}) {
  assert.match(sha, /^[a-f0-9]{40}$/, "A full checked-out commit SHA is required");
  const deadline = now() + timeoutMs;
  const lookup = get;
  // Only a rate limit is waited out, and only until the deadline. Every other
  // failure still refuses publication at once.
  get = async path => {
    for (;;) {
      try {
        return await lookup(path);
      } catch (error) {
        if (!(error instanceof RateLimited)) throw error;
        const wait = Math.max(error.waitMs ?? intervalMs, 1000);
        if (now() + wait > deadline) {
          throw new Error(`${error.message}: GitHub would not answer before the deadline; publication refused. Retry the build once the limit resets.`);
        }
        console.log(`${error.message}; waiting ${Math.ceil(wait / 1000)} s before asking again...`);
        await sleep(wait);
      }
    }
  };
  const workflow = await get(`actions/workflows/faq-reader.yml`);
  assert.equal(workflow.path, workflowPath);
  assert.equal(workflow.state, "active", "FAQ workflow is not active");

  while (true) {
    const main = await get("git/ref/heads/main");
    assert.equal(main.object.sha, sha, SUPERSEDED);
    const runs = await get(`actions/workflows/${workflow.id}/runs?branch=main&head_sha=${sha}&per_page=100`);
    const candidates = runs.workflow_runs.filter(run =>
      run.head_sha === sha && run.head_branch === "main"
      && run.head_repository?.full_name === repository
      && run.workflow_id === workflow.id && run.path === workflowPath
      && ["push", "workflow_dispatch"].includes(run.event));
    candidates.sort((a, b) => b.id - a.id);
    const run = candidates[0];
    if (run?.status === "completed") {
      assert.equal(run.conclusion, "success", "Latest canonical FAQ run did not pass");
      assert.ok(Number.isInteger(run.run_attempt) && run.run_attempt > 0);
      const jobs = await get(`actions/runs/${run.id}/attempts/${run.run_attempt}/jobs?per_page=100`);
      assert.ok(jobs.total_count <= 100, "Job list was truncated");
      for (const name of requiredJobs) {
        const matching = jobs.jobs.filter(job => job.name === name);
        assert.equal(matching.length, 1, `Expected one completed job: ${name}`);
        const job = matching[0];
        assert.equal(job.head_sha, sha, `Wrong revision: ${name}`);
        assert.equal(job.status, "completed", `Incomplete job: ${name}`);
        assert.equal(job.conclusion, "success", `Unsuccessful job: ${name}`);
        assert.ok(job.steps?.some(step => step.name.startsWith("Retain ")
          && step.status === "completed" && step.conclusion === "success"),
        `Evidence upload did not succeed: ${name}`);
      }
      const listing = await get(`actions/runs/${run.id}/artifacts?per_page=100`);
      assert.ok(listing.total_count <= 100, "Artifact list was truncated");
      const expected = ["", "firefox-", "webkit-"].map(engine =>
        `faq-reader-${engine}${run.id}-${run.run_attempt}`);
      const artifacts = expected.map(name => {
        const matching = listing.artifacts.filter(artifact => artifact.name === name);
        assert.equal(matching.length, 1, `Missing or ambiguous evidence: ${name}`);
        const artifact = matching[0];
        assert.equal(artifact.expired, false, `Expired evidence: ${name}`);
        assert.ok(artifact.size_in_bytes > 0, `Empty evidence: ${name}`);
        assert.ok(Date.parse(artifact.expires_at) > now(), `Evidence has expired: ${name}`);
        assert.equal(artifact.workflow_run?.id, run.id, `Wrong evidence run: ${name}`);
        assert.equal(artifact.workflow_run?.head_sha, sha, `Wrong evidence revision: ${name}`);
        return { id: artifact.id, name, expiresAt: artifact.expires_at };
      });
      // Recheck after evidence lookup so a moving main does not silently pass.
      assert.equal((await get("git/ref/heads/main")).object.sha, sha, "Main changed while checking evidence");
      return { repository, sha, runId: run.id, attempt: run.run_attempt,
        runUrl: run.html_url, jobs: requiredJobs, artifacts };
    }
    if (now() + intervalMs > deadline) {
      throw new Error("No successful canonical FAQ run before the deadline; publication refused. Run the FAQ workflow on this main SHA, then retry the build.");
    }
    console.log("Waiting for FAQ Actions evidence for the checked-out main revision...");
    await sleep(intervalMs);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const root = fileURLToPath(new URL("../../", import.meta.url));
  if (isBranchBuild()) {
    console.log("FAQ publication gate: branch build; nothing is published from a branch, so the gate is not applicable. The gate runs in full for main.");
    process.exit(0);
  }
  try {
    const sha = execFileSync("git", ["rev-parse", "HEAD"], { cwd: root, encoding: "utf8" }).trim();
    const evidence = await publicationEvidence(sha);
    const directory = resolve(root, "generated-artifacts/faq-publication");
    mkdirSync(directory, { recursive: true });
    writeFileSync(resolve(directory, "approved-evidence.json"), JSON.stringify(evidence, null, 2) + "\n");
    console.log(`FAQ publication gate passed: ${sha}, run ${evidence.runId}, attempt ${evidence.attempt}`);
  } catch (error) {
    console.error(`FAQ publication gate blocked the build: ${error.message}`);
    process.exitCode = 1;
  }
}
