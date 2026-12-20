/**
 * The scheduled reconciliation (src/reconcile.ts) over real SQLite, with the
 * Stripe calls replaced by a stub satisfying ReconcileDeps. The real config
 * module is used: the price comes from STRIPE_PRICE_ID_ANNUAL, exactly as in
 * production.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { VECTOR } from "./vectors/cross-language";
import { beginFulfilment, markFailed } from "../src/fulfilment";
import {
  FULFILMENT_WINDOW_MINUTES,
  alertIfNeeded,
  reconcileLocal,
  reconcileStripe,
  type PaidInvoice,
  type ReconcileDeps,
} from "../src/reconcile";
import { issueLicenseForEvent } from "../src/license/issue";
import { ANNUAL_FAMILY_ENTITLEMENT } from "../src/license/entitlements";

const { sendSpy } = vi.hoisted(() => ({
  sendSpy: vi.fn<(input: { to: string; subject: string; html: string }) => Promise<void>>(),
}));
vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

const PRICE = "price_test_family";
const ALERTS = "operator@example.invalid";
const QUIET = { info: () => {}, error: () => {} };

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    STRIPE_SECRET_KEY: "sk_test_reconcile",
    STRIPE_WEBHOOK_SECRET: "whsec_x",
    STRIPE_PRICE_ID_ANNUAL: PRICE,
    OPERATOR_ALERT_EMAIL: ALERTS,
    ...overrides,
  } as Env;
}

/** Thirty-one minutes from now: past the fulfilment window. */
const later = (minutes = FULFILMENT_WINDOW_MINUTES + 1) => new Date(Date.now() + minutes * 60_000).toISOString();
const nowUnix = () => Math.floor(Date.now() / 1000);

async function count(db: D1Database, sql: string): Promise<number> {
  return (await db.prepare(sql).bind().first<{ n: number }>())?.n ?? -1;
}

async function failedIssueRow(env: Env, code: "unmapped_price" | "database_error" = "unmapped_price"): Promise<string> {
  const begun = await beginFulfilment(env.DB, {
    kind: "issue",
    source: "webhook",
    provider: "stripe",
    externalEventId: "evt_1",
    externalSubscriptionId: "sub_1",
    externalCustomerId: "cus_1",
    priceId: PRICE,
    customerEmail: "family@example.com",
    nowIso: new Date().toISOString(),
  });
  await markFailed(env.DB, begun.operationId, code, new Date().toISOString());
  return begun.operationId;
}

function stubDeps(
  invoices: PaidInvoice[],
  status: string | null = "active",
  truncated = false,
): ReconcileDeps & { calls: number; createdSince: number[] } {
  const deps = {
    calls: 0,
    createdSince: [] as number[],
    async listPaidInvoices(createdSinceUnix: number) {
      deps.calls += 1;
      deps.createdSince.push(createdSinceUnix);
      return { invoices, truncated };
    },
    async retrieveSubscriptionStatus() {
      return status;
    },
    async retrieveCustomerEmail() {
      return "family@example.com";
    },
  };
  return deps;
}

/** A Stripe that says every subscription is live. */
const LIVE: ReconcileDeps = {
  async listPaidInvoices() {
    return { invoices: [], truncated: false };
  },
  async retrieveSubscriptionStatus() {
    return "active";
  },
  async retrieveCustomerEmail() {
    return "family@example.com";
  },
};

const FIRST_INVOICE: PaidInvoice = {
  id: "in_first",
  subscriptionId: "sub_1",
  billingReason: "subscription_create",
  paidAt: 0,
  customerId: "cus_1",
  customerEmail: "family@example.com",
  priceId: PRICE,
  periodEnd: null,
};

const licenceEmails = () => sendSpy.mock.calls.filter(([i]) => i.to === "family@example.com");
const alertEmails = () => sendSpy.mock.calls.filter(([i]) => i.to === ALERTS);

beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockResolvedValue(undefined);
});

