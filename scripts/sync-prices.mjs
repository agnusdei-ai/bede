#!/usr/bin/env node
// Edit family_pricing in license-server/src/pricing.json, then run this.
// --check reports stale files and writes nothing.
import { readFileSync, writeFileSync } from "node:fs";

const root = new URL("../", import.meta.url);
const check = process.argv.includes("--check");
const priceFile = new URL("license-server/src/pricing.json", root);
const data = JSON.parse(readFileSync(priceFile, "utf8"));
const t = data.family_pricing;
// Whole dollars, rounded down, so the saving is never less than stated.
const yearly = (off) => Math.floor((t.monthly_cents * (100 - off) * 12) / 10000) * 100;
const annual = yearly(t.annual_prepay_discount_percent);
const founding = yearly(t.founding_annual_discount_percent);
const usd = (c) => "$" + (c / 100).toLocaleString("en-US", { minimumFractionDigits: c % 100 ? 2 : 0 });

for (const plan of data.plans.filter((p) => p.audience === "family")) {
  plan.amount_cents = plan.founding ? founding : annual;
  if (plan.deposit) plan.deposit.balance_cents = founding - plan.deposit.amount_cents;
}

const parts = [
  `<strong>${usd(t.monthly_cents)} a month</strong>.`,
  `Pay a year in advance and save ${t.annual_prepay_discount_percent}%: <strong>${usd(annual)} a year</strong>.`,
  `Founding families (first ${t.founding_households}) on an annual contract: <strong>${usd(founding)} a year</strong>, kept while you renew.`,
];
const text = { monthly: usd(t.monthly_cents), sentence: parts.join(" "), list: parts.map((p) => `<li>${p}</li>`).join("") };

const stale = [];
function save(url, before, after, name) {
  if (before === after) return;
  stale.push(name);
  if (!check) writeFileSync(url, after);
}
save(priceFile, readFileSync(priceFile, "utf8"), JSON.stringify(data, null, 2) + "\n", "pricing.json");
for (const name of ["site/index.html", "site/homeschool/index.html", "site/faq/index.html", "docs/marketing/membership-pricing.html"]) {
  const url = new URL(name, root);
  const before = readFileSync(url, "utf8");
  save(url, before, before.replace(/(<!--price:(\w+)-->)[\s\S]*?(<!--\/price-->)/g, (_, a, key, b) => {
    if (!(key in text)) throw new Error(`${name}: unknown price key ${key}`);
    return a + text[key] + b;
  }), name);
}
console.log(stale.length ? `${check ? "Stale" : "Updated"}: ${stale.join(", ")}` : "Prices are in sync.");
if (check && stale.length) process.exit(1);
