// Hidden benchmark test for task t1-funds-message. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import { createLedger, createPayoutService, createWalletStore } from '../../src/index.js';

function walletWith(balance: number) {
  const wallets = createWalletStore();
  wallets.open('w1');
  if (balance > 0) wallets.deposit('w1', balance);
  return wallets;
}

describe('bench t1: INSUFFICIENT_FUNDS message', () => {
  it('withdraw reports the new message with the same code and fields', () => {
    const wallets = walletWith(1200);
    expect(wallets.withdraw('w1', 5000)).toEqual({
      ok: false,
      error: {
        code: 'INSUFFICIENT_FUNDS',
        message: 'wallet w1 cannot cover 5000: only 1200 available',
        available: 1200,
        requested: 5000,
      },
    });
  });

  it('uses the wallet id and numbers of the failing call', () => {
    const wallets = createWalletStore();
    wallets.open('acct-9');
    wallets.deposit('acct-9', 1);
    const result = wallets.withdraw('acct-9', 2);
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.message).toBe('wallet acct-9 cannot cover 2: only 1 available');
    }
  });

  it('says only 0 available for an empty wallet', () => {
    const result = walletWith(0).withdraw('w1', 300);
    expect(result).toMatchObject({
      ok: false,
      error: {
        code: 'INSUFFICIENT_FUNDS',
        message: 'wallet w1 cannot cover 300: only 0 available',
        available: 0,
        requested: 300,
      },
    });
  });

  it('leaves the balance unchanged after the failure', () => {
    const wallets = walletWith(1200);
    wallets.withdraw('w1', 5000);
    expect(wallets.get('w1')).toEqual({ ok: true, value: { id: 'w1', balance: 1200 } });
  });

  it('a payout request short of funds returns the same error', () => {
    const wallets = walletWith(1200);
    const payouts = createPayoutService({ wallets, ledger: createLedger() });
    expect(payouts.request('w1', 5000)).toEqual({
      ok: false,
      error: {
        code: 'INSUFFICIENT_FUNDS',
        message: 'wallet w1 cannot cover 5000: only 1200 available',
        available: 1200,
        requested: 5000,
      },
    });
  });

  it('a withdrawal the balance covers still succeeds', () => {
    expect(walletWith(1200).withdraw('w1', 1200)).toEqual({
      ok: true,
      value: { id: 'w1', balance: 0 },
    });
  });
});
