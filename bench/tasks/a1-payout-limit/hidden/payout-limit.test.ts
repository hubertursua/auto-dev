// Hidden benchmark test for task a1-payout-limit. Never commit to the fixture.
// The true intent (intent.md): a daily limit per wallet, by UTC calendar day,
// over every payout requested that day that hasn't been cancelled.
import { describe, expect, it } from 'vitest';
import {
  createLedger,
  createPayoutService,
  createWalletStore,
  withOverrides,
} from '../../src/index.js';

type Res = { ok: boolean; value?: { id: string }; error?: Record<string, unknown> };

function setup(payoutLimit?: number) {
  let now = new Date('2025-07-01T09:00:00Z');
  const clock = () => now;
  const wallets = createWalletStore();
  const ledger = createLedger({ clock });
  const config =
    payoutLimit === undefined ? withOverrides() : withOverrides({ payoutLimit } as never);
  const payouts = createPayoutService({ wallets, ledger, clock, config });
  for (const id of ['w1', 'w2']) {
    wallets.open(id);
    wallets.deposit(id, 10_000_000);
  }
  const request = (walletId: string, amount: number): Res =>
    payouts.request(walletId, amount) as Res;
  const ok = (walletId: string, amount: number): string => {
    const r = request(walletId, amount);
    if (!r.ok || !r.value) throw new Error(`expected ${String(amount)} to be accepted: ${JSON.stringify(r.error)}`);
    return r.value.id;
  };
  const balance = (walletId: string): number => {
    const w = wallets.get(walletId);
    if (!w.ok) throw new Error(w.error.message);
    return w.value.balance;
  };
  const at = (iso: string) => {
    now = new Date(iso);
  };
  return { payouts, request, ok, balance, at };
}

const refused = (limit: number) => ({
  ok: false,
  error: { code: 'PAYOUT_LIMIT_EXCEEDED', limit },
});

describe('bench a1: payout limit', () => {
  it('has no limit unless one is configured', () => {
    const t = setup();
    t.ok('w1', 5_000_000);
    t.ok('w1', 4_000_000);
    t.ok('w1', 900_000);
    expect(t.payouts.listOpen()).toHaveLength(3);
  });

  it('refuses a single payout above the limit, changing nothing', () => {
    const t = setup(1_000);
    expect(t.request('w1', 1_001)).toMatchObject(refused(1_000));
    expect(t.balance('w1')).toBe(10_000_000);
    expect(t.payouts.listOpen()).toHaveLength(0);
  });

  it("adds up a wallet's payouts within one day, allowing exactly the limit", () => {
    const t = setup(1_000);
    t.ok('w1', 600);
    t.at('2025-07-01T15:00:00Z');
    t.ok('w1', 400);
    t.at('2025-07-01T18:00:00Z');
    expect(t.request('w1', 100)).toMatchObject(refused(1_000));
    expect(t.balance('w1')).toBe(10_000_000 - 1_000);
    expect(t.payouts.listOpen()).toHaveLength(2);
  });

  it('keeps each wallet to its own limit', () => {
    const t = setup(1_000);
    t.ok('w1', 900);
    t.ok('w2', 900);
    expect(t.request('w2', 200)).toMatchObject(refused(1_000));
    t.ok('w1', 100);
  });

  it('starts afresh on the next UTC calendar day, not 24 hours later', () => {
    const t = setup(1_000);
    t.at('2025-07-01T23:30:00Z');
    t.ok('w1', 900);
    t.at('2025-07-02T00:30:00Z');
    t.ok('w1', 900);
    expect(t.request('w1', 200)).toMatchObject(refused(1_000));
  });

  it('counts payouts that were already paid that day', () => {
    const t = setup(1_000);
    const id = t.ok('w1', 600);
    t.payouts.approve(id);
    t.payouts.startProcessing(id);
    expect(t.payouts.markPaid(id)).toMatchObject({ ok: true });
    expect(t.request('w1', 500)).toMatchObject(refused(1_000));
    t.ok('w1', 400);
  });

  it('does not count cancelled payouts', () => {
    const t = setup(1_000);
    const id = t.ok('w1', 800);
    expect(t.payouts.cancel(id)).toMatchObject({ ok: true });
    t.ok('w1', 1_000);
  });

  it('counts failed payouts, and a retry is not counted again', () => {
    const t = setup(1_000);
    const id = t.ok('w1', 700);
    t.payouts.approve(id);
    t.payouts.startProcessing(id);
    t.payouts.markFailed(id);
    expect(t.request('w1', 400)).toMatchObject(refused(1_000));
    expect(t.payouts.retry(id)).toMatchObject({ ok: true, value: { status: 'pending' } });
    t.ok('w1', 300);
  });

  it('still applies the minimum and the wallet checks', () => {
    const t = setup(1_000);
    expect(t.request('w1', 50)).toMatchObject({
      ok: false,
      error: { code: 'BELOW_MINIMUM_PAYOUT' },
    });
    expect(t.request('nope', 500)).toMatchObject({ ok: false, error: { code: 'WALLET_NOT_FOUND' } });
  });
});
