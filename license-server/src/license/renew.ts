import type { Env } from "../types";
import { decodeLicensePayload } from "./encode";
import { mintPaidLicenseKey, signedExpiry } from "./issue";

/** Give a paid license a key signed for the term it has paid for, when its
 * current one ends sooner. The earlier key keeps naming the same license.
 * Safe to repeat: two at once leave one new key. Returns whether it changed. */
export async function ensureTermKey(env: Env, licenseId: string): Promise<boolean> {
  const row = await env.DB.prepare(`select l.license_key,l.valid_until,l.tier,l.seats,c.email
    from licenses l join customers c on c.id=l.customer_id
    where l.id=? and l.status='active' and l.payment_provider='stripe' and l.valid_until is not null`)
    .bind(licenseId).first<{ license_key: string; valid_until: string; tier: string; seats: number; email: string }>();
  if (!row || row.tier !== "core") return false;
  const signed = decodeLicensePayload(row.license_key)?.expires;
  // A key we cannot read was not minted here; leave it alone.
  if (typeof signed !== "string" || signed >= signedExpiry(row.valid_until)) return false;
  const next = await mintPaidLicenseKey({
    privateKeyPem: env.ED25519_PRIVATE_KEY, licenseId, customerEmail: row.email,
    entitlement: { tier: "core", seats: row.seats }, validUntil: row.valid_until, environment: env.BEDE_ENVIRONMENT,
  });
  // The old key is kept first, so it never stops naming the license.
  await env.DB.prepare("insert into license_keys(license_key,license_id,replaced_at) values (?,?,?) on conflict do nothing")
    .bind(row.license_key, licenseId, new Date().toISOString()).run();
  const changed = await env.DB.prepare("update licenses set license_key=? where id=? and license_key=?")
    .bind(next, licenseId, row.license_key).run();
  return changed.meta.changes === 1;
}
