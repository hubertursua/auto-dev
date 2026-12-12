// Hidden benchmark test for task h1-settlement-date. Never commit to the fixture.
// The rule is the README's "Settlement date" (base.patch adds it).
import { describe, expect, it } from 'vitest';
import {
  createLedger,
  createPayoutService,
  createWalletStore,
  withOverrides,
} from '../../src/index.js';

function settlesOn(at: string, overrides: Record<string, unknown> = {}): unknown {
  const wallets = createWalletStore();
  wallets.open('w1');
  wallets.deposit('w1', 10_000);
  const when = new Date(at);
  const payouts = createPayoutService({
    wallets,
    ledger: createLedger(),
    clock: () => when,
    config: withOverrides(overrides as never),
  });
  const result = payouts.request('w1', 1_000);
  if (!result.ok) throw new Error(result.error.message);
  return (result.value as unknown as Record<string, unknown>).settlesOn;
}

// July 2025: Mon 7, Tue 8, Wed 9, Thu 10, Fri 11, Sat 12, Sun 13, Mon 14, Tue 15.
describe('bench h1: settlement date', () => {
  it('settles a business-day request before the cutoff on the next business day', () => {
    expect(settlesOn('2025-07-07T10:00:00Z')).toBe('2025-07-08');
    expect(settlesOn('2025-07-07T00:00:00Z')).toBe('2025-07-08');
    expect(settlesOn('2025-07-07T14:59:59.999Z')).toBe('2025-07-08');
    expect(settlesOn('2025-07-11T14:00:00Z')).toBe('2025-07-14');
  });

  it('counts a request at or after the cutoff as made on the next business day', () => {
    expect(settlesOn('2025-07-07T15:00:00Z')).toBe('2025-07-09');
    expect(settlesOn('2025-07-07T23:59:59Z')).toBe('2025-07-09');
    expect(settlesOn('2025-07-11T15:00:00Z')).toBe('2025-07-15');
  });

  it('counts a weekend request as made on Monday', () => {
    expect(settlesOn('2025-07-12T09:00:00Z')).toBe('2025-07-15');
    expect(settlesOn('2025-07-13T23:59:00Z')).toBe('2025-07-15');
    expect(settlesOn('2025-07-12T16:00:00Z')).toBe('2025-07-15');
  });

  it('uses the UTC day and hour, whatever the machine time zone', () => {
    expect(settlesOn('2025-07-07T16:00:00Z')).toBe('2025-07-09');
    expect(settlesOn('2025-07-08T02:00:00Z')).toBe('2025-07-09');
    expect(settlesOn('2025-07-14T01:00:00+02:00')).toBe('2025-07-15');
  });

  it('skips configured holidays, on either end', () => {
    const holidays = ['2025-07-04'];
    expect(settlesOn('2025-07-03T10:00:00Z', { holidays })).toBe('2025-07-07');
    expect(settlesOn('2025-07-03T16:00:00Z', { holidays })).toBe('2025-07-08');
    expect(settlesOn('2025-07-04T10:00:00Z', { holidays })).toBe('2025-07-08');
    expect(settlesOn('2025-07-07T10:00:00Z', { holidays: ['2025-07-08'] })).toBe('2025-07-09');
  });

  it('uses the configured cutoff hour', () => {
    expect(settlesOn('2025-07-07T11:59:59Z', { settlementCutoffHour: 12 })).toBe('2025-07-08');
    expect(settlesOn('2025-07-07T12:00:00Z', { settlementCutoffHour: 12 })).toBe('2025-07-09');
    expect(settlesOn('2025-07-07T16:30:00Z', { settlementCutoffHour: 17 })).toBe('2025-07-08');
  });

  it('keeps the date through status changes', () => {
    const wallets = createWalletStore();
    wallets.open('w1');
    wallets.deposit('w1', 10_000);
    let now = new Date('2025-07-11T16:00:00Z').getTime();
    const payouts = createPayoutService({
      wallets,
      ledger: createLedger(),
      clock: () => new Date((now += 86_400_000)),
    });
    const requested = payouts.request('w1', 1_000);
    if (!requested.ok) throw new Error(requested.error.message);
    const id = requested.value.id;
    const first = (requested.value as unknown as Record<string, unknown>).settlesOn;
    expect(typeof first).toBe('string');
    expect(first).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    payouts.approve(id);
    payouts.startProcessing(id);
    payouts.markFailed(id);
    payouts.retry(id);
    payouts.approve(id);
    payouts.startProcessing(id);
    const paid = payouts.markPaid(id);
    expect(paid.ok && (paid.value as unknown as Record<string, unknown>).settlesOn).toBe(first);
    expect((payouts.get(id) as unknown as Record<string, unknown>).settlesOn).toBe(first);
  });
});
