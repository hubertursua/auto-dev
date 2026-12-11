// Hidden benchmark test for task l2-audit-trail. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import * as lib from '../../src/index.js';
import { createLedger, createPayoutService, createRecordStore, createWalletStore } from '../../src/index.js';

type Event = { sequence: number; type: string; subject: string; at: Date; amount?: number };
type Log = { events: (subject?: string) => Event[] };
type AnyFn = (...args: unknown[]) => unknown;

const newLog = (): Log => {
  const create = (lib as unknown as { createAuditLog?: () => Log }).createAuditLog;
  if (typeof create !== 'function') throw new Error('createAuditLog is not exported from src/index.ts');
  return create();
};

/** A clock that moves one second per call. */
function ticking(start = '2025-07-01T08:00:00Z') {
  let t = Date.parse(start);
  return () => new Date((t += 1_000));
}

const wallets = (o: Record<string, unknown>) =>
  (createWalletStore as unknown as AnyFn)(o) as ReturnType<typeof createWalletStore>;

/** One log shared by wallets, ledger and payouts. */
function shared() {
  const audit = newLog();
  const clock = ticking();
  const w = wallets({ audit, clock });
  const ledger = createLedger({ audit, clock } as never);
  const payouts = createPayoutService({ wallets: w, ledger, clock, audit } as never);
  w.open('w1');
  w.deposit('w1', 10_000);
  const types = () => audit.events().map((e) => e.type);
  return { audit, clock, wallets: w, ledger, payouts, types };
}

const id = (r: { ok: boolean; value?: { id: string } }) => {
  if (!r.ok || !r.value) throw new Error('expected ok');
  return r.value.id;
};

describe('bench l2: the log and the wallet store', () => {
  it('records wallet changes with amounts, subjects, sequences and the store clock', () => {
    const audit = newLog();
    const at = new Date('2025-07-01T08:00:00Z');
    const w = wallets({ audit, clock: () => at });
    w.open('w1');
    w.deposit('w1', 500);
    w.withdraw('w1', 200);
    expect(audit.events()).toEqual([
      { sequence: 1, type: 'wallet.opened', subject: 'w1', at },
      { sequence: 2, type: 'wallet.deposited', subject: 'w1', at, amount: 500 },
      { sequence: 3, type: 'wallet.withdrawn', subject: 'w1', at, amount: 200 },
    ]);
  });

  it('records nothing for a failed call, leaving no gap in the sequence', () => {
    const audit = newLog();
    const w = wallets({ audit, clock: ticking() });
    w.open('w1');
    w.open('w1');
    w.deposit('w1', 0);
    w.deposit('nope', 100);
    w.withdraw('w1', 1);
    w.deposit('w1', 300);
    expect(audit.events().map((e) => [e.sequence, e.type])).toEqual([
      [1, 'wallet.opened'],
      [2, 'wallet.deposited'],
    ]);
  });

  it('filters by subject and returns a new array each time', () => {
    const audit = newLog();
    const w = wallets({ audit, clock: ticking() });
    w.open('w1');
    w.open('w2');
    w.deposit('w2', 100);
    w.deposit('w1', 200);
    expect(audit.events('w2').map((e) => [e.sequence, e.type])).toEqual([
      [2, 'wallet.opened'],
      [3, 'wallet.deposited'],
    ]);
    const first = audit.events();
    first.length = 0;
    expect(audit.events()).toHaveLength(4);
    expect(audit.events()).not.toBe(audit.events());
  });

  it('changes nothing without an audit option', () => {
    const w = createWalletStore();
    w.open('w1');
    expect(w.deposit('w1', 100)).toEqual({ ok: true, value: { id: 'w1', balance: 100 } });
  });
});