describe("the local pass", () => {
  it("issues a purchase that failed for an unmapped price once the price is set", async () => {
    const env = makeEnv({ STRIPE_PRICE_ID_ANNUAL: "" });
    const op = await failedIssueRow(env);
    // Still unset: the retry fails again and issues nothing.
    await reconcileLocal(env, later(), QUIET, LIVE);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);

    const configured = { ...env, STRIPE_PRICE_ID_ANNUAL: PRICE } as Env;
    const run = await reconcileLocal(configured, later(FULFILMENT_WINDOW_MINUTES * 3), QUIET, LIVE);
    expect(run.retried).toBe(1);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    const row = await env.DB.prepare("select state from fulfilments where operation_id = ?").bind(op).first<{ state: string }>();
    expect(row!.state).toBe("delivered");
    expect(licenceEmails()).toHaveLength(1);
  });

  it("an unmapped price is still issued after more retries than the cap, once the price is back", async () => {
    const env = makeEnv({ STRIPE_PRICE_ID_ANNUAL: "" });
    const op = await failedIssueRow(env);
    await env.DB.prepare("update fulfilments set attempts = 40 where operation_id = ?").bind(op).run();
    const configured = { ...env, STRIPE_PRICE_ID_ANNUAL: PRICE } as Env;
    await reconcileLocal(configured, later(), QUIET, LIVE);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
  });

  it("two overlapping passes retry once and issue one licence", async () => {
    const env = makeEnv();
    await failedIssueRow(env, "database_error");
    const at = later();
    await Promise.all([reconcileLocal(env, at, QUIET, LIVE), reconcileLocal(env, at, QUIET, LIVE)]);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    expect(await count(env.DB, "select attempts as n from fulfilments")).toBe(2);
    expect(licenceEmails()).toHaveLength(1);
  });

  it("never issues a retried purchase whose subscription has since been cancelled", async () => {
    const env = makeEnv();
    const op = await failedIssueRow(env, "database_error");
    const run = await reconcileLocal(env, later(), QUIET, stubDeps([], "canceled"));
    expect(run.retried).toBe(0);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    expect(licenceEmails()).toHaveLength(0);
    const row = await env.DB.prepare("select state, error_code from fulfilments where operation_id = ?").bind(op).first();
    expect(row).toEqual({ state: "failed", error_code: "subscription_not_live" });
    // Terminal: a later tick with a live answer does not bring it back.
    await reconcileLocal(env, later(FULFILMENT_WINDOW_MINUTES * 4), QUIET, LIVE);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    const ledger = await env.DB
      .prepare("select outcome, actor_kind from billing_events where action = 'license_issued'")
      .bind()
      .first();
    expect(ledger).toEqual({ outcome: "refused", actor_kind: "system_cron" });
  });

  it("issues nothing when Stripe cannot be asked, and says so", async () => {
    const env = makeEnv();
    const op = await failedIssueRow(env, "database_error");
    const broken: ReconcileDeps = {
      ...LIVE,
      async retrieveSubscriptionStatus() {
        throw Object.assign(new Error("down"), { statusCode: 500 });
      },
    };
    const run = await reconcileLocal(env, later(), QUIET, broken);
    expect(run.unavailable).toBe(1);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    const row = await env.DB.prepare("select state, error_code from fulfilments where operation_id = ?").bind(op).first();
    expect(row).toEqual({ state: "failed", error_code: "subscription_check_unavailable" });
    const recorded = await env.DB.prepare("select outcome, detail_code from reconciliation_runs where scope = 'local'").bind().first();
    expect(recorded).toEqual({ outcome: "unavailable", detail_code: "subscription_check_unavailable" });
    // No key at all is the same answer, not a silent issue.
    const noKey = makeEnv({ STRIPE_SECRET_KEY: "" });
    await failedIssueRow(noKey, "database_error");
    expect((await reconcileLocal(noKey, later(), QUIET)).unavailable).toBe(1);
    expect(await count(noKey.DB, "select count(*) as n from licenses")).toBe(0);
    // Once Stripe answers, the purchase is issued.
    await reconcileLocal(env, later(FULFILMENT_WINDOW_MINUTES * 4), QUIET, LIVE);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
  });

  it("fills in the address of a row stored without one, from Stripe, before issuing", async () => {
    const env = makeEnv();
    const op = await failedIssueRow(env, "unmapped_price");
    await env.DB.prepare("update fulfilments set customer_email = null where operation_id = ?").bind(op).run();
    await reconcileLocal(env, later(), QUIET, LIVE);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    expect(licenceEmails()).toHaveLength(1);
  });

  it("leaves a row alone inside the fulfilment window", async () => {
    const env = makeEnv();
    await failedIssueRow(env, "database_error");
    await reconcileLocal(env, new Date().toISOString(), QUIET);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
  });
});

