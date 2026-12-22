#!/usr/bin/env node
/**
 * The 51-jurisdiction tax matrix against a STAGING Worker in Stripe TEST mode.
 *
 * Status: NOT RUN. No staging Worker and no test keys exist yet. Running this
 * is the staging verification docs/DECISIONS.md entry 69 asks for before
 * production checkout opens; the vitest matrix (test/checkout_tax.test.ts)
 * covers application behaviour against mock Stripe answers only.
 *
 *   STAGING_URL=https://bede-license-server-staging.<sub>.workers.dev \
 *   STRIPE_TEST_KEY=sk_test_... \
 *   node scripts/tax-matrix-staging.mjs > tax-matrix-staging.json
 *
 * For each of the 50 states and D.C. it posts a sample billing address (a
 * state capital's ZIP code, from scripts/tax-matrix-addresses.json) to
 * /checkout/family-annual and records what the Worker decided. Where the
 * Worker created a Checkout Session, it reads that session back from Stripe
 * test mode with STRIPE_TEST_KEY and records Stripe's own tax figure and
 * automatic-tax status beside the Worker's. Nothing is paid: sessions are
 * left to expire.
 *
 * The checkout route allows 10 requests an hour from one address, so by
 * default the script waits DELAY_SECONDS (361) between requests: about five
 * hours for all 51. A lower DELAY_SECONDS will be refused by the Worker.
 * It refuses a live key.
 */

import { readFileSync } from "node:fs";

const base = (process.env.STAGING_URL ?? "").replace(/\/+$/, "");
const key = process.env.STRIPE_TEST_KEY ?? "";
const delay = Number(process.env.DELAY_SECONDS ?? "361");
if (!/^https:\/\//.test(base)) throw new Error("STAGING_URL must be the staging Worker's https origin");
if (!key.startsWith("sk_test_") && !key.startsWith("rk_test_")) throw new Error("STRIPE_TEST_KEY must be a Stripe TEST key");

const addresses = JSON.parse(readFileSync(new URL("./tax-matrix-addresses.json", import.meta.url), "utf8")).addresses;
const sleep = (s) => new Promise((r) => setTimeout(r, s * 1000));

async function stripeSession(id) {
  const res = await fetch(`https://api.stripe.com/v1/checkout/sessions/${encodeURIComponent(id)}`, {
    headers: { authorization: `Bearer ${key}` },
  });
  if (!res.ok) return { error: `stripe ${res.status}` };
  const s = await res.json();
  if (s.livemode) throw new Error("a live session came back; stopping");
  return { amount_tax: s.total_details?.amount_tax ?? null, amount_total: s.amount_total ?? null, automatic_tax: s.automatic_tax?.status ?? null };
}

const rows = [];
for (const [i, a] of addresses.entries()) {
  if (i > 0) await sleep(delay);
  const res = await fetch(`${base}/checkout/family-annual`, {
    method: "POST",
    headers: { accept: "application/json", "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ email: "family@example.com", line1: a.line1, city: a.city, state: a.state, postal_code: a.postal_code }),
  });
  const body = await res.json().catch(() => ({}));
  const row = {
    destination: `US-${a.state}`,
    http_status: res.status,
    tax_status: body.tax_status ?? "blocked",
    block_reason: body.error ?? null,
    tax_cents: body.tax_cents ?? null,
    zero_tax_reason: body.tax_status === "established_zero" ? (body.tax_reasons ?? []).join(",") : null,
    stripe_session: body.session_id ? await stripeSession(body.session_id) : null,
  };
  if (row.stripe_session && row.stripe_session.amount_tax !== null && row.tax_cents !== null) {
    row.matches_stripe_checkout = row.stripe_session.amount_tax === row.tax_cents;
  }
  rows.push(row);
  process.stderr.write(`${row.destination} ${row.http_status} ${row.tax_status}${row.block_reason ? ` ${row.block_reason}` : ""}\n`);
}
process.stdout.write(`${JSON.stringify({ ran_at: new Date().toISOString(), staging: base, rows }, null, 2)}\n`);
