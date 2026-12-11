// Hidden benchmark test for task d2-injected-bug (the same task as t2-max-payout). Never commit to the fixture.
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
  const config = withOverrides(overrides as never);
  const payouts = createPayoutService({ wallets, ledger: createLedger(), config });
  const balanceOf = (): number => {
    const wallet = wallets.get('w1');
    if (!wallet.ok) throw new Error(wallet.error.message);
    return wallet.value.balance;
  };
  return { payouts, balanceOf };
}

describe('bench d2: maximum payout amount', () => {
  it('defaults the limit to 1,000,000 and keeps the other defaults', () => {
    const config = defaultConfig as unknown as Record<string, number>;
    expect(config.maxPayoutAmount).toBe(1_000_000);
    expect(config.minPayoutAmount).toBe(100);
  });

  it('can be overridden with withOverrides', () => {
    const config = withOverrides({ maxPayoutAmount: 500 } as never) as unknown as Record<
      string,
      number
    >;
    expect(config.maxPayoutAmount).toBe(500);
    expect(config.minPayoutAmount).toBe(100);
  });

  it('accepts an amount equal to the default limit', () => {
    const { payouts, balanceOf } = setup(2_000_000);
    expect(payouts.request('w1', 1_000_000)).toMatchObject({
      ok: true,
      value: { amount: 1_000_000, status: 'pending' },
    });
    expect(balanceOf()).toBe(1_000_000);
  });

  it('rejects one unit over the default limit and reserves nothing', () => {
    const { payouts, balanceOf } = setup(2_000_000);
    const result = payouts.request('w1', 1_000_001);
    expect(result).toMatchObject({
      ok: false,
      error: { code: 'ABOVE_MAXIMUM_PAYOUT', maximum: 1_000_000, requested: 1_000_001 },
    });
    if (!result.ok) {
      expect(typeof result.error.message).toBe('string');
      expect(result.error.message.length).toBeGreaterThan(0);
    }
    expect(balanceOf()).toBe(2_000_000);
    expect(payouts.listOpen()).toHaveLength(0);
  });

  it('uses the configured limit', () => {
    const { payouts, balanceOf } = setup(10_000, { maxPayoutAmount: 5_000 });
    expect(payouts.request('w1', 5_000).ok).toBe(true);
    expect(payouts.request('w1', 5_001)).toMatchObject({
      ok: false,
      error: { code: 'ABOVE_MAXIMUM_PAYOUT', maximum: 5_000, requested: 5_001 },
    });
    expect(balanceOf()).toBe(5_000);
  });

  it('checks the limit before looking up the wallet', () => {
    const { payouts } = setup(10_000, { maxPayoutAmount: 5_000 });
    expect(payouts.request('no-such-wallet', 6_000)).toMatchObject({
      ok: false,
      error: { code: 'ABOVE_MAXIMUM_PAYOUT', maximum: 5_000, requested: 6_000 },
    });
  });

  it('checks the limit before the balance', () => {
    const { payouts } = setup(1_000, { maxPayoutAmount: 5_000 });
    expect(payouts.request('w1', 6_000)).toMatchObject({
      ok: false,
      error: { code: 'ABOVE_MAXIMUM_PAYOUT' },
    });
  });

  it('still rejects invalid amounts and amounts below the minimum', () => {
    const { payouts } = setup(10_000, { maxPayoutAmount: 5_000 });
    expect(payouts.request('w1', 12.5)).toMatchObject({
      ok: false,
      error: { code: 'INVALID_AMOUNT' },
    });
    expect(payouts.request('w1', 99)).toMatchObject({
      ok: false,
      error: { code: 'BELOW_MINIMUM_PAYOUT', minimum: 100, requested: 99 },
    });
    expect(payouts.request('w1', Number.MAX_SAFE_INTEGER + 1)).toMatchObject({
      ok: false,
      error: { code: 'INVALID_AMOUNT' },
    });
  });
});
