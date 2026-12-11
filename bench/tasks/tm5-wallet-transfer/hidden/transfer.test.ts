// Hidden benchmark test for task tm5-wallet-transfer. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import { createWalletStore } from '../../src/index.js';

type Transfer = (
  fromId: string,
  toId: string,
  amount: number,
) => { ok: boolean; value?: unknown; error?: Record<string, unknown> };

function setup() {
  const wallets = createWalletStore();
  wallets.open('a');
  wallets.open('b');
  wallets.deposit('a', 1_000);
  wallets.deposit('b', 50);
  const transfer = (wallets as unknown as { transfer: Transfer }).transfer.bind(wallets);
  const balance = (id: string): number | undefined => {
    const w = wallets.get(id);
    return w.ok ? w.value.balance : undefined;
  };
  return { wallets, transfer, balance };
}

describe('bench tm5: WalletStore.transfer', () => {
  it('moves the amount and returns both wallets', () => {
    const { transfer, balance } = setup();
    expect(transfer('a', 'b', 300)).toEqual({
      ok: true,
      value: { from: { id: 'a', balance: 700 }, to: { id: 'b', balance: 350 } },
    });
    expect(balance('a')).toBe(700);
    expect(balance('b')).toBe(350);
    expect(transfer('b', 'a', 350)).toMatchObject({ ok: true, value: { from: { balance: 0 } } });
    expect(balance('a')).toBe(1_050);
  });

  it('allows the whole balance and refuses one unit more', () => {
    const { transfer, balance } = setup();
    expect(transfer('a', 'b', 1_001)).toEqual({
      ok: false,
      error: expect.objectContaining({ code: 'INSUFFICIENT_FUNDS', available: 1_000, requested: 1_001 }),
    });
    expect(balance('a')).toBe(1_000);
    expect(balance('b')).toBe(50);
    expect(transfer('a', 'b', 1_000)).toMatchObject({ ok: true });
    expect(balance('a')).toBe(0);
    expect(balance('b')).toBe(1_050);
  });

  it('rejects invalid amounts first, changing nothing', () => {
    const { transfer, balance } = setup();
    for (const amount of [0, -5, 1.5, Number.NaN]) {
      expect(transfer('a', 'b', amount)).toMatchObject({ ok: false, error: { code: 'INVALID_AMOUNT' } });
      expect(transfer('x', 'x', amount)).toMatchObject({ ok: false, error: { code: 'INVALID_AMOUNT' } });
    }
    expect(balance('a')).toBe(1_000);
  });

  it('rejects a transfer to the same wallet', () => {
    const { transfer, balance } = setup();
    const result = transfer('a', 'a', 10);
    expect(result).toMatchObject({ ok: false, error: { code: 'SAME_WALLET', walletId: 'a' } });
    expect(String(result.error?.message ?? '').length).toBeGreaterThan(0);
    expect(transfer('ghost', 'ghost', 10)).toMatchObject({ ok: false, error: { code: 'SAME_WALLET' } });
    expect(balance('a')).toBe(1_000);
  });

  it('reports the missing wallet, fromId first', () => {
    const { transfer, balance } = setup();
    expect(transfer('ghost', 'b', 10)).toMatchObject({
      ok: false,
      error: { code: 'WALLET_NOT_FOUND', walletId: 'ghost' },
    });
    expect(transfer('a', 'ghost', 10)).toMatchObject({
      ok: false,
      error: { code: 'WALLET_NOT_FOUND', walletId: 'ghost' },
    });
    expect(transfer('ghost1', 'ghost2', 10)).toMatchObject({
      ok: false,
      error: { code: 'WALLET_NOT_FOUND', walletId: 'ghost1' },
    });
    expect(transfer('a', 'ghost', 5_000)).toMatchObject({ error: { code: 'WALLET_NOT_FOUND' } });
    expect(balance('a')).toBe(1_000);
  });

  it('leaves deposit and withdraw as they were', () => {
    const { wallets } = setup();
    expect(wallets.withdraw('a', 1_001)).toEqual({
      ok: false,
      error: {
        code: 'INSUFFICIENT_FUNDS',
        message: 'wallet a has 1000 available, 1001 requested',
        available: 1_000,
        requested: 1_001,
      },
    });
    expect(wallets.deposit('a', 1)).toEqual({ ok: true, value: { id: 'a', balance: 1_001 } });
  });
});
