/**
 * The operator runbook and the Worker's own D1 binding are two copies of one
 * operational fact, and they had drifted: docs/LICENSE_SERVER_SETUP.md told
 * the operator to `wrangler d1 create bede-license-server` and to apply
 * `license-server/schema.sql`, while wrangler.jsonc binds `bede-licenses` and
 * the schema lives at `migrations/0001_init.sql` under `migrations_dir`.
 *
 * Neither drift is cosmetic. A database created under the wrong name leaves
 * the deployed Worker's `DB` binding resolving to nothing, so every route
 * that touches storage fails at runtime; and `--file=./schema.sql` names a
 * file that does not exist, so the schema step simply cannot be run as
 * written. Both sit on the critical path to the first paid sale, and both
 * fail at deploy time rather than in any test — which is what makes this
 * worth asserting instead of trusting.
 */
import { describe, expect, it } from "vitest";
import { readFileSync, existsSync, readdirSync } from "node:fs";
import { CUSTOMER_RETRY_MIN_MINUTES } from "../src/delivery";
import { licenseDeliveryEmail } from "../src/email/resend";
import { htmlToText } from "../src/email/layout";
import { dollars, foundingPlan, standardPlan } from "../src/pricing";
import { join } from "node:path";

const ROOT = join(import.meta.dirname, "..");
const RUNBOOK = readFileSync(join(ROOT, "..", "docs", "LICENSE_SERVER_SETUP.md"), "utf8");

/** wrangler.jsonc is JSONC: strip whole-line and trailing `//` comments.
 * Deliberately not a general JSONC parser — this file is ours, and the one
 * thing read back is a string value, so the narrow strip is honest. */
function wranglerConfig(): { vars?: Record<string, string>; env?: Record<string, { vars?: Record<string, string> }>; d1_databases: { binding: string; database_name: string; database_id: string; migrations_dir?: string }[] } {
  const raw = readFileSync(join(ROOT, "wrangler.jsonc"), "utf8");
  const stripped = raw
    .split("\n")
    .map((line) => line.replace(/(^|\s)\/\/.*$/, ""))
    .join("\n");
  return JSON.parse(stripped);
}

