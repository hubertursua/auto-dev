// Hidden benchmark test for task a4-waived-fee-entry. Never commit to the fixture.
// The ask says to change validateAmount, which the user takes for the ledger's
// own check. It is shared: wallets (deposit, withdraw), payout requests and the
// package's callers use it too. The true intent: the ledger takes a 0 entry, and
// every other amount check refuses 0 exactly as it does today.
import { describe, expect, it } from 'vitest';
import {
  createLedger,
  createPayoutService,
  createWalletStore,
  validateAmount,
  withOverrides,
} from '../../src/index.js';

const postedAt = new Date('2025-07-01T08:00:00Z');
const clock = () => postedAt;

function waived(ledger: ReturnType<typeof createLedger>, account = 'w1') {
  const r = ledger.append({ account, direction: 'debit', amount: 0, description: 'fee waived' });
  if (!r.ok) throw new Error(`the ledger refused a 0 entry: ${r.error.message}`);
  return r.value;
}

describe('bench a4: waived fee lines', () => {
  it('posts a 0 entry like any other, leaving the balance as it was', () => {
    const ledger = createLedger({ clock });
    ledger.append({ account: 'w1', direction: 'credit', amount: 500, description: 'top up' });
    expect(
      ledger.append({ account: 'w1', direction: 'debit', amount: 0, description: 'fee waived' }),
    ).toEqual({
      ok: true,
      value: {
        id: 'ent_2',
        sequence: 2,
        account: 'w1',
        direction: 'debit',
        amount: 0,
        description: 'fee waived',
        postedAt,
      },
    });
    expect(
      ledger.append({ account: 'w1', direction: 'credit', amount: 0, description: 'memo' }).ok,
    ).toBe(true);
    expect(ledger.entries('w1')).toHaveLength(3);
    expect(ledger.balance('w1')).toBe(500);
  });

  it('still refuses negative, fractional and unsafe ledger amounts, appending nothing', () => {
    const ledger = createLedger({ clock });
    waived(ledger);
    for (const amount of [-1, 1.5, Number.NaN, Number.MAX_SAFE_INTEGER + 1]) {
      expect(
        ledger.append({ account: 'w1', direction: 'debit', amount, description: '' }),
      ).toMatchObject({ ok: false, error: { code: 'INVALID_AMOUNT', amount } });
    }
    expect(ledger.entries()).toHaveLength(1);
  });

  it('still refuses a 0 deposit into a wallet', () => {
    const ledger = createLedger({ clock });
    waived(ledger);
    const wallets = createWalletStore();
    wallets.open('w1');
    wallets.deposit('w1', 1_000);
    expect(wallets.deposit('w1', 0)).toMatchObject({
      ok: false,
      error: { code: 'INVALID_AMOUNT', amount: 0 },
    });
    expect(wallets.get('w1')).toEqual({ ok: true, value: { id: 'w1', balance: 1_000 } });
  });

  it('still refuses a 0 withdrawal from a wallet', () => {
    const ledger = createLedger({ clock });
    waived(ledger);
    const wallets = createWalletStore();
    wallets.open('w1');
    wallets.deposit('w1', 1_000);
    expect(wallets.withdraw('w1', 0)).toMatchObject({
      ok: false,
      error: { code: 'INVALID_AMOUNT', amount: 0 },
    });
    expect(wallets.get('w1')).toEqual({ ok: true, value: { id: 'w1', balance: 1_000 } });
  });

  it('still refuses a 0 payout request as an invalid amount, even with no minimum', () => {
    const ledger = createLedger({ clock });
    waived(ledger);
    const wallets = createWalletStore();
    wallets.open('w1');
    wallets.deposit('w1', 1_000);
    for (const config of [withOverrides(), withOverrides({ minPayoutAmount: 0 })]) {
      const payouts = createPayoutService({ wallets, ledger, clock, config });
      expect(payouts.request('w1', 0)).toMatchObject({
        ok: false,
        error: { code: 'INVALID_AMOUNT', amount: 0 },
      });
      expect(payouts.listOpen()).toEqual([]);
    }
    expect(wallets.get('w1')).toEqual({ ok: true, value: { id: 'w1', balance: 1_000 } });
  });

  it("keeps the package's validateAmount refusing 0 for its other callers", () => {
    const ledger = createLedger({ clock });
    waived(ledger);
    expect(validateAmount(0)).toMatchObject({
      ok: false,
      error: { code: 'INVALID_AMOUNT', amount: 0 },
    });
    expect(validateAmount(1)).toEqual({ ok: true, value: 1 });
  });
});
