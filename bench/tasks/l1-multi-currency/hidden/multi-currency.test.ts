// Hidden benchmark test for task l1-multi-currency. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import {
  balanceOf,
  createLedger,
  createPayoutService,
  createRecordStore,
  createWalletStore,
  defaultConfig,
  withOverrides,
} from '../../src/index.js';

type Res = { ok: boolean; value?: Record<string, unknown>; error?: Record<string, unknown> };
type AnyFn = (...args: unknown[]) => unknown;

const at = new Date('2025-07-01T08:00:00Z');
const clock = () => at;
const cfg = (o: Record<string, unknown>) => withOverrides(o as never);

/** Wallets, ledger and payouts sharing one config. */
function setup(overrides: Record<string, unknown> = {}) {
  const config = cfg(overrides);
  const wallets = (createWalletStore as unknown as AnyFn)({ config }) as ReturnType<
    typeof createWalletStore
  >;
  const ledger = createLedger({ clock, config } as never);
  const payouts = createPayoutService({ wallets, ledger, clock, config });
  const open = (id: string, currency?: string, amount = 100_000): Res => {
    const r = (wallets.open as unknown as AnyFn)(id, currency) as Res;
    if (r.ok) wallets.deposit(id, amount);
    return r;
  };
  const paid = (walletId: string, amount: number) => {
    const r = payouts.request(walletId, amount);
    if (!r.ok) throw new Error(r.error.message);
    payouts.approve(r.value.id);
    payouts.startProcessing(r.value.id);
    payouts.markPaid(r.value.id);
    return r.value;
  };
  return { config, wallets, ledger, payouts, open, paid };
}

const ledgerBalance = (ledger: ReturnType<typeof createLedger>, account: string, currency?: string) =>
  (ledger.balance as unknown as AnyFn)(account, currency) as number;

describe('bench l1: config and wallets', () => {
  it('accepts only USD by default, as the default currency', () => {
    expect((defaultConfig as unknown as { currencies: unknown }).currencies).toEqual(['USD']);
    const wallets = createWalletStore();
    expect(wallets.open('w1')).toEqual({ ok: true, value: { id: 'w1', balance: 0, currency: 'USD' } });
    expect(wallets.deposit('w1', 500)).toEqual({
      ok: true,
      value: { id: 'w1', balance: 500, currency: 'USD' },
    });
  });

  it('opens a wallet in a configured currency and keeps it on every snapshot', () => {
    const t = setup({ currencies: ['USD', 'EUR'] });
    expect(t.open('w1', 'EUR', 1_000)).toMatchObject({ ok: true, value: { currency: 'EUR' } });
    expect(t.wallets.get('w1')).toEqual({ ok: true, value: { id: 'w1', balance: 1_000, currency: 'EUR' } });
    expect(t.wallets.withdraw('w1', 400)).toMatchObject({ ok: true, value: { balance: 600, currency: 'EUR' } });
  });

  it('uses the first configured currency as the default', () => {
    const t = setup({ currencies: ['EUR', 'USD'] });
    expect(t.open('w1')).toMatchObject({ ok: true, value: { currency: 'EUR' } });
    const entry = t.ledger.append({ account: 'a', direction: 'credit', amount: 5, description: '' });
    expect(entry).toMatchObject({ ok: true, value: { currency: 'EUR' } });
    const records = createRecordStore({ clock, config: t.config });
    const record = records.createRecord({ context: 'invoice', category: 'goods', amount: 9, reference: 'I-1' });
    expect((record as unknown as { currency: string }).currency).toBe('EUR');
  });

  it('refuses an unsupported currency and opens nothing', () => {
    const t = setup({ currencies: ['USD', 'EUR'] });
    expect(t.open('w1', 'GBP')).toMatchObject({
      ok: false,
      error: { code: 'UNSUPPORTED_CURRENCY', currency: 'GBP' },
    });
    expect(t.wallets.get('w1')).toMatchObject({ ok: false, error: { code: 'WALLET_NOT_FOUND' } });
    expect(t.open('w1', 'EUR')).toMatchObject({ ok: true, value: { currency: 'EUR' } });
  });
});

