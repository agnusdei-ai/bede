/**
 * Operator alerts (src/alerts.ts): sent to OPERATOR_ALERT_EMAIL through the
 * real mail client, logged and never thrown when that address is missing or
 * the send fails.
 */

import { describe, expect, it, vi } from "vitest";
import type { Env } from "../src/types";
import { sendOperatorAlert } from "../src/alerts";
import { alertIfNeeded } from "../src/reconcile";
import { beginFulfilment, markFailed } from "../src/fulfilment";
import { createTestD1 } from "./helpers/d1sqlite";

const MAIL = { RESEND_API_KEY: "re_test", RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>" };

describe("operator alerts", () => {
  it("unset: nothing is sent, the subject is logged as an error, and it reports unconfigured", async () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const outcome = await sendOperatorAlert({ DB: createTestD1(), ...MAIL } as Env, { subject: "Test subject", lines: ["x"] });
    expect(outcome).toBe("unconfigured");
    expect(errors.mock.calls.flat().join(" ")).toContain("OPERATOR_ALERT_EMAIL is not set — Test subject");
    errors.mockRestore();
  });

  it("set: one send, to that address", async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ id: "e1" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);
    const outcome = await sendOperatorAlert(
      { DB: createTestD1(), ...MAIL, OPERATOR_ALERT_EMAIL: "ops@example.invalid" } as Env,
      { subject: "S", lines: ["one", "two"] },
    );
    expect(outcome).toBe("sent");
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string).to).toBe("ops@example.invalid");
  });

  it("a failing send never throws into the reconciliation that asked for it", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("down", { status: 500 })));
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const env = { DB: createTestD1(), ...MAIL, OPERATOR_ALERT_EMAIL: "ops@example.invalid" } as Env;
    const begun = await beginFulfilment(env.DB, {
      kind: "issue",
      source: "webhook",
      provider: "stripe",
      externalSubscriptionId: "sub_1",
      nowIso: "2026-01-01T00:00:00.000Z",
    });
    await markFailed(env.DB, begun.operationId, "database_error", "2026-01-01T00:00:00.000Z");
    await expect(alertIfNeeded(env, new Date().toISOString(), null)).resolves.toBe("failed");
    // Not marked as alerted, so the next tick tries again.
    expect(await env.DB.prepare("select alerted_at from fulfilments").bind().first()).toEqual({ alerted_at: null });
    errors.mockRestore();
  });
});
