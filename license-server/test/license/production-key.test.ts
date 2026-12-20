/**
 * A staging Worker must never sign with production's key: anything it signed
 * would unlock a real install. The production public key is copied into
 * src/license/sign.ts from homeschool-api/core/licensing.py, and this file
 * holds the two copies together.
 */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it } from "vitest";
import {
  PRODUCTION_PUBLIC_KEY_PEM,
  PRODUCTION_SIGNING,
  ProductionKeyInStagingError,
  isProductionSigningKey,
  publicKeyFromPrivatePem,
  signLicenseKey,
  pemToDer,
} from "../../src/license/sign";
import { handleHealth } from "../../src/routes/health";
import { fulfilIssue } from "../../src/fulfil_issue";
import { beginFulfilment, classifyIssueError } from "../../src/fulfilment";
import type { Env } from "../../src/types";
import type { LicensePayload } from "../../src/license/encode";
import { createTestD1 } from "../helpers/d1sqlite";
import { VECTOR } from "../vectors/cross-language";

const PAYLOAD = JSON.parse(VECTOR.payload_json) as LicensePayload;
const QUIET = { info: () => {}, error: () => {} };

afterEach(() => {
  PRODUCTION_SIGNING.publicKeyPem = PRODUCTION_PUBLIC_KEY_PEM;
});

/** Pretend the test vector's key is production's. */
function vectorIsProduction(): void {
  PRODUCTION_SIGNING.publicKeyPem = VECTOR.public_key_pem;
}

describe("the production public key", () => {
  it("matches PUBLIC_KEY_PEM in homeschool-api/core/licensing.py byte for byte", () => {
    const python = readFileSync(
      fileURLToPath(new URL("../../../homeschool-api/core/licensing.py", import.meta.url)),
      "utf8",
    );
    const match = python.match(/PUBLIC_KEY_PEM = """(-----BEGIN PUBLIC KEY-----[\s\S]*?-----END PUBLIC KEY-----)"""/);
    expect(match).not.toBeNull();
    expect(PRODUCTION_PUBLIC_KEY_PEM).toBe(match![1]);
  });

  it("derives a private key's public half correctly, and the test key is not production's", async () => {
    const spki = pemToDer(VECTOR.public_key_pem);
    expect([...(await publicKeyFromPrivatePem(VECTOR.private_key_pem))]).toEqual([...spki.slice(spki.length - 32)]);
    expect(await isProductionSigningKey(VECTOR.private_key_pem)).toBe(false);
  });
});

describe("staging refuses production's key", () => {
  it("signing refuses it on staging, and only on staging", async () => {
    vectorIsProduction();
    await expect(signLicenseKey(VECTOR.private_key_pem, PAYLOAD, "staging")).rejects.toBeInstanceOf(
      ProductionKeyInStagingError,
    );
    expect(await signLicenseKey(VECTOR.private_key_pem, PAYLOAD, "production")).toBe(VECTOR.license_key);
    expect(await signLicenseKey(VECTOR.private_key_pem, PAYLOAD)).toBe(VECTOR.license_key);
  });

  it("/v1/health's signing_key check fails on staging holding it", async () => {
    vectorIsProduction();
    const base = {
      DB: createTestD1(),
      ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
      RESEND_API_KEY: "re_x",
      RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>",
    };
    const staging = await (await handleHealth({ ...base, BEDE_ENVIRONMENT: "staging" } as Env)).json();
    expect((staging as { checks: { signing_key: boolean } }).checks.signing_key).toBe(false);
    const production = await (await handleHealth({ ...base, BEDE_ENVIRONMENT: "production" } as Env)).json();
    expect((production as { checks: { signing_key: boolean } }).checks.signing_key).toBe(true);
  });

  it("a staging purchase is not issued with it, and the failure classifies as signing_key_invalid", async () => {
    vectorIsProduction();
    const env = {
      DB: createTestD1(),
      ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
      RESEND_API_KEY: "re_x",
      RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>",
      STRIPE_PRICE_ID_ANNUAL: "price_test_family",
      BEDE_ENVIRONMENT: "staging",
    } as Env;
    const begun = await beginFulfilment(env.DB, {
      kind: "issue",
      source: "webhook",
      provider: "stripe",
      externalSubscriptionId: "sub_1",
      priceId: "price_test_family",
      customerEmail: "family@families.agnusdei.ai",
      nowIso: new Date().toISOString(),
    });
    const err = await fulfilIssue(env, begun.operationId, QUIET).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ProductionKeyInStagingError);
    expect(classifyIssueError(err)).toBe("signing_key_invalid");
    expect(await env.DB.prepare("select count(*) as n from licenses").bind().first()).toEqual({ n: 0 });
  });
});
