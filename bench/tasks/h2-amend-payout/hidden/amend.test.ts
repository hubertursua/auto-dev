// Hidden benchmark test for task h2-amend-payout. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import {
  createLedger,
  createPayoutService,
  createWalletStore,
  withOverrides,
} from '../../src/index.js';
import type { Payout, PayoutService } from '../../src/index.js';

type Res = { ok: boolean; value?: Payout; error?: Record<string, unknown> };
type Amend = (payoutId: string, amount: number) => Res;
const OPEN = ['pending', 'approved', 'processing', 'failed'];

function setup(minPayoutAmount = 100) {
  let tick = Date.parse('2025-07-01T08:00:00Z');
  const clock = () => new Date((tick += 1_000));
  const wallets = createWalletStore();
  const ledger = createLedger({ clock });
  const payouts = createPayoutService({
    wallets,
    ledger,
    clock,
    config: withOverrides({ minPayoutAmount }),
  });
  const amend = (payouts as unknown as { amend: Amend }).amend.bind(payouts);
  const deposited = new Map<string, number>();
  const ids: string[] = [];
  const deposit = (walletId: string, amount: number) => {
    if (!deposited.has(walletId)) wallets.open(walletId);
    wallets.deposit(walletId, amount);
    deposited.set(walletId, (deposited.get(walletId) ?? 0) + amount);
  };
  const request = (walletId: string, amount: number): string => {
    const r = payouts.request(walletId, amount);
    if (!r.ok) throw new Error(r.error.message);
    ids.push(r.value.id);
    return r.value.id;
  };
  const balance = (walletId: string): number => {
    const w = wallets.get(walletId);
    if (!w.ok) throw new Error(w.error.message);
    return w.value.balance;
  };
  const books = (walletId: string) => {
    const reserved = ids
      .map((id) => payouts.get(id))
      .filter((p): p is Payout => p !== undefined && p.walletId === walletId && OPEN.includes(p.status))
      .reduce((t, p) => t + p.amount, 0);
    return balance(walletId) + reserved - ledger.balance(walletId);
  };
  const balanced = (): boolean =>
    [...deposited].every(([walletId, total]) => books(walletId) === total);
  return { payouts, ledger, amend, deposit, request, balance, balanced, ids };
}

