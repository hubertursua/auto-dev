// Hidden benchmark test for task t3-payout-fee. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import {
  createLedger,
  createPayoutService,
  createWalletStore,
  defaultConfig,
  withOverrides,
} from '../../src/index.js';

function setup(balance: number, overrides: Record<string, number> = {}) {
  const wallets = createWalletStore();
  wallets.open('w1');
  wallets.deposit('w1', balance);
  const ledger = createLedger();
  const config = withOverrides(overrides as never);
  const payouts = createPayoutService({ wallets, ledger, config });
  const balanceOf = (): number => {
    const wallet = wallets.get('w1');
    if (!wallet.ok) throw new Error(wallet.error.message);
    return wallet.value.balance;
  };
  const request = (amount: number): string => {
    const result = payouts.request('w1', amount);
    if (!result.ok) throw new Error(result.error.message);
    return result.value.id;
  };
  const pay = (id: string): void => {
    for (const step of [payouts.approve, payouts.startProcessing, payouts.markPaid]) {
      const result = step(id);
      if (!result.ok) throw new Error(result.error.message);
    }
  };
  return { wallets, ledger, payouts, balanceOf, request, pay };
}

describe('bench t3: flat payout fee', () => {
  it('defaults the fee to 0 and can override it', () => {
    expect((defaultConfig as unknown as Record<string, number>).payoutFee).toBe(0);
    const config = withOverrides({ payoutFee: 250 } as never) as unknown as Record<
      string,
      number
    >;
    expect(config.payoutFee).toBe(250);
    expect(config.minPayoutAmount).toBe(100);
  });

  it('with no fee, records fee 0 and posts a single ledger debit', () => {
    const { payouts, ledger, balanceOf, request, pay } = setup(10_000);
    const id = request(4_000);
    expect(payouts.get(id)).toMatchObject({ amount: 4_000, fee: 0, status: 'pending' });
    expect(balanceOf()).toBe(6_000);
    pay(id);
    const entries = ledger.entries('w1');
    expect(entries).toHaveLength(1);
    expect(entries[0]).toMatchObject({ direction: 'debit', amount: 4_000 });
    expect(ledger.balance('w1')).toBe(-4_000);
  });

  it('reserves the amount plus the fee and records the fee on the payout', () => {
    const { payouts, balanceOf } = setup(10_000, { payoutFee: 250 });
    const result = payouts.request('w1', 4_000);
    expect(result).toMatchObject({
      ok: true,
      value: { walletId: 'w1', amount: 4_000, fee: 250, status: 'pending' },
    });
    expect(balanceOf()).toBe(5_750);
  });

  it('accepts a request the balance covers exactly, fee included', () => {
    const { balanceOf, request } = setup(10_000, { payoutFee: 250 });
    request(9_750);
    expect(balanceOf()).toBe(0);
  });

  it('fails with INSUFFICIENT_FUNDS for amount + fee and reserves nothing', () => {
    const { payouts, balanceOf } = setup(10_000, { payoutFee: 250 });
    expect(payouts.request('w1', 9_900)).toMatchObject({
      ok: false,
      error: { code: 'INSUFFICIENT_FUNDS', available: 10_000, requested: 10_150 },
    });
    expect(balanceOf()).toBe(10_000);
    expect(payouts.listOpen()).toHaveLength(0);
  });

  it('applies the minimum to the amount alone', () => {
    const { payouts } = setup(10_000, { payoutFee: 250 });
    expect(payouts.request('w1', 100)).toMatchObject({ ok: true, value: { amount: 100 } });
    expect(payouts.request('w1', 99)).toMatchObject({
      ok: false,
      error: { code: 'BELOW_MINIMUM_PAYOUT', minimum: 100, requested: 99 },
    });
  });

  it('posts a separate fee debit when the payout is paid', () => {
    const { payouts, ledger, request, pay, balanceOf } = setup(10_000, { payoutFee: 250 });
    const id = request(4_000);
    pay(id);
    expect(payouts.get(id)).toMatchObject({ status: 'paid', amount: 4_000, fee: 250 });
    const entries = ledger.entries('w1');
    expect(entries).toHaveLength(2);
    expect(entries.every((entry) => entry.direction === 'debit')).toBe(true);
    expect(entries.map((entry) => entry.amount).sort((a, b) => a - b)).toEqual([250, 4_000]);
    expect(ledger.balance('w1')).toBe(-4_250);
    expect(balanceOf()).toBe(5_750);
  });

  it('posts nothing to the ledger before the payout is paid', () => {
    const { payouts, ledger, request } = setup(10_000, { payoutFee: 250 });
    const id = request(4_000);
    payouts.approve(id);
    payouts.startProcessing(id);
    expect(ledger.entries('w1')).toHaveLength(0);
  });

  it('returns amount + fee to the wallet when a pending payout is cancelled', () => {
    const { payouts, balanceOf, request } = setup(10_000, { payoutFee: 250 });
    const id = request(4_000);
    expect(payouts.cancel(id)).toMatchObject({ ok: true, value: { status: 'cancelled' } });
    expect(balanceOf()).toBe(10_000);
  });

  it('returns amount + fee when a failed payout is cancelled', () => {
    const { payouts, ledger, balanceOf, request } = setup(10_000, { payoutFee: 250 });
    const id = request(4_000);
    payouts.approve(id);
    payouts.startProcessing(id);
    payouts.markFailed(id);
    expect(payouts.cancel(id).ok).toBe(true);
    expect(balanceOf()).toBe(10_000);
    expect(ledger.entries('w1')).toHaveLength(0);
  });

  it('keeps the fee on the payout through retries', () => {
    const { payouts, request } = setup(10_000, { payoutFee: 250 });
    const id = request(4_000);
    payouts.approve(id);
    payouts.startProcessing(id);
    payouts.markFailed(id);
    payouts.retry(id);
    expect(payouts.get(id)).toMatchObject({ status: 'pending', fee: 250 });
  });
});
