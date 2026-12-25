import {test} from 'node:test';
import assert from 'node:assert/strict';
import {randomBytes} from 'node:crypto';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {membership} from './membership.mjs';

const day = 86400, start = 1800000000;
function lab(t) {
  const dir = mkdtempSync(join(tmpdir(),'bede-'));
  const orders = {}, reads = {}, people = {};
  const cfg = {file:join(dir,'state.db'),secret:randomBytes(32),
    identity:k=>people[k],authorization:k=>orders[k],retrieve:k=>reads[k],clock:()=>x.now};
  const x = {now:start, orders, reads, people, open:()=>membership(cfg)};
  x.db = x.open();
  t.after(()=>{x.db.close();rmSync(dir,{recursive:true,force:true});});
  x.order = (k,subscription=k,due=start)=>{
    const ends = due + 365*day;
    orders[k] = {invoice:k,consent:true,scope:'household',household:'h',customer:'c',
      subscription,amount:199900,price:'founder',payment:'p'+k,currency:'usd',
      tax:'sandbox-pre-tax',due,ends,founding:true,renewal:due>start};
    const base = {customer:'c',livemode:false,currency:'usd'};
    return reads[k] = {revision:1,complete:true,refunds:[],disputed:false,
      sub:{...base,id:subscription,status:'active',price:'founder'},
      invoice:{...base,id:k,subscription,price:'founder',amount_due:199900,
        amount_paid:199900,status:'paid',payment:'p'+k,period_start:due,period_end:ends},
      payment:{...base,id:'p'+k,charge:'ch'+k,status:'succeeded',amount_received:199900}};
  };
  return x;
}
test('verified household survives email, device, address and database changes',t=>{
  const x=lab(t);
  const a={household:'h',verifiedAdult:true,scope:'household',activated:true,canonicalResidence:'A'};
  x.people.one=a;
  assert.equal(x.db.claim('forged','trial'),'verify');
  assert.equal(x.db.claim('one','trial'),'granted');
  x.people.two={...a,canonicalResidence:'B'};
  x.db.close();x.db=x.open();
  assert.equal(x.db.claim('two','trial'),'restore');
  x.now+=30*day;
  assert.equal(x.db.claim('two','trial'),'expired');
  assert.equal(x.db.claim('two','founding'),'ineligible');
  x.people.two.confirmedReservation=true;
  assert.equal(x.db.claim('two','founding'),'granted');
  assert.equal(x.db.claim('two','founding'),'restore');
});
test('shared residence triggers private review and permits independent households',t=>{
  const x=lab(t);
  const a={household:'h',verifiedAdult:true,scope:'household',activated:true,canonicalResidence:'A'};
  x.people.one=a;x.people.two={...a,household:'other'};
  x.db.claim('one','trial');
  assert.equal(x.db.claim('two','trial'),'review');
  x.people.two.independentlyVerified=true;
  assert.equal(x.db.claim('two','trial'),'granted');
});
for (const [field,value] of Object.entries({
  'invoice.amount_due':0,'invoice.amount_paid':0,'invoice.price':'wrong','sub.status':'trialing',
  'payment.status':'processing','payment.amount_received':1,'payment.currency':'cad',
  'sub.customer':'other','payment.livemode':true,'invoice.subscription':'other',
  'order.consent':false,'order.tax':'unresolved','order.scope':'school','order.amount':0
})) test('blocks '+field,t=>{
  const x=lab(t),r=x.order('a'),[obj,key]=field.split('.');
  (obj==='order'?x.orders.a:r[obj])[key]=value;
  assert.equal(x.db.reconcile('a'),'blocked');
  assert.equal(x.db.access('a').lessons,false);
});
const credit={id:'r',payment:'pa',charge:'cha',currency:'usd',livemode:false,status:'succeeded',amount:199900};
test('full refund, replay, late failure and stale reads stay order scoped',t=>{
  const x=lab(t),r=x.order('a');x.order('b');
  for(const k of ['a','b']) assert.equal(x.db.reconcile(k),'paid');
  r.refunds=[{...credit}];r.revision++;
  assert.equal(x.db.reconcile('a'),'refunded');
  x.db.reconcile('a');
  r.refunds[0].status='failed';r.revision++;
  assert.equal(x.db.reconcile('a'),'refunded');
  r.refunds=[];r.revision=1;x.db.reconcile('a');
  assert.equal(x.db.access('a').lessons,false);
  assert.equal(x.db.access('b').lessons,true);
  assert.deepEqual(x.db.actions().map(a=>a.kind),['review-failed-refund','stop-renewal']);
});
test('partial, pending, disputed, mismatched and cumulative credits',t=>{
  const x=lab(t),r=x.order('a');x.db.reconcile('a');
  r.refunds=[{...credit,charge:'chb'}];r.revision++;
  assert.equal(x.db.reconcile('a'),'blocked');
  r.refunds=[{...credit,amount:99900},{...credit,id:'r2',amount:100000,status:'pending'}];
  r.disputed=true;r.revision++;
  assert.equal(x.db.reconcile('a'),'paid');
  assert.deepEqual(x.db.actions().map(a=>a.kind),['review-dispute','review-partial','review-pending']);
  r.refunds[1].status='succeeded';r.revision++;
  assert.equal(x.db.reconcile('a'),'refunded');
});
function failure(x) {
  x.order('a');x.db.reconcile('a');x.now=x.orders.a.ends;
  const r=x.order('b','a',x.now);
  r.sub.status='past_due';r.invoice.status='open';r.invoice.amount_paid=0;
  r.payment.status='requires_payment_method';r.payment.amount_received=0;r.payment.charge=null;
  Object.assign(r,{finalNotice:true,confirmedFailure:true,bedeFault:false,providerFault:false});
  assert.equal(x.db.reconcile('b'),'recovering');
  return r;
}
test('failure retries cannot reset day seven and day thirty',t=>{
  const x=lab(t),r=failure(x);
  x.now+=7*day-1;r.revision++;x.db.reconcile('b');
  assert.equal(x.db.access('b').lessons,true);
  x.now++;
  assert.deepEqual(x.db.access('b'),{lessons:false,records:'view/export',founding:true});
  x.now+=23*day-1;r.revision++;x.db.reconcile('b');
  assert.equal(x.db.access('b').founding,true);
  x.now++;r.revision++;x.db.reconcile('b');
  assert.equal(x.db.access('b').founding,false);
});
for(const field of ['finalNotice','confirmedFailure','bedeFault','providerFault'])
  test('protect rate if '+field+' condition fails',t=>{
    const x=lab(t),r=failure(x);x.now+=31*day;
    r[field]=!r[field];r.revision++;x.db.reconcile('b');
    assert.equal(x.db.access('b').founding,true);
  });