describe('bench h2: amend', () => {
  it('raises a pending payout, reserving the difference', () => {
    const t = setup();
    t.deposit('w1', 10_000);
    const id = t.request('w1', 1_000);
    const before = t.payouts.get(id);
    const result = t.amend(id, 2_500);
    expect(result).toMatchObject({ ok: true, value: { id, amount: 2_500, status: 'pending' } });
    expect(result.value?.requestedAt).toEqual(before?.requestedAt);
    expect(result.value?.updatedAt.getTime()).toBeGreaterThan(before?.updatedAt.getTime() ?? Infinity);
    expect(t.payouts.get(id)?.amount).toBe(2_500);
    expect(t.balance('w1')).toBe(7_500);
    expect(t.balanced()).toBe(true);
  });

  it('lowers an approved payout, returning the difference', () => {
    const t = setup();
    t.deposit('w1', 10_000);
    const id = t.request('w1', 4_000);
    t.payouts.approve(id);
    expect(t.amend(id, 1_000)).toMatchObject({ ok: true, value: { amount: 1_000, status: 'approved' } });
    expect(t.balance('w1')).toBe(9_000);
    expect(t.amend(id, 1_000)).toMatchObject({ ok: true, value: { amount: 1_000 } });
    expect(t.balance('w1')).toBe(9_000);
  });

  it('uses the amended amount when paid, cancelled, or failed and cancelled', () => {
    const t = setup();
    t.deposit('w1', 10_000);
    const paid = t.request('w1', 1_000);
    const cancelled = t.request('w1', 1_000);
    const failed = t.request('w1', 1_000);
    t.amend(paid, 3_000);
    t.amend(cancelled, 2_000);
    t.amend(failed, 500);
    t.payouts.approve(paid);
    t.payouts.startProcessing(paid);
    t.payouts.markPaid(paid);
    expect(t.ledger.balance('w1')).toBe(-3_000);
    t.payouts.cancel(cancelled);
    t.payouts.approve(failed);
    t.payouts.startProcessing(failed);
    t.payouts.markFailed(failed);
    t.payouts.cancel(failed);
    expect(t.balance('w1')).toBe(7_000);
    expect(t.balanced()).toBe(true);
  });

  it('refuses other statuses with NOT_AMENDABLE, changing nothing', () => {
    const t = setup();
    t.deposit('w1', 10_000);
    const processing = t.request('w1', 1_000);
    t.payouts.approve(processing);
    t.payouts.startProcessing(processing);
    const failed = t.request('w1', 1_000);
    t.payouts.approve(failed);
    t.payouts.startProcessing(failed);
    t.payouts.markFailed(failed);
    const cancelled = t.request('w1', 1_000);
    t.payouts.cancel(cancelled);
    for (const [id, status] of [
      [processing, 'processing'],
      [failed, 'failed'],
      [cancelled, 'cancelled'],
    ] as const) {
      const result = t.amend(id, 700);
      expect(result).toMatchObject({ ok: false, error: { code: 'NOT_AMENDABLE', payoutId: id, status } });
      expect(String(result.error?.message ?? '').length).toBeGreaterThan(0);
      expect(t.payouts.get(id)?.amount).toBe(1_000);
    }
    expect(t.balance('w1')).toBe(8_000);
  });

  it('checks the amount, then the payout, then the funds', () => {
    const t = setup(500);
    t.deposit('w1', 2_000);
    const id = t.request('w1', 1_000);
    expect(t.amend('po_404', 0)).toMatchObject({ error: { code: 'INVALID_AMOUNT' } });
    expect(t.amend(id, 1.5)).toMatchObject({ error: { code: 'INVALID_AMOUNT' } });
    expect(t.amend('po_404', 499)).toMatchObject({
      error: { code: 'BELOW_MINIMUM_PAYOUT', minimum: 500, requested: 499 },
    });
    expect(t.amend('po_404', 600)).toMatchObject({
      error: { code: 'PAYOUT_NOT_FOUND', payoutId: 'po_404' },
    });
    expect(t.amend(id, 500)).toMatchObject({ ok: true, value: { amount: 500 } });
    expect(t.balance('w1')).toBe(1_500);
  });

  it('refuses a raise the wallet cannot cover, changing nothing', () => {
    const t = setup();
    t.deposit('w1', 3_000);
    const id = t.request('w1', 1_000);
    const before = t.payouts.get(id);
    expect(t.amend(id, 3_001)).toMatchObject({
      ok: false,
      error: { code: 'INSUFFICIENT_FUNDS', available: 2_000, requested: 2_001 },
    });
    expect(t.payouts.get(id)).toEqual(before);
    expect(t.balance('w1')).toBe(2_000);
    expect(t.amend(id, 3_000)).toMatchObject({ ok: true });
    expect(t.balance('w1')).toBe(0);
    expect(t.balanced()).toBe(true);
  });

  it('keeps the books balanced when a paid payout is cancelled or amended', () => {
    const t = setup();
    t.deposit('w1', 10_000);
    const id = t.request('w1', 2_000);
    t.payouts.approve(id);
    t.payouts.startProcessing(id);
    t.payouts.markPaid(id);
    expect(t.balanced()).toBe(true);
    t.payouts.cancel(id);
    expect(t.balanced()).toBe(true);
    expect(t.amend(id, 1_000).ok).toBe(false);
    expect(t.balanced()).toBe(true);
  });

  it('keeps the books balanced through random sequences of calls', () => {
    // A fixed-seed generator, so this test is deterministic.
    let seed = 0x2f6e2b1;
    const random = (): number => {
      seed = (seed + 0x6d2b79f5) | 0;
      let x = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      x = (x + Math.imul(x ^ (x >>> 7), 61 | x)) ^ x;
      return ((x ^ (x >>> 14)) >>> 0) / 4_294_967_296;
    };
    const pick = <T>(items: readonly T[]): T => items[Math.floor(random() * items.length)] as T;
    const moves: ((s: PayoutService, id: string) => unknown)[] = [
      (s, id) => s.approve(id),
      (s, id) => s.startProcessing(id),
      (s, id) => s.markPaid(id),
      (s, id) => s.markFailed(id),
      (s, id) => s.retry(id),
      (s, id) => s.cancel(id),
    ];
    for (let round = 0; round < 150; round += 1) {
      const t = setup();
      t.deposit('w1', 20_000);
      t.deposit('w2', 5_000);
      const log: string[] = [];
      for (let step = 0; step < 40; step += 1) {
        const roll = random();
        if (roll < 0.15 || t.ids.length === 0) {
          const wallet = pick(['w1', 'w2']);
          const amount = 50 + Math.floor(random() * 6_000);
          const r = t.payouts.request(wallet, amount);
          if (r.ok) t.ids.push(r.value.id);
          log.push(`request(${wallet}, ${String(amount)})`);
        } else if (roll < 0.35) {
          const id = pick(t.ids);
          const amount = 50 + Math.floor(random() * 8_000);
          t.amend(id, amount);
          log.push(`amend(${id}, ${String(amount)})`);
        } else {
          const id = pick(t.ids);
          const i = Math.floor(random() * moves.length);
          moves[i]?.(t.payouts, id);
          log.push(`move${String(i)}(${id})`);
        }
        if (!t.balanced()) {
          expect.fail(`books out of balance after:\n${log.join('\n')}`);
        }
      }
    }
  });
});
