import { householdFixture } from "../helpers/household";
/**
 * POST /v1/trial — the no-card abuse surface. One ACTIVE trial per email
 * (normalized — case/whitespace cannot double-issue); the signed 30-day
 * expiry IS the trial's authority (nothing server-side extends it); the
 * strictest per-IP bucket of the three endpoints; the email renders the
 * key. Expired trials are exercised with a directly minted key whose
 * issued date sits 40 days in the past — a genuinely signed, genuinely
 * expired credential, no module mocking.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { handleTrial } from "../../src/routes/trial";
import { createSlidingWindowLimiter, RATE_LIMITS } from "../../src/ratelimit";
import { TRIAL_DAYS, trialEndLabel, utcDate } from "../../src/license/issue";
import { decodeLicensePayload } from "../../src/license/encode";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { VECTOR } from "../vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn<(input: { to: string }) => Promise<void>>() }));

vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return {
    ...actual,
    createResendClient: vi.fn(() => ({ send: sendSpy })),
  };
});

function makeEnv(): Env {
  return {
    FAMILY_TRIALS: "enabled",
    HOUSEHOLDS: householdFixture,
    DB: createTestD1(),
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
  } as Env;
}

function trialRequest(body: unknown, ip = "203.0.113.7"): Request {
  return new Request("https://license.example.com/v1/trial", {
    method: "POST",
    headers: { cookie: "__Host-bede=fixture", "content-type": "application/json", "cf-connecting-ip": ip },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

async function trialCount(env: Env, email: string): Promise<number> {
  const row = await env.DB.prepare("select count(*) as n from licenses l join customers c on c.id = l.customer_id where c.email = ? and l.tier = 'trial'")
    .bind(email)
    .first<{ n: number }>();
  return row?.n ?? 0;
}

beforeEach(() => {
  sendSpy.mockClear();
});

describe("while new trials are closed", () => {
  const ask = (env: Env, cookie = true) => {
    const req = trialRequest({ email: "family@example.com" });
    if (!cookie) req.headers.delete("cookie");
    return handleTrial(req, env, createSlidingWindowLimiter());
  };
  const rows = async (env: Env) => (await env.DB.prepare("select (select count(*) from licenses) + (select count(*) from membership_trials) + (select count(*) from customers) as n").first<{ n: number }>())!.n;

  it.each([undefined, "", "true"])("FAMILY_TRIALS=%s refuses a new trial, writes nothing and emails nobody", async (value) => {
    const env = { ...makeEnv(), FAMILY_TRIALS: value } as Env;
    for (const cookie of [true, false]) {
      const res = await ask(env, cookie);
      expect(res.status).toBe(503);
      expect(await res.json()).toEqual({ error: "trials_not_open" });
    }
    expect(await rows(env)).toBe(0);
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("keeps answering for a trial issued before they closed", async () => {
    const env = makeEnv();
    expect(await (await ask(env)).json()).toMatchObject({ status: "trial_issued" });
    expect(await (await ask({ ...env, FAMILY_TRIALS: "" } as Env)).json()).toMatchObject({ status: "already_active" });
    expect(await trialCount(env, "family@example.com")).toBe(1);
  });
});

describe("POST /v1/trial", () => {
  function verified(activatedAt?: string) {
    const env = { ...makeEnv(), HOUSEHOLDS: { resolve: async () => ({
      household: "h", activated: true, adultVerified: true, canPurchase: true, activatedAt,
    }) } };
    return () => handleTrial(trialRequest({ email: "family@example.com", activatedAt: new Date().toISOString() }),
      env, createSlidingWindowLimiter());
  }

  it.each([
    ["2026-03-01T18:30:00.123Z", "2026-03-31T18:30:00.123Z", "CDT"],
    ["2026-10-15T18:30:00.123Z", "2026-11-14T18:30:00.123Z", "CST"],
  ])("uses the verified activation across daylight saving from %s", async (start, end, zone) => {
    const run = verified(start);
    const clock = vi.spyOn(Date, "now").mockReturnValue(Date.parse(start) + 3600000);
    try {
      expect(await (await run()).json()).toMatchObject({ status: "trial_issued", expires: end });
      expect(trialEndLabel(end)).toContain(zone);
      clock.mockReturnValue(Date.parse(end) - 1);
      expect(await (await run()).json()).toEqual({ status: "already_active", expires: end });
      clock.mockReturnValue(Date.parse(end));
      expect((await run()).status).toBe(409);
      expect((await verified(start)()).status).toBe(409);
      clock.mockReturnValue(Date.parse(end) + 1);
      expect((await run()).status).toBe(409);
      expect(sendSpy).toHaveBeenCalledTimes(1);
    } finally { clock.mockRestore(); }
  });

  it.each([undefined, "2026-02-30T12:00:00.000Z", "2026-01-01", "2999-01-01T00:00:00.000Z"])(
    "refuses missing, malformed or future activation %s", async start => {
      expect((await verified(start)()).status).toBe(403);
      expect(sendSpy).not.toHaveBeenCalled();
    });

  it("issues a trial: signed 30-day expiry baked into the payload, row recorded, key emailed", async () => {
    const env = makeEnv();
    const response = await handleTrial(trialRequest({ email: "family@example.com" }), env, createSlidingWindowLimiter());
    expect(response.status).toBe(200);
    const body = (await response.json()) as { status: string; expires: string };
    expect(body.status).toBe("trial_issued");
    expect(body.expires.slice(0, 10)).toBe(utcDate(TRIAL_DAYS));
    // The key line (wire format payload.sig), shown on its own in the email.
    const licenseKey = (sendSpy.mock.calls[0]![0] as unknown as { html: string }).html.match(/>([A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,})<\/p>/)?.[1] ?? "";

    // The signed payload carries the baked-in expiry the client will enforce.
    const payload = decodeLicensePayload(licenseKey);
    expect(payload).not.toBeNull();
    expect(payload!.tier).toBe("trial");
    expect(payload!.expires).toBe(body.expires);
    expect(Date.parse(body.expires) - Date.parse(String(payload!.issued))).toBe(720 * 3600000);

    const row = await env.DB.prepare("select l.tier, l.status, l.valid_until, l.payment_provider, c.email from licenses l join customers c on c.id = l.customer_id")
      .bind()
      .first<{ tier: string; status: string; valid_until: string | null; payment_provider: string; email: string }>();
    expect(row).toMatchObject({ tier: "trial", status: "active", valid_until: null, payment_provider: "none", email: "family@example.com" });

    expect(sendSpy).toHaveBeenCalledTimes(1);
    const email = sendSpy.mock.calls[0]![0] as unknown as { to: string; subject: string; html: string };
    expect(email.to).toBe("family@example.com");
    // Read from TRIAL_DAYS rather than restated, so the term lives in one place.
    expect(email.subject).toContain(`${TRIAL_DAYS}-day free trial`);
    // The key itself rides ONLY in the email (the response deliberately does
    // not echo it back); the wire-format extraction above already matched it.
    expect(email.html).toContain(`>${licenseKey}</p>`);
    expect(email.html).not.toContain("LICENSE_KEY=");
    expect(email.html).toContain(trialEndLabel(body.expires));
  });

  it("grants one ACTIVE trial per email — the second request answers already_active and sends nothing", async () => {
    const env = makeEnv();
    await handleTrial(trialRequest({ email: "family@example.com" }), env, createSlidingWindowLimiter());

    // 200 already_active — deliberately NOT an error: re-posting can never
    // email-bomb the household, and the operator resend path re-delivers.
    const again = await handleTrial(trialRequest({ email: "family@example.com" }), env, createSlidingWindowLimiter());
    expect(again.status).toBe(200);
    expect(await again.json()).toEqual({ status: "already_active", expires: expect.stringContaining(utcDate(TRIAL_DAYS)) });
    expect(await trialCount(env, "family@example.com")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1); // only the first delivery
  });

  it("emails are normalized before the dupe check — case and whitespace cannot double-issue", async () => {
    const env = makeEnv();
    await handleTrial(trialRequest({ email: "Family@Example.com " }), env, createSlidingWindowLimiter());

    const again = await handleTrial(trialRequest({ email: "  family@example.com" }), env, createSlidingWindowLimiter());
    expect((await again.json() as { status: string }).status).toBe("already_active");
    expect(await trialCount(env, "family@example.com")).toBe(1);
  });

  it("cannot double-issue when two same-email requests race — the partial index decides", async () => {
    const env = makeEnv();
    const limiter = createSlidingWindowLimiter();

    // Both requests run concurrently. Whichever way the interleaving falls,
    // the invariant holds: exactly one row, one email, one issued answer.
    const [a, b] = await Promise.all([
      handleTrial(trialRequest({ email: "race@example.com" }), env, limiter),
      handleTrial(trialRequest({ email: "race@example.com" }), env, limiter),
    ]);
    expect(a.status).toBe(200);
    expect(b.status).toBe(200);
    const statuses = (await Promise.all([a.json(), b.json()])).map((b) => (b as { status: string }).status).sort();
    expect(statuses).toEqual(["already_active", "trial_issued"]);
    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect(await trialCount(env, "race@example.com")).toBe(1);
  });

  it("the partial unique index itself refuses a second active trial row for one customer", async () => {
    // Direct proof at the DB layer: two active trial inserts for one
    // customer, no route logic involved — the second records zero changes.
    const env = makeEnv();
    await env.DB.prepare("insert into customers (id, email, created_at) values ('cus_r', 'racer@example.com', '2026-10-09T00:00:00Z')").bind().run();
    const insert = env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status,
         valid_until, payment_provider, external_customer_id, external_subscription_id,
         license_key, created_at)
       values (?, 'cus_r', 'trial', 6, 2, 'active', NULL, 'none', NULL, NULL, ?, '2026-10-09T00:00:00Z')
       on conflict do nothing`,
    );
    const first = await insert.bind("lic_r1", "key.one").run();
    expect(first.meta.changes).toBe(1);
    const second = await insert.bind("lic_r2", "key.two").run();
    expect(second.meta.changes).toBe(0);
    // An expired trial for the same customer is exempt: new row after the
    // old one's status flips.
    await env.DB.prepare("update licenses set status = 'revoked' where id = 'lic_r1'").bind().run();
    const third = await insert.bind("lic_r3", "key.three").run();
    expect(third.meta.changes).toBe(1);
  });

  it("answers 400 for a malformed body or implausible email — no row, no email", async () => {
    const env = makeEnv();
    const limiter = createSlidingWindowLimiter();

    const badJson = await handleTrial(trialRequest("not json"), env, limiter);
    expect(badJson.status).toBe(400);

    const badEmail = await handleTrial(trialRequest({ email: "not-an-email" }), env, limiter);
    expect(badEmail.status).toBe(400);

    const noEmail = await handleTrial(trialRequest({}), env, limiter);
    expect(noEmail.status).toBe(400);

    const rows = await env.DB.prepare("select count(*) as n from licenses").bind().first<{ n: number }>();
    expect(rows!.n).toBe(0);
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("an expired legacy trial still consumes eligibility", async () => {
    const env = makeEnv();

    // Mint the first trial 40 days ago: its signed expiry is 10 days past.
    const { signLicenseKey } = await import("../../src/license/sign");
    const expiredKey = await signLicenseKey(VECTOR.private_key_pem, {
      id: "lic_old_trial", licensee: "family@example.com", tier: "trial", seats: 6,
      issued: utcDate(-40), expires: utcDate(-40 + TRIAL_DAYS),
    });
    const decoded = decodeLicensePayload(expiredKey);
    expect(decoded!.expires).toBe(utcDate(-40 + TRIAL_DAYS)); // genuinely expired, genuinely signed
    await env.DB.prepare("insert into customers (id, email, created_at) values ('cus_old', 'family@example.com', ?)")
      .bind(`${utcDate(-40)}T00:00:00Z`)
      .run();
    await env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
         payment_provider, external_customer_id, external_subscription_id, license_key, created_at)
       values ('lic_old_trial', 'cus_old', 'trial', 6, 2, 'active', NULL, 'none', NULL, NULL, ?, ?)`,
    )
      .bind(expiredKey, `${utcDate(-40)}T00:00:00Z`)
      .run();

    const response = await handleTrial(trialRequest({ email: "family@example.com" }), env, createSlidingWindowLimiter());
    expect(response.status).toBe(409);
    expect(await trialCount(env, "family@example.com")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(0);
  });

  it("trips its per-IP limit (10/hour) — the strictest bucket, the no-card abuse surface", async () => {
    const env = makeEnv();
    const limiter = createSlidingWindowLimiter();

    for (let i = 0; i < RATE_LIMITS.trial.limit; i++) {
      // Same IP every time — the bucket that trips is the per-IP one.
      const ok = await handleTrial(trialRequest({ email: `family-${i}@example.com` }, "198.51.100.9"), env, limiter);
      expect(ok.status).toBe(200);
    }
    const blocked = await handleTrial(trialRequest({ email: "family@example.com" }, "198.51.100.9"), env, limiter);
    expect(blocked.status).toBe(429);
    expect(blocked.headers.get("retry-after")).not.toBeNull();
    expect(await blocked.json()).toEqual({ error: "rate_limited", detail: "Too many requests — please wait before trying again" });
    expect(await trialCount(env, "family@example.com")).toBe(0);
  });
});

describe("verified household trial eligibility", () => {
  it("refuses an unverified request even with a claimed household", async () => {
    const env = { ...makeEnv(), HOUSEHOLDS: undefined };
    const res = await handleTrial(trialRequest({ email: "a@example.com", household: "forged" }), env, createSlidingWindowLimiter());
    expect(res.status).toBe(403);
    expect(await trialCount(env, "a@example.com")).toBe(0);
  });

  it("serializes two verified emails and reviews a different household at the same residence", async () => {
    let household = "first";
    let independentReview = false;
    const env = { ...makeEnv(), HOUSEHOLDS: { resolve: async () => ({
      household, activated: true, activatedAt: new Date(Date.now()).toISOString(), adultVerified: true, canPurchase: true,
      residenceToken: "opaque-shared-residence", independentReview,
    }) } };
    const run = (email: string) => handleTrial(trialRequest({ email }), env, createSlidingWindowLimiter());
    await Promise.all([run("a@example.com"), run("b@example.com")]);
    expect(await trialCount(env, "a@example.com") + await trialCount(env, "b@example.com")).toBe(1);
    household = "second";
    expect((await run("c@example.com")).status).toBe(409);
    independentReview = true;
    expect((await run("c@example.com")).status).toBe(200);
    expect(await trialCount(env, "c@example.com")).toBe(1);
  });
});
