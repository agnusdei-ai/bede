// Isolated test service. All identities, authorized orders and provider reads
// come from trusted fixtures. No public entry point, credentials or transport.
import { DatabaseSync } from 'node:sqlite';
import { createHmac } from 'node:crypto';

const day = 86400;
const id = value => typeof value === 'string' && value.trim().length > 0;
const time = value => Number.isSafeInteger(value) && value > 0;

export function membership({file, secret, identity, authorization, retrieve, clock}) {
  if (!Buffer.isBuffer(secret) || secret.length < 32) throw Error('Missing address key');
  const db = new DatabaseSync(file);
  db.exec(`
    PRAGMA busy_timeout=3000;
    CREATE TABLE IF NOT EXISTS benefits (
      household TEXT, kind TEXT, location TEXT, started INTEGER,
      PRIMARY KEY(household,kind)
    );
    CREATE TABLE IF NOT EXISTS terms (
      invoice TEXT PRIMARY KEY, payment TEXT UNIQUE, charge TEXT UNIQUE,
      subscription TEXT, household TEXT, due INTEGER, ends INTEGER,
      state TEXT, revision INTEGER, founding INTEGER, released INTEGER,
      UNIQUE(subscription,due)
    );
    CREATE TABLE IF NOT EXISTS actions (
      invoice TEXT, kind TEXT, PRIMARY KEY(invoice,kind)
    );
  `);
  function transaction(fn) {
    db.exec('BEGIN IMMEDIATE');
    try {
      const result = fn();
      db.exec('COMMIT');
      return result;
    } catch (error) {
      db.exec('ROLLBACK');
      throw error;
    }
  }

  function claim(session, kind) {
    const a = identity(session);
    if (!id(a?.household) || a.verifiedAdult !== true || a.scope !== 'household') return 'verify';
    if (kind === 'trial' ? a.activated !== true :
        kind !== 'founding' || a.confirmedReservation !== true) return 'ineligible';
    const location = id(a.canonicalResidence)
      ? createHmac('sha256', secret).update(a.canonicalResidence).digest('hex') : null;
    return transaction(() => {
      const previous = db.prepare('SELECT started FROM benefits WHERE household=? AND kind=?')
        .get(a.household, kind);
      if (previous) return kind === 'trial' && clock() >= previous.started + 30 * day
        ? 'expired' : 'restore';
      if (location && a.independentlyVerified !== true && db.prepare(
        'SELECT 1 FROM benefits WHERE location=? AND household<>?'
      ).get(location, a.household)) return 'review';
      db.prepare('INSERT INTO benefits VALUES(?,?,?,?)').run(a.household, kind, location, clock());
      return 'granted';
    });
  }

  // A notification is only a wake-up. The fixture reader supplies a complete
  // current snapshot with a monotonic local revision, never event timestamps.
  function reconcile(invoice) {
    const o = authorization(invoice);
    if (!o || o.invoice !== invoice || o.consent !== true || o.scope !== 'household' ||
        o.tax !== 'sandbox-pre-tax' || !time(o.amount) || o.currency !== 'usd' ||
        ![invoice,o.household,o.subscription,o.customer,o.price,o.payment].every(id) ||
        !time(o.due) || !time(o.ends) || o.ends <= o.due) return 'blocked';
    const r = retrieve(invoice);
    if (!r || !time(r.revision)) return 'blocked';
    const {sub:s, invoice:i, payment:p, refunds} = r;
    if (![s,i,p].every(x => x?.livemode === false && x.customer === o.customer) ||
        s.id !== o.subscription || s.price !== o.price || i.id !== invoice ||
        i.subscription !== s.id || i.price !== o.price || i.payment !== o.payment ||
        p.id !== o.payment || i.currency !== o.currency || p.currency !== o.currency ||
        i.amount_due !== o.amount || i.period_end !== o.ends || i.period_start !== o.due ||
        !Array.isArray(refunds) || typeof r.disputed !== 'boolean' || r.complete !== true) return 'blocked';
    const settled = s.status === 'active' && i.status === 'paid' &&
      i.amount_paid === o.amount && p.status === 'succeeded' &&
      p.amount_received === o.amount && id(p.charge);
    const failed = o.renewal === true && ['past_due','unpaid'].includes(s.status) &&
      i.status === 'open' && p.status === 'requires_payment_method' && clock() >= o.due;
    const seen = new Set();
    let total = 0, lateFailure = false, pending = false;
    for (const f of refunds) {
      if (!id(f.id) || seen.has(f.id) || f.livemode !== false || !time(f.amount) ||
          f.payment !== p.id || !id(p.charge) || f.charge !== p.charge ||
          f.currency !== o.currency) return 'blocked';
      seen.add(f.id);
      if (f.status === 'succeeded') total += f.amount;
      else if (f.status === 'failed') lateFailure = true;
      else pending = true;
    }
    if (total > o.amount) return 'blocked';
    return transaction(() => {
      const old = db.prepare('SELECT * FROM terms WHERE invoice=?').get(invoice);
      if (old && (old.payment !== p.id || old.subscription !== s.id ||
          old.household !== o.household || old.due !== o.due || old.ends !== o.ends ||
          (old.charge && old.charge !== p.charge))) return 'blocked';
      if (old && r.revision <= old.revision) return old.state;
      const queue = kind => db.prepare('INSERT OR IGNORE INTO actions VALUES(?,?)').run(invoice, kind);
      let state = old?.state, released = old?.released ?? 0;
      if (lateFailure) queue('review-failed-refund');
      if (r.disputed) queue('review-dispute');
      if (pending) queue('review-pending');
      if (total && total < o.amount) queue('review-partial');
      if (total === o.amount || state === 'refunded') {
        state = 'refunded';
        queue('stop-renewal');
      } else if (settled && !released && !lateFailure && !pending && !r.disputed) {
        state = 'paid';
      } else if (failed && state !== 'paid') {
        const prior = db.prepare(`SELECT * FROM terms WHERE household=? AND subscription=?
          AND ends=? AND state='paid'`).get(o.household,s.id,o.due);
        if (!prior || prior.founding !== Number(o.founding === true)) return 'blocked';
        state = 'recovering';
        if (o.founding && !r.disputed && !pending && !lateFailure && clock() >= o.due + 30 * day && r.finalNotice === true &&
            r.confirmedFailure === true && r.providerFault === false && r.bedeFault === false)
          released = 1;
      } else if (!state) return 'blocked';
      if (released && settled) queue('review-late-payment');
      db.prepare(`INSERT INTO terms VALUES(?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(invoice) DO UPDATE SET state=excluded.state,revision=excluded.revision,
        charge=excluded.charge,released=excluded.released`).run(invoice,p.id,p.charge || null,
        s.id,o.household,o.due,o.ends,state,r.revision,Number(o.founding === true),released);
      return state;
    });
  }

  function access(invoice) {
    const t = db.prepare('SELECT * FROM terms WHERE invoice=?').get(invoice);
    const now = clock();
    const previousPaid = t?.state === 'recovering' && db.prepare(
      "SELECT 1 FROM terms WHERE subscription=? AND household=? AND ends=? AND state='paid'"
    ).get(t.subscription,t.household,t.due);
    const lessons = !!t && now >= t.due && now < t.ends &&
      (t.state === 'paid' || (!!previousPaid && now < t.due + 7 * day));
    return {lessons, records:'view/export', founding:!!t?.founding && !t.released && (t.state === 'paid' ? now < t.ends : !!previousPaid)};
  }
  return {claim,reconcile,access,close:()=>db.close(),
    actions:()=>db.prepare('SELECT * FROM actions ORDER BY invoice,kind').all()};
}
