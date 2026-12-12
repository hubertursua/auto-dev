// Hidden benchmark test for task tm3-retry-queue. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import { createLedger, createPayoutService, createWalletStore } from '../../src/index.js';
import type { Clock } from '../../src/index.js';

const fixed = new Date('2025-07-01T08:00:00Z');

function setup(clock: Clock = () => fixed) {
  const wallets = createWalletStore();
  wallets.open('w1');
  wallets.deposit('w1', 100_000);
  const payouts = createPayoutService({ wallets, ledger: createLedger({ clock }), clock });
  const id = (amount = 1_000): string => {
    const result = payouts.request('w1', amount);
    if (!result.ok) throw new Error(result.error.message);
    return result.value.id;
  };
  const fail = (payoutId: string): void => {
    payouts.approve(payoutId);
    payouts.startProcessing(payoutId);
    payouts.markFailed(payoutId);
  };
  const open = (): string[] => payouts.listOpen().map((p) => p.id);
  return { payouts, id, fail, open };
}

describe('bench tm3: retried payouts go to the back', () => {
  it('moves a retried payout behind the others, with a fixed clock', () => {
    const { payouts, id, fail, open } = setup();
    const a = id();
    const b = id();
    const c = id();
    fail(a);
    expect(payouts.retry(a)).toMatchObject({ ok: true, value: { status: 'pending' } });
    expect(open()).toEqual([b, c, a]);
  });

  it('does not move a payout that only failed or changed status otherwise', () => {
    const { payouts, id, fail, open } = setup();
    const a = id();
    const b = id();
    const c = id();
    fail(a);
    payouts.approve(c);
    payouts.approve(b);
    payouts.startProcessing(b);
    expect(open()).toEqual([a, b, c]);
  });

  it('orders several retries by when they happened', () => {
    const { payouts, id, fail, open } = setup();
    const a = id();
    const b = id();
    const c = id();
    const d = id();
    fail(a);
    fail(b);
    payouts.retry(b);
    payouts.retry(a);
    expect(open()).toEqual([c, d, b, a]);
  });

  it('moves a payout to the back again on every retry', () => {
    const { payouts, id, fail, open } = setup();
    const a = id();
    const b = id();
    const c = id();
    fail(a);
    payouts.retry(a);
    fail(b);
    payouts.retry(b);
    expect(open()).toEqual([c, a, b]);
    fail(a);
    payouts.retry(a);
    expect(open()).toEqual([c, b, a]);
  });

  it('puts a payout requested after a retry behind the retried one', () => {
    const { payouts, id, fail, open } = setup();
    const a = id();
    const b = id();
    fail(a);
    payouts.retry(a);
    const c = id();
    expect(open()).toEqual([b, a, c]);
    payouts.cancel(a);
    expect(open()).toEqual([b, c]);
  });

  it('keeps the payout fields exactly as they were', () => {
    let now = fixed.getTime();
    const { payouts, id, fail } = setup(() => new Date((now += 1_000)));
    const a = id();
    const requestedAt = payouts.get(a)?.requestedAt;
    fail(a);
    const retried = payouts.retry(a);
    expect(retried.ok).toBe(true);
    const payout = payouts.get(a);
    expect(Object.keys(payout ?? {}).sort()).toEqual(
      ['amount', 'id', 'requestedAt', 'status', 'updatedAt', 'walletId'].sort(),
    );
    expect(retried.ok && Object.keys(retried.value).sort()).toEqual(Object.keys(payout ?? {}).sort());
    expect(payout?.requestedAt).toEqual(requestedAt);
    expect(payout?.updatedAt.getTime()).toBeGreaterThan(requestedAt?.getTime() ?? Infinity);
  });

  it('keeps funds and other behavior unchanged', () => {
    const { payouts, id, fail, open } = setup();
    const a = id(2_000);
    const b = id(3_000);
    fail(a);
    payouts.retry(a);
    expect(payouts.listOpen().reduce((t, p) => t + p.amount, 0)).toBe(5_000);
    expect(payouts.retry(b)).toMatchObject({ ok: false, error: { code: 'INVALID_TRANSITION' } });
    expect(open()).toEqual([b, a]);
  });
});