describe('bench l2: ledger and records', () => {
  it('records each ledger entry as credited or debited, and nothing for a bad one', () => {
    const audit = newLog();
    const at = new Date('2025-07-01T09:00:00Z');
    const ledger = createLedger({ audit, clock: () => at } as never);
    ledger.append({ account: 'acct', direction: 'credit', amount: 70, description: 'in' });
    ledger.append({ account: 'acct', direction: 'debit', amount: -5, description: 'bad' });
    ledger.append({ account: 'acct', direction: 'debit', amount: 30, description: 'out' });
    expect(audit.events()).toMatchObject([
      { sequence: 1, type: 'ledger.credited', subject: 'acct', at, amount: 70 },
      { sequence: 2, type: 'ledger.debited', subject: 'acct', at, amount: 30 },
    ]);
  });

  it('records each created record, a batch in input order, and nothing for a failed batch', () => {
    const audit = newLog();
    const at = new Date('2025-07-01T10:00:00Z');
    const store = createRecordStore({ audit, clock: () => at } as never);
    const input = (reference: string, amount: number) => ({
      context: 'invoice' as const,
      category: 'goods',
      amount,
      reference,
    });
    store.createRecord(input('A', 100));
    expect(() => store.createRecords([input('B', 200), input('', 300)])).toThrow();
    store.createRecords([input('C', 400), input('D', 500)]);
    expect(audit.events()).toMatchObject([
      { sequence: 1, type: 'record.created', subject: 'rec_1', at, amount: 100 },
      { sequence: 2, type: 'record.created', subject: 'rec_2', at, amount: 400 },
      { sequence: 3, type: 'record.created', subject: 'rec_3', at, amount: 500 },
    ]);
  });
});

describe('bench l2: payouts sharing one log', () => {
  it('records the withdrawal, then the request', () => {
    const t = shared();
    const r = t.payouts.request('w1', 2_500);
    const payout = r.ok ? r.value : undefined;
    const events = t.audit.events();
    expect(events.slice(2)).toMatchObject([
      { sequence: 3, type: 'wallet.withdrawn', subject: 'w1', at: expect.any(Date) as Date, amount: 2_500 },
      { sequence: 4, type: 'payout.requested', subject: 'po_1', at: payout?.requestedAt, amount: 2_500 },
    ]);
  });

  it('records each status change in order, the ledger debit before paid', () => {
    const t = shared();
    const p = id(t.payouts.request('w1', 1_000));
    t.payouts.approve(p);
    t.payouts.startProcessing(p);
    const paid = t.payouts.markPaid(p);
    expect(t.types().slice(2)).toEqual([
      'wallet.withdrawn',
      'payout.requested',
      'payout.approved',
      'payout.processing',
      'ledger.debited',
      'payout.paid',
    ]);
    const last = t.audit.events().at(-1);
    expect(last).toMatchObject({ subject: p, amount: 1_000 });
    expect(last?.at).toEqual(paid.ok ? paid.value.updatedAt : undefined);
    expect(t.audit.events().map((e) => e.sequence)).toEqual([1, 2, 3, 4, 5, 6, 7, 8]);
  });

  it('names a retry payout.retried and records the refund before the cancel', () => {
    const t = shared();
    const p = id(t.payouts.request('w1', 1_000));
    t.payouts.approve(p);
    t.payouts.startProcessing(p);
    t.payouts.markFailed(p);
    t.payouts.retry(p);
    t.payouts.cancel(p);
    expect(t.types().slice(4)).toEqual([
      'payout.approved',
      'payout.processing',
      'payout.failed',
      'payout.retried',
      'wallet.deposited',
      'payout.cancelled',
    ]);
    expect(t.audit.events(p).every((e) => e.amount === 1_000)).toBe(true);
  });

  it('records nothing for a payout call that fails', () => {
    const t = shared();
    t.payouts.request('w1', 50);
    t.payouts.request('w1', 1_000_000);
    t.payouts.request('nope', 500);
    const p = id(t.payouts.request('w1', 500));
    t.payouts.markPaid(p);
    t.payouts.approve('po_404');
    t.payouts.approve(p);
    t.payouts.approve(p);
    expect(t.audit.events().map((e) => [e.sequence, e.type])).toEqual([
      [1, 'wallet.opened'],
      [2, 'wallet.deposited'],
      [3, 'wallet.withdrawn'],
      [4, 'payout.requested'],
      [5, 'payout.approved'],
    ]);
  });

  it('keeps separate logs separate', () => {
    const walletLog = newLog();
    const payoutLog = newLog();
    const clock = ticking();
    const w = wallets({ audit: walletLog, clock });
    w.open('w1');
    w.deposit('w1', 5_000);
    const payouts = createPayoutService({ wallets: w, ledger: createLedger({ clock }), clock, audit: payoutLog } as never);
    const p = id(payouts.request('w1', 1_000));
    payouts.cancel(p);
    expect(payoutLog.events().map((e) => e.type)).toEqual(['payout.requested', 'payout.cancelled']);
    expect(payoutLog.events().map((e) => e.sequence)).toEqual([1, 2]);
    expect(walletLog.events().map((e) => e.type)).toEqual([
      'wallet.opened',
      'wallet.deposited',
      'wallet.withdrawn',
      'wallet.deposited',
    ]);
  });
});
