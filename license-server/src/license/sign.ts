/**
 * Ed25519 signing under the Workers runtime — the port D1's spike proved and
 * the cross-language vector keeps proven.
 *
 * The private key arrives as a PEM "PRIVATE KEY" block (PKCS#8, the format
 * scripts/generate_license_keypair.py mints and the operator pastes via
 * `wrangler secret put`). WebCrypto imports it with AlgorithmIdentifier
 * "Ed25519" (name-only; the PKCS#8 DER carries the curve). Signing is
 * deterministic (RFC 8032), so the committed vector's signature is stable
 * forever — see test/license_signing.test.ts.
 *
 * This is the one place PEM unwrpping happens; it is deliberately strict —
 * a wrong key format must fail LOUDLY here, never silently produce a license
 * no family instance can verify (spec D1's failure mode).
 */

import { b64urlEncode, canonicalDumps, type LicensePayload } from "./encode";

/** Strip PEM armor + base64 → DER bytes. Accepts either private ("PRIVATE
 * KEY", PKCS#8) or public ("PUBLIC KEY", SPKI) labels — the caller's
 * importKey call decides what the bytes must mean. */
export function pemToDer(pem: string): Uint8Array {
  const body = pem
    .split(/\r?\n/)
    .filter((line) => line.length > 0 && !line.startsWith("-----"))
    .join("");
  if (body.length === 0) {
    throw new Error("PEM block carries no base64 body");
  }
  const normalized = body.replace(/\s/g, "");
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(normalized)) {
    throw new Error("PEM body is not valid base64 — wrong key format?");
  }
  const binary = atob(normalized);
  const der = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) der[i] = binary.charCodeAt(i);
  return der;
}

/** Import the PEM private key for Ed25519 signing. Throws (never falls back)
 * if the runtime refuses the format — the spec's explicit STOP condition. */
export async function importPrivateKeyPem(pem: string): Promise<CryptoKey> {
  return crypto.subtle.importKey(
    "pkcs8",
    pemToDer(pem) as BufferSource,
    "Ed25519",
    false,
    ["sign"],
  );
}

/**
 * PRODUCTION's public key: a copy of PUBLIC_KEY_PEM in
 * homeschool-api/core/licensing.py, which every installed Bede verifies
 * against. test/license/production-key.test.ts fails if the two drift.
 *
 * A staging Worker must never hold the matching private key: anything it
 * signed would unlock a real install. With BEDE_ENVIRONMENT=staging, signing
 * refuses that key and /v1/health's signing_key check fails.
 */
export const PRODUCTION_PUBLIC_KEY_PEM = `-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAef0DjgUiPeg/2VsMLua/zi9uuIm1tQmE4htIvj/f0vQ=
-----END PUBLIC KEY-----`;

/** What isProductionSigningKey compares against. An object so a test can
 * point it at a throwaway keypair's public key; nothing in src/ writes it. */
export const PRODUCTION_SIGNING: { publicKeyPem: string } = { publicKeyPem: PRODUCTION_PUBLIC_KEY_PEM };

/** Thrown when a staging Worker is asked to sign with production's key. The
 * message names the private key, so fulfilment classifies it as
 * signing_key_invalid. */
export class ProductionKeyInStagingError extends Error {
  constructor() {
    super("the staging private key is production's signing key; refusing to sign");
    this.name = "ProductionKeyInStagingError";
  }
}

function b64urlDecode(text: string): Uint8Array {
  const b64 = text.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((text.length + 3) % 4);
  const binary = atob(b64);
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i);
  return out;
}

/** The raw 32-byte Ed25519 public key a PKCS#8 private key belongs to. */
export async function publicKeyFromPrivatePem(pem: string): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey("pkcs8", pemToDer(pem) as BufferSource, "Ed25519", true, ["sign"]);
  const jwk = (await crypto.subtle.exportKey("jwk", key)) as { x?: string };
  if (typeof jwk.x !== "string") throw new Error("private key export carried no public half");
  return b64urlDecode(jwk.x);
}

/** Whether this private key is production's (its public half equals
 * PRODUCTION_PUBLIC_KEY_PEM's). */
export async function isProductionSigningKey(privateKeyPem: string): Promise<boolean> {
  const derived = await publicKeyFromPrivatePem(privateKeyPem);
  const spki = pemToDer(PRODUCTION_SIGNING.publicKeyPem);
  const production = spki.slice(spki.length - 32);
  return derived.length === 32 && derived.every((byte, i) => byte === production[i]);
}

/** Refuse production's key on a staging deployment. */
export async function assertSigningKeyAllowed(privateKeyPem: string, environment: string | undefined): Promise<void> {
  if (environment === "staging" && (await isProductionSigningKey(privateKeyPem))) {
    throw new ProductionKeyInStagingError();
  }
}

/** Sign the payload and emit the exact wire string: unpadded base64url of the
 * canonical payload JSON, ".", unpadded base64url of the 64-byte signature.
 * `environment` is the deployment's BEDE_ENVIRONMENT: on staging,
 * production's key is refused. */
export async function signLicenseKey(
  privateKeyPem: string,
  payload: LicensePayload,
  environment?: string,
): Promise<string> {
  await assertSigningKeyAllowed(privateKeyPem, environment);
  const key = await importPrivateKeyPem(privateKeyPem);
  const payloadJson = canonicalDumps(payload);
  const payloadBytes = new TextEncoder().encode(payloadJson);
  const signature = await crypto.subtle.sign(
    "Ed25519",
    key,
    payloadBytes as BufferSource,
  );
  return `${b64urlEncode(payloadBytes)}.${b64urlEncode(new Uint8Array(signature))}`;
}

/** License payload fields — frozen to match core/licensing.py's parser and
 * scripts/issue_license.py's signer exactly. */
export interface LicensePayloadFields {
  /** License id (uuid) — also the licenses row id. */
  id: string;
  /** The customer email the key was issued to. */
  licensee: string;
  /** Signed tier: "core" for the annual Family membership, "trial" for the
   * self-serve trial — both in core/licensing.py's frozen vocabulary. */
  tier: "core" | "trial";
  /** Household seat cap: 6 children. */
  seats: number;
  /** Issue date, YYYY-MM-DD (UTC). */
  issued: string;
  /** Nominal expiry, YYYY-MM-DD (UTC) — +5 years for paid licenses; the
   * server's valid_until is the live truth the instance heartbeats for. */
  expires: string;
}

export function buildLicensePayload(fields: LicensePayloadFields): LicensePayload {
  return {
    id: fields.id,
    licensee: fields.licensee,
    tier: fields.tier,
    seats: fields.seats,
    issued: fields.issued,
    expires: fields.expires,
  };
}
