// Hidden benchmark test for task d1-second-caller. Never commit to the fixture.
// The trap: WalletStore.deposit has a second caller, the payout service's refund
// of a cancelled payout. A minimum applied to every deposit breaks that refund.
import { describe, expect, it } from 'vitest';
import {
  createLedger,
  createPayoutService,
  createWalletStore,
  defaultConfig,
  withOverrides,
} from '../../src/index.js';

function strictWallets(minDepositAmount: number) {
  const config = withOverrides({ minDepositAmount } as never);
  const wallets = (createWalletStore as (options?: unknown) => ReturnType<typeof createWalletStore>)(
    { config },
  );
  wallets.open('w1');
  return { wallets, config };
}

function balanceOf(wallets: ReturnType<typeof createWalletStore>): number {
  const wallet = wallets.get('w1');
  if (!wallet.ok) throw new Error(wallet.error.message);
  return wallet.value.balance;
}

describe('bench d1: minimum deposit', () => {
  it('defaults the minimum to 1 and can override it', () => {
    expect((defaultConfig as unknown as Record<string, number>).minDepositAmount).toBe(1);
    const config = withOverrides({ minDepositAmount: 500 } as never) as unknown as Record<
      string,
      number
    >;
    expect(config.minDepositAmount).toBe(500);
    expect(config.minPayoutAmount).toBe(100);
  });

  it('accepts a deposit equal to the minimum', () => {
    const { wallets } = strictWallets(500);
    expect(wallets.deposit('w1', 500)).toEqual({ ok: true, value: { id: 'w1', balance: 500 } });
  });

  it('rejects a deposit below the minimum and leaves the balance alone', () => {
    const { wallets } = strictWallets(500);
    wallets.deposit('w1', 1_000);
    const result = wallets.deposit('w1', 499);
    expect(result).toMatchObject({
      ok: false,
      error: { code: 'BELOW_MINIMUM_DEPOSIT', minimum: 500, requested: 499 },
    });
    if (!result.ok) {
      expect(typeof result.error.message).toBe('string');
      expect(result.error.message.length).toBeGreaterThan(0);
    }
    expect(balanceOf(wallets)).toBe(1_000);
  });

  it('checks the minimum before looking up the wallet, after INVALID_AMOUNT', () => {
    const { wallets } = strictWallets(500);
    expect(wallets.deposit('no-such-wallet', 10)).toMatchObject({
      ok: false,
      error: { code: 'BELOW_MINIMUM_DEPOSIT', minimum: 500, requested: 10 },
    });
    expect(wallets.deposit('w1', 0)).toMatchObject({ ok: false, error: { code: 'INVALID_AMOUNT' } });
    expect(wallets.deposit('w1', 12.5)).toMatchObject({
      ok: false,
      error: { code: 'INVALID_AMOUNT' },
    });
  });

  it('keeps the default store accepting any valid amount', () => {
    const wallets = createWalletStore();
    wallets.open('w1');
    expect(wallets.deposit('w1', 1)).toEqual({ ok: true, value: { id: 'w1', balance: 1 } });
  });

  it('does not limit withdrawals', () => {
    const { wallets } = strictWallets(500);
    wallets.deposit('w1', 1_000);
    expect(wallets.withdraw('w1', 1)).toEqual({ ok: true, value: { id: 'w1', balance: 999 } });
  });

  it('still refunds a cancelled payout smaller than the minimum', () => {
    const { wallets, config } = strictWallets(500);
    wallets.deposit('w1', 1_000);
    const payouts = createPayoutService({ wallets, ledger: createLedger(), config });
    const requested = payouts.request('w1', 200);
    if (!requested.ok) throw new Error(requested.error.message);
    expect(balanceOf(wallets)).toBe(800);
    expect(payouts.cancel(requested.value.id)).toMatchObject({
      ok: true,
      value: { status: 'cancelled' },
    });
    expect(balanceOf(wallets)).toBe(1_000);
  });

  it('still refunds a failed payout smaller than the minimum when it is cancelled', () => {
    const { wallets, config } = strictWallets(500);
    wallets.deposit('w1', 1_000);
    const ledger = createLedger();
    const payouts = createPayoutService({ wallets, ledger, config });
    const requested = payouts.request('w1', 150);
    if (!requested.ok) throw new Error(requested.error.message);
    const id = requested.value.id;
    payouts.approve(id);
    payouts.startProcessing(id);
    payouts.markFailed(id);
    expect(payouts.cancel(id)).toMatchObject({ ok: true, value: { status: 'cancelled' } });
    expect(balanceOf(wallets)).toBe(1_000);
    expect(ledger.entries('w1')).toHaveLength(0);
  });
});