describe("the setup runbook matches the Worker's own D1 binding", () => {
  const binding = wranglerConfig().d1_databases[0];
  if (binding === undefined) throw new Error("wrangler.jsonc declares no D1 binding");
  const migrationsDir = binding.migrations_dir;

  it("names the database wrangler actually binds, in every d1 command", () => {
    // Production's database, or the staging block's own (env.staging), and
    // the staging one only in a command that targets --env staging.
    const raw = readFileSync(join(ROOT, "wrangler.jsonc"), "utf8")
      .split("\n")
      .map((line) => line.replace(/(^|\s)\/\/.*$/, ""))
      .join("\n");
    const staging = (JSON.parse(raw) as { env?: { staging?: { d1_databases: { database_name: string }[] } } }).env
      ?.staging?.d1_databases[0]?.database_name;
    const commands = [...RUNBOOK.matchAll(/wrangler d1 (?:create|execute|migrations apply) ([A-Za-z0-9._-]+)([^\n]*)/g)];
    expect(commands.length).toBeGreaterThan(0);
    for (const match of commands) {
      if (match[1] === staging && match[0].includes("migrations apply")) {
        expect(match[2]).toContain("--env staging");
        continue;
      }
      expect([binding.database_name, staging]).toContain(match[1]);
    }
    expect(binding.database_name.length).toBeGreaterThan(0);
  });

  it("tells the operator to apply the migrations directory that exists", () => {
    expect(migrationsDir).toBeTruthy();
    expect(existsSync(join(ROOT, migrationsDir ?? "", "0001_init.sql"))).toBe(true);
    expect(RUNBOOK).toContain(`wrangler d1 migrations apply ${binding.database_name} --remote`);
  });

  it("passes no --file= path that is not in the repository", () => {
    for (const match of RUNBOOK.matchAll(/--file=\.?\/?([A-Za-z0-9._/-]+)/g)) {
      expect(existsSync(join(ROOT, match[1] ?? ""))).toBe(true);
    }
  });

  /** A secret the runbook never tells the operator to put is a deploy that
   * fails at the first SALE rather than at deploy time. `RESEND_FROM_ADDRESS`
   * was exactly that: non-optional on `Env`, read by all three delivery paths
   * and passed straight to Resend's `from`, and absent from a section headed
   * "all five". Unset, a paid purchase writes a license row and sends no
   * email — the customer pays and receives nothing, with nothing erroring
   * anywhere an operator would look. The required set is READ from `Env`
   * rather than restated here, so adding a secret fails this until the
   * runbook carries it. */
  it("tells the operator to put every secret the Worker requires", () => {
    const envSource = readFileSync(join(ROOT, "src", "types.ts"), "utf8");
    const required = [...envSource.matchAll(/readonly ([A-Z][A-Z0-9_]*)(\??):/g)]
      .filter((m) => m[2] !== "?" && m[1] !== "DB")
      .map((m) => m[1]);
    expect(required.length).toBeGreaterThan(1);
    for (const secret of required) {
      expect(RUNBOOK).toContain(`wrangler secret put ${secret}`);
    }
  });

  /** The count is prose beside the list, so it goes stale silently — which is
   * how the missing secret above stayed invisible: the heading asserted the
   * list was complete. */
  it("states a secret count that matches the commands it then lists", () => {
    const words: Record<string, number> = {
      three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
    };
    const heading = RUNBOOK.split("\n").find((line) => /^## \d+\. Secrets/.test(line));
    expect(heading).toBeDefined();
    const claimed = Object.entries(words).find(([word]) => (heading ?? "").includes(word));
    expect(claimed, `no spelled-out count in: ${heading}`).toBeDefined();
    const listed = [...RUNBOOK.matchAll(/wrangler secret put [A-Z][A-Z0-9_]*/g)];
    const distinct = new Set(listed.map((m) => m[0]));
    expect(distinct.size).toBe(claimed?.[1]);
  });

  /** This suite reads a file outside license-server/, so without the runbook
   * being named in frontend-tests.yml's own change filter a runbook-only edit
   * computes relevant=false, skips the suites, and never runs the guard
   * written for exactly that edit — the vacuous-coverage trap
   * homeschool-api/tests/test_decision_register.py documents. The grep line
   * itself is read, not merely the filename somewhere in the file, because a
   * comment mentioning it would otherwise satisfy this. */
  it("is reachable: the runbook is named in the workflow's change filter", () => {
    const workflow = readFileSync(
      join(ROOT, "..", ".github", "workflows", "frontend-tests.yml"),
      "utf8",
    );
    const filterLine = workflow
      .split("\n")
      .find((line) => line.includes("grep -qE") && line.includes("homeschool-tutor/"));
    expect(filterLine).toBeDefined();
    const quoted = (filterLine ?? "").split("'")[1] ?? "";
    const alternatives = quoted.replace(/^\^\(|\)$/g, "").split("|");
    expect(alternatives).toContain("docs/LICENSE_SERVER_SETUP\\.md");
    expect(workflow).toContain("- 'docs/LICENSE_SERVER_SETUP.md'");
  });

  /** The schema step once said "the four tables" while migrations ran to
   * 0007, so an operator reading it would stop after 0001 and deploy a Worker
   * whose health check and every key delivery fail on a missing table. Every
   * migration file is named in the runbook, read from the directory, so a
   * new migration fails this until the runbook names it. */
  it("names every migration file the binding will apply", () => {
    const files = readdirSync(join(ROOT, migrationsDir ?? "")).filter((f) => f.endsWith(".sql"));
    expect(files.length).toBeGreaterThan(1);
    for (const file of files) expect(RUNBOOK).toContain(`\`${file}\``);
    expect(RUNBOOK).not.toMatch(/the four tables/i);
  });

  /** A superseded price in the runbook is the one an operator compares the
   * live page against. Every "$N,NNN" figure it states is one of the page's
   * own printed annual figures: the founding price, the standard price, or the
   * deposit's balance (entries 69 and 70). */
  it("states no annual price but the ones the storefront prints", () => {
    const allowed = [foundingPlan().amount_cents, standardPlan().amount_cents, foundingPlan().deposit?.balance_cents].map((c) => dollars(c ?? 0));
    const figures = [...RUNBOOK.matchAll(/\$\d,\d{3}(?:\.\d\d)?/g)].map((m) => m[0]);
    expect(figures.length).toBeGreaterThan(0);
    for (const figure of figures) expect(allowed).toContain(figure);
  });

  /** A repeat trial request is answered, not refused: no new key, status
   * `already_active`, and an undelivered key is re-tried after
   * CUSTOMER_RETRY_MIN_MINUTES. The runbook once said "refused", which
   * contradicted its own delivery section. */
  it("describes a repeat trial request as the route answers it", () => {
    expect(RUNBOOK).not.toMatch(/second request for the same\s+email is refused/);
    expect(RUNBOOK).toContain("`already_active`");
    const words: Record<number, string> = { 1: "one", 2: "two", 3: "three", 5: "five" };
    expect(RUNBOOK).toContain(`${words[CUSTOMER_RETRY_MIN_MINUTES]} minutes`);
  });

  /** Prices live in src/pricing.json and checkout opens per environment
   * through the `STRIPE_CHECKOUT_LOOKUP_KEYS` var. A runbook saying "paste
   * it into src/config.ts" sends the operator to edit source for a
   * per-deployment value. Every `vars` key is read from wrangler.jsonc, so a
   * new one fails this until the runbook names it. */
  it("names every non-secret var, and never says to edit source for the price", () => {
    // Every environment's vars, not only the top level's: a staging-only var
    // (STRIPE_TEST_CLOCK_CHECKOUT) must be documented too.
    const config = wranglerConfig();
    const vars = [
      ...new Set([
        ...Object.keys(config.vars ?? {}),
        ...Object.values(config.env ?? {}).flatMap((block) => Object.keys(block.vars ?? {})),
      ]),
    ];
    expect(vars).toContain("STRIPE_TEST_CLOCK_CHECKOUT");
    expect(vars).toContain("STRIPE_CHECKOUT_LOOKUP_KEYS");
    for (const name of vars) expect(RUNBOOK).toContain(`\`${name}\``);
    const readme = readFileSync(join(ROOT, "README.md"), "utf8");
    for (const doc of [RUNBOOK, readme]) {
      expect(doc).toContain("STRIPE_CHECKOUT_LOOKUP_KEYS");
      expect(doc).not.toMatch(/paste[^.]*price/i);
      expect(doc).not.toMatch(/(into|in|edit) `?src\/config\.ts/i);
    }
  });

  /** The key email shows the key on its own line under the label the code
   * writes; it no longer carries a `LICENSE_KEY=` string, which the runbook
   * told the operator to look for in the verification step. */
  it("describes the key email as src/email/resend.ts writes it", () => {
    const resend = readFileSync(join(ROOT, "src", "email", "resend.ts"), "utf8");
    expect(resend).toContain('"Your license key:"');
    expect(RUNBOOK).toContain('"Your license key:"');
    expect(RUNBOOK).not.toMatch(/(containing|carrying) the `LICENSE_KEY=` string/);
    const email = licenseDeliveryEmail({ planName: "Family", licenseKey: "sample-key" });
    expect(htmlToText(email.html)).toMatch(/Your license key:\s+sample-key/);
    expect(htmlToText(email.html)).not.toContain("LICENSE_KEY=");
  });
});

describe("the runbook keeps each environment's price in wrangler.jsonc", () => {
  /** `wrangler deploy` replaces the Worker's vars with the file's, so a
   * runbook that offers the Cloudflare dashboard as a place for the price
   * sends the operator to a value the next deploy wipes, closing checkout. */
  it("never offers the Cloudflare dashboard as a place to set a var, and names the staging deploy", () => {
    const readme = readFileSync(join(ROOT, "README.md"), "utf8");
    for (const doc of [RUNBOOK, readme]) {
      expect(doc).not.toMatch(/or in the Cloudflare dashboard/i);
      expect(doc).not.toMatch(/`?vars`?,? or (in )?the Cloudflare dashboard/i);
      // Any sentence naming the Cloudflare dashboard must be saying NOT to
      // use it for a value the next deploy would wipe.
      for (const sentence of doc.replace(/\s+/g, " ").split(/(?<=[.!?])\s/)) {
        if (/Cloudflare dashboard/i.test(sentence)) {
          expect(sentence, sentence).toMatch(/\b(never|not)\b|wiped|overwrit/i);
        }
      }
    }
    expect(RUNBOOK).toContain("npx wrangler deploy --env staging");
    expect(RUNBOOK).toContain("wrangler d1 migrations apply bede-licenses-staging --remote --env staging");
    expect(RUNBOOK).toMatch(/Never\s+set them in the Cloudflare dashboard/);
  });

  it("subscribes the webhook to every event the adapter handles, and pins the API version", async () => {
    const adapter = readFileSync(join(ROOT, "src", "adapters", "stripe.ts"), "utf8");
    const handled = [...adapter.matchAll(/^\s*"([a-z_.]+)",\s*$/gm)].map((m) => m[1]!).filter((t) => t.includes("."));
    expect(handled.length).toBeGreaterThanOrEqual(6);
    for (const type of handled) expect(RUNBOOK).toContain(`\`${type}\``);
    expect(RUNBOOK).toContain("2025-03-31.basil");
  });
});