test('confirmed recovery restores lessons and preserves rate',t=>{
  const x=lab(t);failure(x);x.now+=29*day;
  x.order('b','a',x.orders.a.ends).revision=2;
  assert.equal(x.db.reconcile('b'),'paid');
  assert.deepEqual(x.db.access('b'),{lessons:true,records:'view/export',founding:true});
});
test('refunding the underlying paid term ends derivative grace',t=>{
  const x=lab(t);failure(x);
  x.reads.a.refunds=[credit];x.reads.a.revision++;
  x.db.reconcile('a');
  assert.deepEqual(x.db.access('b'),{lessons:false,records:'view/export',founding:false});
});
test('zero-due renewal cannot extend a previously paid term',t=>{
  const x=lab(t);x.order('a');x.db.reconcile('a');x.now=x.orders.a.ends;
  const r=x.order('b','a',x.now);
  r.invoice.amount_due=r.invoice.amount_paid=r.payment.amount_received=0;
  assert.equal(x.db.reconcile('b'),'blocked');
  assert.equal(x.db.access('b').lessons,false);
  assert.equal(x.db.access('a').lessons,false);
});
test('a failed first payment never creates grace even when tagged as renewal',t=>{
  const x=lab(t),r=x.order('b');
  x.orders.b.renewal=true;r.sub.status='unpaid';r.invoice.status='open';
  r.payment.status='requires_payment_method';
  assert.equal(x.db.reconcile('b'),'blocked');
});