describe("the Stripe pass", () => {
  it("issues a paid subscription that left no record, once, and the webhook later issues nothing more", async () => {
    const env = makeEnv();
    const deps = stubDeps([{ ...FIRST_INVOICE, paidAt: nowUnix() - 3600 }]);
    const first = await reconcileStripe(env, new Date().toISOString(), deps, QUIET);
    expect(first).toMatchObject({ outcome: "ok", retried: 1 });
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    const second = await reconcileStripe(env, new Date().toISOString(), deps, QUIET);
    expect(second.retried).toBe(0);
    // The webhook arriving afterwards cannot mint a second licence.
    const late = await issueLicenseForEvent({
      db: env.DB,
      event: {
        external_event_id: "evt_late",
        type: "subscription_created",
        customer_email: "family@example.com",
        external_customer_id: "cus_1",
        external_subscription_id: "sub_1",
        tier: "core",
        seats: 6,
        provider: "stripe",
        price_id: PRICE,
      },
      entitlement: { ...ANNUAL_FAMILY_ENTITLEMENT, priceId: PRICE },
      privateKeyPem: VECTOR.private_key_pem,
      logger: QUIET,
    });
    expect(late.reason).toBe("already_issued");
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    const ledger = await env.DB
      .prepare("select actor_kind from billing_events where action = 'license_issued'")
      .bind()
      .first<{ actor_kind: string }>();
    expect(ledger!.actor_kind).toBe("system_cron");
  });

  it("does not touch an invoice paid inside the fulfilment window (the webhook is still on its way)", async () => {
    const env = makeEnv();
    const run = await reconcileStripe(env, new Date().toISOString(), stubDeps([{ ...FIRST_INVOICE, paidAt: nowUnix() - 60 }]), QUIET);
    expect(run.checked).toBe(0);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
  });

  it("issues nothing for a subscription no longer live, leaves a row the alert names, and the local pass does not issue it later", async () => {
    const env = makeEnv();
    const run = await reconcileStripe(env, new Date().toISOString(), stubDeps([{ ...FIRST_INVOICE, paidAt: nowUnix() - 3600 }], "canceled"), QUIET);
    expect(run.stranded).toBe(1);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    const row = await env.DB.prepare("select state, error_code from fulfilments").bind().first<{ state: string; error_code: string }>();
    expect(row).toEqual({ state: "failed", error_code: "subscription_not_live" });
    // The next ticks of the local pass must not undo the Stripe pass's
    // judgement and email a licence for a cancelled, refunded subscription.
    await reconcileLocal(env, later(), QUIET, LIVE);
    await reconcileLocal(env, later(FULFILMENT_WINDOW_MINUTES * 4), QUIET, LIVE);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    expect(licenceEmails()).toHaveLength(0);
    expect(await alertIfNeeded(env, later(), "ok")).toBe("sent");
  });

  it("a list longer than one run reads is recorded as partial and alerted, never as ok", async () => {
    const env = makeEnv();
    const run = await reconcileStripe(env, new Date().toISOString(), stubDeps([], "active", true), QUIET);
    expect(run.outcome).toBe("partial");
    const recorded = await env.DB.prepare("select outcome, detail_code from reconciliation_runs where scope = 'stripe'").bind().first();
    expect(recorded).toEqual({ outcome: "partial", detail_code: "stripe_list_truncated" });
    expect(await alertIfNeeded(env, new Date().toISOString(), "partial")).toBe("sent");
    expect(alertEmails()[0]![0].html).toContain("did not finish");
  });

  it("lists invoices created far enough back to find a renewal paid after weeks of dunning", async () => {
    const env = makeEnv();
    const deps = stubDeps([]);
    await reconcileStripe(env, new Date().toISOString(), deps, QUIET);
    expect(deps.createdSince[0]).toBeLessThanOrEqual(nowUnix() - 30 * 86_400);
  });

  it("ignores a paid invoice on another product's price: no row, no stored email, no alert", async () => {
    const env = makeEnv();
    const other: PaidInvoice = {
      ...FIRST_INVOICE,
      id: "in_other",
      subscriptionId: "sub_other",
      customerEmail: "someone-else@example.com",
      priceId: "price_other_product",
      paidAt: nowUnix() - 3600,
    };
    const cycle: PaidInvoice = { ...other, id: "in_other_cycle", billingReason: "subscription_cycle" };
    const run = await reconcileStripe(env, new Date().toISOString(), stubDeps([other, cycle]), QUIET);
    expect(run).toMatchObject({ outcome: "ok", checked: 0, stranded: 0 });
    expect(await count(env.DB, "select count(*) as n from fulfilments")).toBe(0);
    expect(await alertIfNeeded(env, later(), "ok")).toBe("nothing_to_report");
  });

  it("a 403 from Stripe is recorded as unavailable and alerted, never as a clean run", async () => {
    const env = makeEnv();
    const deps: ReconcileDeps = {
      async listPaidInvoices() {
        throw Object.assign(new Error("permission"), { statusCode: 403 });
      },
      async retrieveSubscriptionStatus() {
        return "active";
      },
    };
    const run = await reconcileStripe(env, new Date().toISOString(), deps, QUIET);
    expect(run.outcome).toBe("unavailable");
    const recorded = await env.DB.prepare("select outcome, detail_code from reconciliation_runs where scope = 'stripe'").bind().first<{ outcome: string; detail_code: string }>();
    expect(recorded).toEqual({ outcome: "unavailable", detail_code: "stripe_permission_denied" });
    expect(await alertIfNeeded(env, new Date().toISOString(), "unavailable")).toBe("sent");
    expect(alertEmails()).toHaveLength(1);
  });

  it("without a configured price or key, records not_configured and asks Stripe nothing", async () => {
    const env = makeEnv({ STRIPE_PRICE_ID_ANNUAL: "" });
    const deps = stubDeps([]);
    expect((await reconcileStripe(env, new Date().toISOString(), deps, QUIET)).outcome).toBe("not_configured");
    expect(deps.calls).toBe(0);
  });

  it("extends a licence whose renewal webhook never arrived", async () => {
    const env = makeEnv();
    await reconcileStripe(env, new Date().toISOString(), stubDeps([{ ...FIRST_INVOICE, paidAt: nowUnix() - 3600 }]), QUIET);
    const end = "2031-01-01T00:00:00.000Z";
    const cycle: PaidInvoice = { ...FIRST_INVOICE, id: "in_cycle", billingReason: "subscription_cycle", paidAt: nowUnix() - 3600, periodEnd: end };
    const run = await reconcileStripe(env, new Date().toISOString(), stubDeps([cycle]), QUIET);
    expect(run.retried).toBe(1);
    expect((await env.DB.prepare("select valid_until from licenses").bind().first<{ valid_until: string }>())!.valid_until).toBe(end);
  });
});

