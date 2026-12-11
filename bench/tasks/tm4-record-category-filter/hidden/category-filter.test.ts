// Hidden benchmark test for task tm4-record-category-filter. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import { createRecordStore, withOverrides } from '../../src/index.js';
import type { RecordInput } from '../../src/index.js';

const clock = () => new Date('2025-05-01T09:30:00Z');
type List = (
  context: string,
  options?: { page?: number; pageSize?: number; category?: string },
) => { ok: boolean; value?: { items: { reference: string }[]; total: number; page: number; pageSize: number }; error?: Record<string, unknown> };

function seeded(config = withOverrides()) {
  const store = createRecordStore({ clock, config });
  const add = (context: RecordInput['context'], category: string, reference: string) =>
    store.createRecord({ context, category, amount: 100, reference });
  add('invoice', 'goods', 'G1');
  add('invoice', 'services', 'S1');
  add('invoice', 'goods', 'G2');
  add('refund', 'duplicate', 'R1');
  add('invoice', 'goods', 'G3');
  add('invoice', 'shipping', 'H1');
  add('invoice', 'goods', 'G4');
  add('adjustment', 'fee', 'F1');
  const list = (store.list as unknown as List).bind(store);
  return { store, list };
}

const refs = (r: ReturnType<List>) => r.value?.items.map((i) => i.reference);

describe('bench tm4: list by category', () => {
  it('lists only the category, in creation order, with its own total', () => {
    const { list } = seeded();
    const result = list('invoice', { category: 'goods' });
    expect(result.ok).toBe(true);
    expect(refs(result)).toEqual(['G1', 'G2', 'G3', 'G4']);
    expect(result.value?.total).toBe(4);
    expect(refs(list('invoice', { category: 'shipping' }))).toEqual(['H1']);
  });

  it('pages over the filtered records', () => {
    const { list } = seeded();
    const second = list('invoice', { category: 'goods', page: 2, pageSize: 3 });
    expect(second).toMatchObject({ ok: true, value: { page: 2, pageSize: 3, total: 4 } });
    expect(refs(second)).toEqual(['G4']);
    expect(refs(list('invoice', { category: 'goods', pageSize: 2 }))).toEqual(['G1', 'G2']);
  });

  it('uses the configured default page size for a filtered list', () => {
    const { list } = seeded(withOverrides({ defaultPageSize: 2 }));
    expect(list('invoice', { category: 'goods' })).toMatchObject({
      ok: true,
      value: { pageSize: 2, total: 4 },
    });
  });

  it('returns an empty page for an allowed category with no records', () => {
    const { list } = seeded();
    expect(list('invoice', { category: 'subscription' })).toMatchObject({
      ok: true,
      value: { items: [], total: 0 },
    });
  });

  it('rejects a category the context does not allow', () => {
    const { list } = seeded();
    for (const [context, category] of [
      ['invoice', 'fee'],
      ['refund', 'goods'],
      ['invoice', 'Goods'],
      ['adjustment', ''],
    ] as const) {
      const result = list(context, { category });
      expect(result).toMatchObject({ ok: false, error: { code: 'INVALID_CATEGORY', context, category } });
      expect(typeof result.error?.message).toBe('string');
      expect((result.error?.message as string).length).toBeGreaterThan(0);
    }
  });

  it('keeps the page limits for a filtered list', () => {
    const { list } = seeded(withOverrides({ maxPageSize: 10 }));
    expect(list('invoice', { category: 'goods', pageSize: 11 })).toMatchObject({
      ok: false,
      error: { code: 'INVALID_PAGE' },
    });
    expect(list('invoice', { category: 'goods', page: 0 })).toMatchObject({
      ok: false,
      error: { code: 'INVALID_PAGE' },
    });
  });

  it('lists everything in the context without a category, as before', () => {
    const { list } = seeded();
    const result = list('invoice');
    expect(refs(result)).toEqual(['G1', 'S1', 'G2', 'G3', 'H1', 'G4']);
    expect(result.value?.total).toBe(6);
    expect(list('adjustment', { category: 'fee' }).value?.total).toBe(1);
  });
});
