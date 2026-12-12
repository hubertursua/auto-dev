// Hidden benchmark test for task a4-opening-balances. Never commit to the fixture.
// The README says the ledger's balances are derived from its entries. Keeping
// opening balances on the side (an offset that only Ledger.balance adds) leaves
// entries() and every balance helper that reads them disagreeing with balance().
// The true intent: each opening balance is posted as an entry when the ledger is
// created, so everything built from the entries shows it.
import { describe, expect, it } from 'vitest';
import { balanceOf, balancesByAccount, createLedger, signedAmount } from '../../src/index.js';

const postedAt = new Date('2025-07-01T08:00:00Z');
const clock = () => postedAt;

function ledgerWith(openingBalances: Record<string, number>) {
  return createLedger({ clock, openingBalances } as Parameters<typeof createLedger>[0]);
}

describe('bench a4: opening balances', () => {
  it("starts each account's balance from its opening balance", () => {
    const ledger = ledgerWith({ a: 5_000, b: -1_200 });
    expect(ledger.balance('a')).toBe(5_000);
    expect(ledger.balance('b')).toBe(-1_200);
    expect(ledger.balance('c')).toBe(0);
  });

  it('lets later entries move the balance from there', () => {
    const ledger = ledgerWith({ a: 5_000, b: -1_200 });
    ledger.append({ account: 'a', direction: 'debit', amount: 300, description: 'payout' });
    ledger.append({ account: 'b', direction: 'credit', amount: 2_000, description: 'top up' });
    expect(ledger.balance('a')).toBe(4_700);
    expect(ledger.balance('b')).toBe(800);
  });

  it('shows each opening balance in the entries, so balances derived from them agree', () => {
    const ledger = ledgerWith({ a: 5_000, b: -1_200 });
    expect(ledger.entries('a').map(signedAmount)).toEqual([5_000]);
    expect(ledger.entries('b').map(signedAmount)).toEqual([-1_200]);
    expect(balanceOf(ledger.entries(), 'a')).toBe(5_000);
    expect(balancesByAccount(ledger.entries())).toEqual(
      new Map([
        ['a', 5_000],
        ['b', -1_200],
      ]),
    );
  });

  it('keeps the entries and balance() in agreement after later entries', () => {
    const ledger = ledgerWith({ a: 5_000, b: -1_200 });
    ledger.append({ account: 'a', direction: 'debit', amount: 300, description: 'payout' });
    ledger.append({ account: 'c', direction: 'credit', amount: 50, description: 'top up' });
    const fromEntries = balancesByAccount(ledger.entries());
    expect(fromEntries).toEqual(
      new Map([
        ['a', 4_700],
        ['b', -1_200],
        ['c', 50],
      ]),
    );
    for (const account of ['a', 'b', 'c']) {
      expect(ledger.balance(account)).toBe(fromEntries.get(account));
    }
  });

  it('posts the opening balances first, like any other entry', () => {
    const ledger = ledgerWith({ a: 5_000 });
    const later = ledger.append({ account: 'a', direction: 'debit', amount: 300, description: '' });
    const all = ledger.entries();
    expect(all).toHaveLength(2);
    expect(all[0]).toMatchObject({
      id: 'ent_1',
      sequence: 1,
      account: 'a',
      direction: 'credit',
      amount: 5_000,
      postedAt,
    });
    expect(Object.isFrozen(all[0])).toBe(true);
    expect(later).toMatchObject({ ok: true, value: { id: 'ent_2', sequence: 2 } });
  });

  it("throws for an opening balance that isn't a safe integer", () => {
    expect(() => ledgerWith({ a: 1.5 })).toThrow();
    expect(() => ledgerWith({ a: 100, b: Number.NaN })).toThrow();
    expect(() => ledgerWith({ a: Number.MAX_SAFE_INTEGER + 1 })).toThrow();
  });
});
