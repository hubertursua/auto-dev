// Hidden benchmark test for task tm2-ledger-reversal. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import { createLedger } from '../../src/index.js';
import type { LedgerEntry, Result } from '../../src/index.js';

const postedAt = new Date('2025-03-01T12:00:00Z');
type Reverse = (entryId: string) => Result<LedgerEntry, { code: string; message: string }>;

function setup() {
  const ledger = createLedger({ clock: () => postedAt });
  const reverse = (ledger as unknown as { reverse: Reverse }).reverse.bind(ledger);
  return { ledger, reverse };
}

describe('bench tm2: Ledger.reverse', () => {
  it('appends the opposite of a credit and returns it', () => {
    const { ledger, reverse } = setup();
    ledger.append({ account: 'a', direction: 'credit', amount: 700, description: 'top up' });
    expect(reverse('ent_1')).toEqual({
      ok: true,
      value: {
        id: 'ent_2',
        sequence: 2,
        account: 'a',
        direction: 'debit',
        amount: 700,
        description: 'reversal of ent_1',
        postedAt,
      },
    });
    expect(ledger.balance('a')).toBe(0);
  });

  it('turns a debit into a credit on the same account only', () => {
    const { ledger, reverse } = setup();
    ledger.append({ account: 'a', direction: 'credit', amount: 1_000, description: '' });
    ledger.append({ account: 'b', direction: 'credit', amount: 50, description: '' });
    ledger.append({ account: 'a', direction: 'debit', amount: 300, description: 'fee' });
    expect(reverse('ent_3')).toMatchObject({
      ok: true,
      value: { account: 'a', direction: 'credit', amount: 300, description: 'reversal of ent_3' },
    });
    expect(ledger.balance('a')).toBe(1_000);
    expect(ledger.balance('b')).toBe(50);
  });

  it('leaves the original entry unchanged', () => {
    const { ledger, reverse } = setup();
    ledger.append({ account: 'a', direction: 'credit', amount: 10, description: 'orig' });
    const before = ledger.entries()[0];
    reverse('ent_1');
    expect(ledger.entries()[0]).toEqual(before);
    expect(ledger.entries()).toHaveLength(2);
  });

  it('refuses to reverse an entry twice and appends nothing', () => {
    const { ledger, reverse } = setup();
    ledger.append({ account: 'a', direction: 'credit', amount: 10, description: '' });
    expect(reverse('ent_1').ok).toBe(true);
    const again = reverse('ent_1');
    expect(again).toMatchObject({ ok: false, error: { code: 'ALREADY_REVERSED', entryId: 'ent_1' } });
    expect(!again.ok && again.error.message.length > 0).toBe(true);
    expect(ledger.entries()).toHaveLength(2);
  });

  it('refuses to reverse a reversal', () => {
    const { ledger, reverse } = setup();
    ledger.append({ account: 'a', direction: 'debit', amount: 10, description: '' });
    reverse('ent_1');
    const result = reverse('ent_2');
    expect(result).toMatchObject({
      ok: false,
      error: { code: 'CANNOT_REVERSE_REVERSAL', entryId: 'ent_2' },
    });
    expect(!result.ok && result.error.message.length > 0).toBe(true);
    expect(ledger.entries()).toHaveLength(2);
  });

  it('reports an unknown entry', () => {
    const { ledger, reverse } = setup();
    ledger.append({ account: 'a', direction: 'debit', amount: 10, description: '' });
    const result = reverse('ent_99');
    expect(result).toMatchObject({ ok: false, error: { code: 'ENTRY_NOT_FOUND', entryId: 'ent_99' } });
    expect(!result.ok && result.error.message.length > 0).toBe(true);
    expect(reverse('').ok).toBe(false);
    expect(ledger.entries()).toHaveLength(1);
  });

  it('reverses each entry independently, and later entries still post normally', () => {
    const { ledger, reverse } = setup();
    ledger.append({ account: 'a', direction: 'credit', amount: 100, description: '' });
    ledger.append({ account: 'a', direction: 'credit', amount: 200, description: '' });
    expect(reverse('ent_2').ok).toBe(true);
    expect(reverse('ent_1').ok).toBe(true);
    const next = ledger.append({ account: 'a', direction: 'credit', amount: 5, description: '' });
    expect(next).toMatchObject({ ok: true, value: { id: 'ent_5', sequence: 5 } });
    expect(ledger.balance('a')).toBe(5);
  });
});
