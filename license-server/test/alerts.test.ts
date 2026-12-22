/**
 * Operator alerts (src/alerts.ts): sent to OPERATOR_ALERT_EMAIL through the
 * real mail client, logged and never thrown when that address is missing or
 * the send fails.
 */

import { describe, expect, it, vi } from "vitest";
import type { Env } from "../src/types";
import { sendOperatorAlert } from "../src/alerts";
import { alertIfNeeded } from "../src/reconcile";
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
      { DB: createTestD1(), ...MAIL, OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai" } as Env,
      { subject: "S", lines: ["one", "two"] },
    );
    expect(outcome).toBe("sent");
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string).to).toBe("ops@agnusdei.ai");
  });

  it("a failing send never throws into the reconciliation that asked for it", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("down", { status: 500 })));
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const env = { DB: createTestD1(), ...MAIL, OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai" } as Env;
    const run = { outcome: "error" as const, detail: "stripe_request_failed" as const, checked: 0, changed: 0, failed: [] };
    await expect(alertIfNeeded(env, new Date().toISOString(), run)).resolves.toBe("failed");
    // Not recorded as sent, so the next run tries again.
    expect(await env.DB.prepare("select count(*) as n from reconciliation_runs where scope = 'stripe_alert'").first()).toEqual({ n: 0 });
    errors.mockRestore();
  });
});
