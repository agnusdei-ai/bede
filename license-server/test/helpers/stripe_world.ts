/**
 * A mock of one family's Stripe account: checkout, card, invoices, renewals,
 * refunds and signed notices. State moves only through the methods below, as
 * Stripe's would. Sample data; nothing here says how Stripe itself behaves
 * beyond the fields the Worker reads.
 */
import { createHmac } from "node:crypto";
import { setStripeFactoryForTests } from "../../src/stripe_client";
import { annualFakePrice, fakeCalculation, SAMPLE_TAX_CODE } from "./stripe_fake";

const DAY = 86_400;
const YEAR = 365 * DAY;
const now = () => Math.floor(Date.now() / 1000);
type Row = Record<string, any>;
const notFound = () => Object.assign(new Error("No such object"), { statusCode: 404, code: "resource_missing" });

export class StripeWorld {
  readonly customers = new Map<string, Row>();
  readonly sessions = new Map<string, Row>();
  readonly subs = new Map<string, Row>();
  readonly invoices = new Map<string, Row>();
  readonly charges = new Map<string, Row>();
  readonly refunds = new Map<string, Row>();
  readonly calls: string[] = [];
  readonly idempotency = new Map<string, Row>();
  down = false;
  taxRate = 0.06;
  taxReason = "standard_rated";
  prices: ReturnType<typeof annualFakePrice>[] = [annualFakePrice()];
  private n = 0;
  readonly secret = "whsec_test";
  private id(kind: string) { return `${kind}_${++this.n}`; }

  /** The family pays on Stripe's page. `charged` differs only to model a fault. */
  pay(sessionId: string, charged?: number): string {
    const session = this.sessions.get(sessionId)!;
    if (session.status !== "open") throw Error("session is not open");
    const sub: Row = { id: this.id("sub"), object: "subscription", created: now(), livemode: false, status: "active", customer: session.customer,
      metadata: session.sub_metadata, cancel_at_period_end: false, cancel_at: null, trial_end: null, cancellation_details: null,
      items: { has_more: false, data: [{ quantity: 1, current_period_start: now(), current_period_end: now() + YEAR, price: this.stripePrice() }] } };
    this.subs.set(sub.id, sub);
    this.bill(sub, "subscription_create", charged ?? session.amount_total);
    this.settle(sub);
    Object.assign(session, { status: "complete", payment_status: "paid", subscription: sub.id, url: null });
    return sub.id;
  }

  /** A year later: Stripe moves the period, bills it, and charges or fails. */
  renew(subId: string, paid = true, credit = 0): void {
    this.startRenewal(subId, credit);
    const sub = this.subs.get(subId)!;
    if (paid) this.settle(sub);
    else { Object.assign(this.invoices.get(sub.latest_invoice)!, { status: "open", attempted: true }); sub.status = "past_due"; }
  }

  /** The hour before the charge: the period has moved, the bill is a draft. */
  startRenewal(subId: string, credit = 0): void {
    const sub = this.subs.get(subId)!;
    const item = sub.items.data[0];
    item.current_period_start = item.current_period_end;
    item.current_period_end += YEAR;
    this.bill(sub, "subscription_cycle", this.invoices.get(sub.latest_invoice)!.total);
    const invoice = this.invoices.get(sub.latest_invoice)!;
    Object.assign(invoice, { status: "draft", starting_balance: -credit, ending_balance: 0, amount_due: invoice.total - credit });
  }
  /** The subscription's latest invoice. */
  latestBill(subId: string) { return this.invoices.get(this.subs.get(subId)!.latest_invoice)!; }

  payOverdue(subId: string): void { this.settle(this.subs.get(subId)!); }

  settleRefund(status = "succeeded"): string {
    const refund = [...this.refunds.values()].at(-1)!;
    refund.status = status;
    const charge = this.charges.get(refund.charge)!;
    if (status === "succeeded") charge.amount_refunded += refund.amount;
    charge.refunded = charge.amount_refunded === charge.amount_captured;
    return refund.id;
  }

  /** A refund made in Stripe's dashboard, done at once. */
  dashboardRefund(amount?: number): string {
    const charge = [...this.charges.values()].at(-1)!;
    const refund = { id: this.id("re"), object: "refund", status: "pending", currency: "usd", charge: charge.id, amount: amount ?? charge.amount_captured };
    this.refunds.set(refund.id, refund);
    return this.settleRefund();
  }

