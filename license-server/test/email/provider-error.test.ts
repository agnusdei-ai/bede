/**
 * A send Resend refused keeps only the HTTP status and Resend's own short
 * error name. Its response body can echo the request, the recipient's address
 * among it, so it never reaches a log line or license_deliveries.last_error.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import { ResendDeliveryError, createResendClient, providerErrorCode, sendFailureReason } from "../../src/email/resend";

const MAIL = {
  RESEND_API_KEY: "re_test",
  RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
  EMAIL_RECIPIENT_ALLOWLIST: "family@agnusdei.ai",
};

afterEach(() => vi.unstubAllGlobals());

describe("a refused send", () => {
  it("throws with the status and Resend's error name, never the body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json(
          { statusCode: 422, name: "validation_error", message: "Invalid `to` field: family@agnusdei.ai is not valid" },
          { status: 422 },
        ),
      ),
    );
    const err = await createResendClient(MAIL)
      .send({ to: "family@agnusdei.ai", subject: "s", html: "h" })
      .catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ResendDeliveryError);
    expect((err as Error).message).toBe("Resend delivery failed (422 validation_error)");
    expect((err as Error).message).not.toContain("@");
    expect(sendFailureReason(err)).toBe("resend_422_validation_error");
  });

  it("drops a provider name that is not a short token, and a body that is not JSON", async () => {
    expect(providerErrorCode("family@agnusdei.ai")).toBeNull();
    expect(providerErrorCode("a b")).toBeNull();
    expect(providerErrorCode(42)).toBeNull();
    vi.stubGlobal("fetch", vi.fn(async () => new Response("upstream says family@agnusdei.ai", { status: 503 })));
    const err = await createResendClient(MAIL)
      .send({ to: "family@agnusdei.ai", subject: "s", html: "h" })
      .catch((e: unknown) => e);
    expect((err as Error).message).toBe("Resend delivery failed (503)");
    expect(sendFailureReason(err)).toBe("resend_503");
  });

  it("reduces any other error to its type, never its message", () => {
    expect(sendFailureReason(new TypeError("fetch failed for family@agnusdei.ai"))).toBe("TypeError");
    expect(sendFailureReason("family@agnusdei.ai")).toBe("error");
  });
});
