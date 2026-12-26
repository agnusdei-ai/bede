/**
 * Who a license email comes from, and where a reply goes (owner direction
 * 2026-12-16): the sender is the RESEND_FROM_ADDRESS secret, meant to be
 * `Bede <bede@agnusdei.ai>`, and every reply goes to bede@agnusdei.ai
 * (SUPPORT_EMAIL), the address the emails themselves give for questions.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import { createResendClient } from "../../src/email/resend";
import { SUPPORT_EMAIL } from "../../src/onboarding";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the email sender", () => {
  it("sends from the configured sender and asks for replies at bede@agnusdei.ai", async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ id: "email_1" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);

    const client = createResendClient({ RESEND_API_KEY: "re_test_key", RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>" });
    const result = await client.send({ to: "family@families.agnusdei.ai", subject: "Your key", html: "<p>Hi</p>" });

    expect(result).toEqual({ id: "email_1" });
    expect(SUPPORT_EMAIL).toBe("bede@agnusdei.ai");
    const [, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string)).toEqual({
      from: "Bede <bede@agnusdei.ai>",
      reply_to: "bede@agnusdei.ai",
      to: "family@families.agnusdei.ai",
      subject: "Your key",
      html: "<p>Hi</p>",
      text: "Hi",
    });
  });

  it("sends the caller's own plain-text copy when it gives one", async () => {
    const fetchSpy = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);

    const client = createResendClient({
      RESEND_API_KEY: "re_test_key",
      RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>",
      EMAIL_RECIPIENT_ALLOWLIST: "family@families.agnusdei.ai",
      BEDE_ENVIRONMENT: "staging",
    });
    await client.send({ to: "family@families.agnusdei.ai", subject: "Your key", html: "<p>Hi</p>", text: "Hello" });

    const [, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string).text).toBe("Hello");
  });
});