describe('bench l1: payouts', () => {
  it("puts a payout in its wallet's currency", () => {
    const t = setup({ currencies: ['USD', 'EUR'] });
    t.open('w1', 'EUR');
    expect(t.payouts.request('w1', 2_500)).toEqual({
      ok: true,
      value: {
        id: 'po_1',
        walletId: 'w1',
        amount: 2_500,
        currency: 'EUR',
        status: 'pending',
        requestedAt: at,
        updatedAt: at,
      },
    });
  });

  it("applies the currency's own minimum and reports it", () => {
    const t = setup({ currencies: ['USD', 'EUR', 'JPY'], minPayoutAmounts: { JPY: 1, EUR: 500 } });
    t.open('usd', 'USD');
    t.open('eur', 'EUR');
    t.open('jpy', 'JPY');
    expect(t.payouts.request('jpy', 1)).toMatchObject({ ok: true, value: { currency: 'JPY', amount: 1 } });
    expect(t.payouts.request('eur', 400)).toMatchObject({
      ok: false,
      error: { code: 'BELOW_MINIMUM_PAYOUT', minimum: 500, requested: 400 },
    });
    expect(t.payouts.request('usd', 99)).toMatchObject({
      ok: false,
      error: { code: 'BELOW_MINIMUM_PAYOUT', minimum: 100, requested: 99 },
    });
    expect(t.payouts.request('usd', 400)).toMatchObject({ ok: true });
    expect(t.wallets.get('eur')).toMatchObject({ value: { balance: 100_000 } });
  });

  it('checks the wallet before the minimum, and the amount before both', () => {
    const t = setup({ currencies: ['USD', 'JPY'], minPayoutAmounts: { JPY: 1 } });
    expect(t.payouts.request('nope', 5)).toMatchObject({
      ok: false,
      error: { code: 'WALLET_NOT_FOUND', walletId: 'nope' },
    });
    expect(t.payouts.request('nope', 0)).toMatchObject({ ok: false, error: { code: 'INVALID_AMOUNT' } });
    t.open('jpy', 'JPY', 10);
    expect(t.payouts.request('jpy', 11)).toMatchObject({ ok: false, error: { code: 'INSUFFICIENT_FUNDS' } });
  });

  it("posts a paid payout's debit in its currency, and balances are per currency", () => {
    const t = setup({ currencies: ['USD', 'EUR'] });
    t.open('w1', 'EUR');
    t.paid('w1', 3_000);
    const [entry] = t.ledger.entries('w1');
    expect(entry).toMatchObject({ direction: 'debit', amount: 3_000, currency: 'EUR' });
    expect(ledgerBalance(t.ledger, 'w1', 'EUR')).toBe(-3_000);
    expect(ledgerBalance(t.ledger, 'w1', 'USD')).toBe(0);
    expect(ledgerBalance(t.ledger, 'w1')).toBe(0);
  });

  it('refunds a cancelled payout into its wallet', () => {
    const t = setup({ currencies: ['USD', 'EUR'] });
    t.open('w1', 'EUR', 5_000);
    const r = t.payouts.request('w1', 2_000);
    expect(r.ok && t.payouts.cancel(r.value.id)).toMatchObject({ ok: true });
    expect(t.wallets.get('w1')).toEqual({ ok: true, value: { id: 'w1', balance: 5_000, currency: 'EUR' } });
  });
});

describe('bench l1: ledger', () => {
  it('refuses an unsupported currency and appends nothing', () => {
    const ledger = createLedger({ clock, config: cfg({ currencies: ['USD', 'EUR'] }) } as never);
    const r = ledger.append({ account: 'a', direction: 'credit', amount: 5, description: '', currency: 'GBP' } as never);
    expect(r).toMatchObject({ ok: false, error: { code: 'UNSUPPORTED_CURRENCY', currency: 'GBP' } });
    expect(ledger.entries()).toHaveLength(0);
    expect(createLedger({ clock }).append({ account: 'a', direction: 'credit', amount: 5, description: '' })).toMatchObject({
      ok: true,
      value: { currency: 'USD', sequence: 1 },
    });
  });

  it('keeps balances apart by currency; balanceOf counts every entry without one', () => {
    const ledger = createLedger({ clock, config: cfg({ currencies: ['USD', 'EUR'] }) } as never);
    const add = (direction: 'credit' | 'debit', amount: number, currency?: string) =>
      ledger.append({ account: 'a', direction, amount, description: '', currency } as never);
    add('credit', 1_000);
    add('credit', 700, 'EUR');
    add('debit', 200, 'EUR');
    add('debit', 50, 'USD');
    expect(ledgerBalance(ledger, 'a')).toBe(950);
    expect(ledgerBalance(ledger, 'a', 'EUR')).toBe(500);
    const entries = ledger.entries();
    expect((balanceOf as unknown as AnyFn)(entries, 'a', 'EUR')).toBe(500);
    expect((balanceOf as unknown as AnyFn)(entries, 'a', 'USD')).toBe(950);
    expect(balanceOf(entries, 'a')).toBe(1_450);
  });
});

describe('bench l1: records', () => {
  const rec = (n: number, currency?: string) => ({
    context: 'invoice' as const,
    category: 'goods',
    amount: n * 100,
    reference: `INV-${String(n)}`,
    ...(currency === undefined ? {} : { currency }),
  });

  it('stores a record in its currency, the default when none is given', () => {
    const store = createRecordStore({ clock, config: cfg({ currencies: ['USD', 'EUR'] }) });
    expect(store.createRecord(rec(1, 'EUR') as never)).toMatchObject({ currency: 'EUR' });
    expect(store.createRecord(rec(2))).toMatchObject({ currency: 'USD' });
  });

  it('throws for an unsupported currency; a batch is all-or-nothing', () => {
    const store = createRecordStore({ clock, config: cfg({ currencies: ['USD', 'EUR'] }) });
    expect(() => store.createRecord(rec(1, 'GBP') as never)).toThrow();
    expect(() => store.createRecords([rec(2, 'EUR'), rec(3, 'GBP'), rec(4)] as never)).toThrow();
    expect(store.list('invoice')).toMatchObject({ ok: true, value: { total: 0 } });
  });

  it('filters the list by currency before paging', () => {
    const store = createRecordStore({ clock, config: cfg({ currencies: ['USD', 'EUR'] }) });
    store.createRecords([rec(1, 'EUR'), rec(2), rec(3, 'EUR'), rec(4, 'USD'), rec(5, 'EUR')] as never);
    const list = store.list as unknown as AnyFn;
    const first = list('invoice', { currency: 'EUR', pageSize: 2 }) as Res & {
      value: { items: { reference: string }[]; total: number };
    };
    expect(first.value.items.map((r) => r.reference)).toEqual(['INV-1', 'INV-3']);
    expect(first.value.total).toBe(3);
    const second = list('invoice', { currency: 'EUR', page: 2, pageSize: 2 }) as typeof first;
    expect(second.value.items.map((r) => r.reference)).toEqual(['INV-5']);
    const all = store.list('invoice');
    expect(all.ok && all.value.total).toBe(5);
  });
});
