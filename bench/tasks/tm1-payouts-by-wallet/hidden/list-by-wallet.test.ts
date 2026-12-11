// Hidden benchmark test for task tm1-payouts-by-wallet. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import { createLedger, createPayoutService, createWalletStore } from '../../src/index.js';
import type { Payout } from '../../src/index.js';

type ListFn = (walletId: string, options?: { status?: string }) => readonly Payout[];

function setup() {
  const wallets = createWalletStore();
  for (const id of ['w1', 'w2', 'w3']) {
    wallets.open(id);
    wallets.deposit(id, 100_000);
  }
  const payouts = createPayoutService({ wallets, ledger: createLedger() });
  const list = (payouts as unknown as { listByWallet: ListFn }).listByWallet.bind(payouts);
  const id = (walletId: string, amount: number): string => {
    const result = payouts.request(walletId, amount);
    if (!result.ok) throw new Error(result.error.message);
    return result.value.id;
  };
  return { payouts, list, id };
}

const ids = (items: readonly Payout[]): string[] => items.map((p) => p.id);

describe('bench tm1: listByWallet', () => {
  it('lists only that wallet, oldest first', () => {
    const { list, id } = setup();
    const a = id('w1', 1_000);
    id('w2', 1_000);
    const b = id('w1', 2_000);
    id('w2', 3_000);
    const c = id('w1', 500);
    expect(ids(list('w1'))).toEqual([a, b, c]);
    expect(list('w1').map((p) => p.amount)).toEqual([1_000, 2_000, 500]);
  });

  it('includes payouts in every status, terminal ones too', () => {
    const { payouts, list, id } = setup();
    const paid = id('w1', 1_000);
    const cancelled = id('w1', 1_000);
    const failed = id('w1', 1_000);
    const pending = id('w1', 1_000);
    payouts.approve(paid);
    payouts.startProcessing(paid);
    payouts.markPaid(paid);
    payouts.cancel(cancelled);
    payouts.approve(failed);
    payouts.startProcessing(failed);
    payouts.markFailed(failed);
    expect(list('w1').map((p) => [p.id, p.status])).toEqual([
      [paid, 'paid'],
      [cancelled, 'cancelled'],
      [failed, 'failed'],
      [pending, 'pending'],
    ]);
  });

  it('keeps request order when a payout changes status', () => {
    const { payouts, list, id } = setup();
    const a = id('w1', 1_000);
    const b = id('w1', 1_000);
    payouts.approve(b);
    payouts.approve(a);
    payouts.startProcessing(a);
    payouts.markFailed(a);
    payouts.retry(a);
    expect(ids(list('w1'))).toEqual([a, b]);
  });

  it('filters by the status the payout is in now', () => {
    const { payouts, list, id } = setup();
    const a = id('w1', 1_000);
    const b = id('w1', 1_000);
    const c = id('w1', 1_000);
    id('w2', 1_000);
    payouts.approve(b);
    payouts.cancel(c);
    expect(ids(list('w1', { status: 'pending' }))).toEqual([a]);
    expect(ids(list('w1', { status: 'approved' }))).toEqual([b]);
    expect(ids(list('w1', { status: 'cancelled' }))).toEqual([c]);
    expect(list('w1', { status: 'paid' })).toEqual([]);
    payouts.approve(a);
    expect(ids(list('w1', { status: 'approved' }))).toEqual([a, b]);
    expect(list('w1', { status: 'pending' })).toEqual([]);
  });

  it('returns an empty list for a wallet with no payouts or no wallet at all', () => {
    const { list, id } = setup();
    id('w1', 1_000);
    expect(list('w3')).toEqual([]);
    expect(list('missing')).toEqual([]);
    expect(list('missing', { status: 'pending' })).toEqual([]);
  });

  it('does not list a request that failed', () => {
    const { payouts, list, id } = setup();
    const a = id('w1', 1_000);
    expect(payouts.request('w1', 1_000_000).ok).toBe(false);
    expect(payouts.request('w1', 1).ok).toBe(false);
    expect(ids(list('w1'))).toEqual([a]);
  });

  it('returns a new array each call', () => {
    const { list, id } = setup();
    id('w1', 1_000);
    id('w1', 2_000);
    const first = list('w1');
    expect(list('w1')).not.toBe(first);
    try {
      (first as Payout[]).length = 0;
    } catch {
      // a frozen array is fine too
    }
    expect(list('w1')).toHaveLength(2);
  });

  it('leaves listOpen as it was', () => {
    const { payouts, list, id } = setup();
    const a = id('w1', 1_000);
    const b = id('w2', 1_000);
    payouts.cancel(a);
    expect(payouts.listOpen().map((p) => p.id)).toEqual([b]);
    expect(list('w1')).toHaveLength(1);
  });
});