describe("the operator alert", () => {
  it("one stuck purchase alerts with a count of 1 and its id, carries no customer data, and is not repeated within a day", async () => {
    const env = makeEnv({ STRIPE_PRICE_ID_ANNUAL: "" });
    const op = await failedIssueRow(env);
    expect(await alertIfNeeded(env, later(), null)).toBe("sent");
    const alert = alertEmails()[0]![0];
    expect(alert.subject).toBe("Bede licence server: 1 paid purchase(s) need attention");
    expect(alert.html).toContain(op);
    expect(alert.html).toContain("1 failed: unmapped_price.");
    expect(alert.html).not.toMatch(/@|cus_|sub_|price_/);
    expect(await alertIfNeeded(env, later(60), null)).toBe("nothing_to_report");
    expect(alertEmails()).toHaveLength(1);
  });

  it("nothing stuck means no alert", async () => {
    expect(await alertIfNeeded(makeEnv(), later(), "ok")).toBe("nothing_to_report");
    expect(sendSpy).not.toHaveBeenCalled();
  });
});

describe("a Stripe check that stays broken", () => {
  const HOUR = 3_600_000;
  const T0 = Date.now() + 365 * 24 * HOUR; // clear of any real clock edge
  const at = (hours: number) => new Date(T0 + hours * HOUR).toISOString();
  const refusing: ReconcileDeps = {
    async listPaidInvoices() {
      throw Object.assign(new Error("permission"), { statusCode: 403 });
    },
    async retrieveSubscriptionStatus() {
      return "active";
    },
  };

  it("is re-alerted every REALERT_HOURS for as long as it fails, not once per outage", async () => {
    const env = makeEnv();
    for (let h = 0; h < 72; h++) {
      const run = await reconcileStripe(env, at(h), refusing, QUIET);
      await alertIfNeeded(env, at(h), run.outcome);
    }
    expect(alertEmails()).toHaveLength(3); // hours 0, 24 and 48
  });

  it("a failed first alert is retried on the next run instead of being lost", async () => {
    const env = makeEnv();
    sendSpy.mockRejectedValueOnce(new Error("resend down"));
    for (let h = 0; h < 3; h++) {
      const run = await reconcileStripe(env, at(h), refusing, QUIET);
      await alertIfNeeded(env, at(h), run.outcome);
    }
    // Attempted at hour 0 (failed), sent at hour 1, quiet at hour 2.
    expect(alertEmails()).toHaveLength(2);
    expect(await count(env.DB, "select count(*) as n from reconciliation_runs where scope = 'stripe_alert'")).toBe(1);
  });

  it("a purchase paid during an outage longer than the lookback is still found when Stripe answers again", async () => {
    const env = makeEnv();
    // The last completed run, just before the outage.
    await reconcileStripe(env, at(-1), stubDeps([]), QUIET);
    const paidDuringOutage: PaidInvoice = { ...FIRST_INVOICE, paidAt: Math.floor((T0 + 1 * HOUR) / 1000) };
    for (let h = 0; h < 60; h++) {
      const run = await reconcileStripe(env, at(h), refusing, QUIET);
      await alertIfNeeded(env, at(h), run.outcome);
    }
    const back = await reconcileStripe(env, at(60), stubDeps([paidDuringOutage]), QUIET);
    expect(back.outcome).toBe("ok");
    expect(back.checked).toBe(1);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    // And the next run's window is anchored on that completed run again.
    const quiet = stubDeps([{ ...paidDuringOutage, id: "in_old", subscriptionId: "sub_old" }]);
    expect((await reconcileStripe(env, at(200), quiet, QUIET)).checked).toBe(0);
  });
});