  private stripePrice() {
    const p = this.prices[0]!;
    return { id: p.id, unit_amount: p.unit_amount, currency: p.currency, recurring: p.recurring, nickname: null };
  }

  private bill(sub: Row, reason: string, total: number) {
    const item = sub.items.data[0];
    const invoice = { id: this.id("in"), object: "invoice", livemode: false, status: "open", attempted: false, customer: sub.customer, currency: "usd",
      billing_reason: reason, collection_method: "charge_automatically", subtotal: 259_900, total, amount_due: total, amount_paid: 0,
      hosted_invoice_url: "https://invoice.stripe.com/i/sample", created: now(), status_transitions: { paid_at: null },
      parent: { type: "subscription_details", subscription_details: { subscription: sub.id, metadata: sub.metadata } },
      lines: { has_more: false, data: [{ period: { start: item.current_period_start, end: item.current_period_end },
        pricing: { price_details: { price: this.prices[0]!.id } }, price: { id: this.prices[0]!.id }, quantity: 1, amount: 259_900, subscription: sub.id }] } };
    this.invoices.set(invoice.id, invoice);
    sub.latest_invoice = invoice.id;
  }

  private settle(sub: Row) {
    const invoice = this.invoices.get(sub.latest_invoice)!;
    const charge = { id: this.id("ch"), livemode: false, paid: true, disputed: false, refunded: false, customer: sub.customer,
      amount_captured: invoice.amount_due, amount_refunded: 0, currency: "usd", created: now(), payment_intent: this.id("pi"), invoice: invoice.id };
    if (invoice.amount_due > 0) this.charges.set(charge.id, charge);
    Object.assign(invoice, { status: "paid", amount_paid: invoice.amount_due, status_transitions: { paid_at: now() } });
    if (sub.status !== "canceled") sub.status = "active";
  }

  private chargeOf(match: (c: Row) => boolean) { return [...this.charges.values()].find(match); }

  /** The Worker's client. Anything it calls that is not here is undefined. */
  private client() {
    const call = <A extends unknown[], R>(name: string, fn: (...args: A) => R) => async (...args: A) => {
      this.calls.push(name);
      if (this.down) throw Object.assign(new Error("Stripe is down"), { statusCode: 500 });
      return structuredClone(fn(...args));
    };
    const get = (map: Map<string, Row>) => (id: string) => { const row = map.get(id); if (!row) throw notFound(); return row; };
    const expandSub = (id: string, options?: { expand?: string[] }) => {
      const sub = get(this.subs)(id);
      const want = (name: string) => options?.expand?.includes(name);
      return { ...sub, customer: want("customer") ? this.customers.get(sub.customer) : sub.customer,
        latest_invoice: want("latest_invoice") ? this.invoices.get(sub.latest_invoice) : sub.latest_invoice };
    };
    return {
      prices: { list: call("prices.list", (q: { lookup_keys: string[] }) => ({ data: this.prices.filter((p) => q.lookup_keys.includes(p.lookup_key))
        .map((p) => ({ ...p, product: { id: "prod_family", object: "product", tax_code: SAMPLE_TAX_CODE } })) })) },
      tax: { calculations: { create: call("tax", (q: Row) => fakeCalculation({ amount: q.line_items[0].amount,
        tax: Math.round(q.line_items[0].amount * this.taxRate), state: q.customer_details.address.state, reasons: [this.taxReason] })) } },
      customers: { create: call("customers.create", (p: Row) => { const c = { id: this.id("cus"), object: "customer", ...p }; this.customers.set(c.id, c); return c; }) },
      checkout: { sessions: {
        create: call("sessions.create", (p: Row) => {
          const tax = Math.round(259_900 * this.taxRate);
          const s = { id: this.id("cs"), object: "checkout.session", livemode: false, mode: p.mode, status: "open", payment_status: "unpaid", customer: p.customer,
            metadata: p.metadata, sub_metadata: p.subscription_data.metadata, subscription: null, currency: "usd", amount_total: 259_900 + tax,
            created: now(), expires_at: now() + DAY, params: p, url: "" };
          s.url = `https://checkout.stripe.com/c/pay/${s.id}`;
          this.sessions.set(s.id, s);
          return s;
        }),
        retrieve: call("sessions.retrieve", (id: string) => {
          const s = get(this.sessions)(id);
          if (s.status === "open" && s.expires_at <= now()) Object.assign(s, { status: "expired", url: null });
          return s;
        }),
        expire: call("sessions.expire", (id: string) => {
          const s = get(this.sessions)(id);
          if (s.status !== "open") throw Error("cannot expire");
          return Object.assign(s, { status: "expired", url: null });
        }),
      } },
      subscriptions: {
        retrieve: call("subscriptions.retrieve", expandSub),
        update: call("subscriptions.update", (id: string, change: object) => { Object.assign(get(this.subs)(id), { ...change, expand: undefined }); return expandSub(id, change as { expand?: string[] }); }),
        cancel: call("subscriptions.cancel", (id: string) => Object.assign(get(this.subs)(id), { status: "canceled",
          cancellation_details: { reason: "cancellation_requested" } })),
        search: call("subscriptions.search", () => ({ data: [...this.subs.values()], has_more: false, next_page: null })),
      },
      invoices: {
        list: call("invoices.list", (q: Row) => ({ has_more: false, data: [...this.invoices.values()].reverse()
          .filter((i) => i.parent.subscription_details.subscription === q.subscription && (!q.status || i.status === q.status)) })),
        retrieve: call("invoices.retrieve", get(this.invoices)),
        finalizeInvoice: call("invoices.finalize", (id: string, o: { auto_advance?: boolean }) => {
          if (get(this.invoices)(id).status !== "draft" || o.auto_advance !== false) throw Error("cannot finalize");
          return Object.assign(get(this.invoices)(id), { status: "open" });
        }),
        voidInvoice: call("invoices.void", (id: string) => {
          if (!["open", "uncollectible"].includes(get(this.invoices)(id).status)) throw Error("cannot void");
          return Object.assign(get(this.invoices)(id), { status: "void" });
        }),
      },
      invoicePayments: { list: call("invoicePayments.list", (q: Row) => {
        const c = this.chargeOf((x) => x.invoice === q.invoice || x.payment_intent === q.payment?.payment_intent);
        return { has_more: false, data: c ? [{ invoice: c.invoice, amount_paid: c.amount_captured, payment: { payment_intent: c.payment_intent } }] : [] };
      }) },
      paymentIntents: { retrieve: call("paymentIntents.retrieve", (id: string) => {
        const c = this.chargeOf((x) => x.payment_intent === id)!;
        return { id, livemode: false, status: "succeeded", currency: "usd", amount_received: c.amount_captured, customer: c.customer, latest_charge: c };
      }) },
      charges: { retrieve: call("charges.retrieve", get(this.charges)) },
      refunds: {
        list: call("refunds.list", (q: Row) => ({ has_more: false, data: [...this.refunds.values()].filter((r) => r.charge === q.charge) })),
        retrieve: call("refunds.retrieve", get(this.refunds)),
        create: call("refunds.create", (p: Row, o: { idempotencyKey: string }) => {
          const earlier = this.idempotency.get(o.idempotencyKey);
          if (earlier) return earlier;
          const r = { id: this.id("re"), object: "refund", status: "pending", currency: "usd", ...p };
          this.refunds.set(r.id, r); this.idempotency.set(o.idempotencyKey, r);
          return r;
        }),
      },
      billingPortal: { sessions: { create: call("portal", (p: Row) => ({ url: `https://billing.stripe.com/p/session/${p.customer}` })) } },
    };
  }

  install(): this { setStripeFactoryForTests(() => this.client() as never); return this; }

  /** A notice signed the way Stripe signs one. */
  notice(origin: string, type: string, object: Row, secret = this.secret): Request {
    const body = JSON.stringify({ id: this.id("evt"), object: "event", api_version: "2025-09-30.clover", created: now(), livemode: false, type, data: { object } });
    const v1 = createHmac("sha256", secret).update(`${now()}.${body}`).digest("hex");
    return new Request(`${origin}/v1/webhooks/stripe`, { method: "POST", body, headers: { "content-type": "application/json", "stripe-signature": `t=${now()},v1=${v1}` } });
  }
}
