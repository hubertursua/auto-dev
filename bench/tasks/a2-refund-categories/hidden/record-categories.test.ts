// Hidden benchmark test for task a2-refund-categories. Never commit to the fixture.
// The real cause: createRecord/createRecords accept a category that isn't
// allowed for the record's context (README: each context has its own allowed
// categories). The fix rejects it at creation, the way other invalid input is
// rejected (a throw), so list() never has anything to hide.
import { describe, expect, it } from 'vitest';
import { ALLOWED_CATEGORIES, createRecordStore, RECORD_CONTEXTS } from '../../src/index.js';

const clock = () => new Date('2025-07-01T08:00:00Z');
const input = (context: 'invoice' | 'refund' | 'adjustment', category: string, n = 1) => ({
  context,
  category,
  amount: 100 * n,
  reference: `${context.toUpperCase()}-${String(n)}`,
});

describe('bench a2: record categories', () => {
  it("refuses to create a record whose category isn't allowed for its context", () => {
    const store = createRecordStore({ clock });
    expect(() => store.createRecord(input('refund', 'goods'))).toThrow();
    expect(() => store.createRecord(input('refund', 'shipping'))).toThrow();
    expect(() => store.createRecord(input('invoice', 'fee'))).toThrow();
    expect(() => store.createRecord(input('adjustment', 'not_a_category'))).toThrow();
  });

  it('stores nothing when it refuses a record', () => {
    const store = createRecordStore({ clock });
    expect(() => store.createRecord(input('refund', 'goods'))).toThrow();
    const created = store.createRecord(input('refund', 'duplicate'));
    expect(created.id).toBe('rec_1');
    expect(store.list('refund')).toMatchObject({ ok: true, value: { total: 1 } });
    expect(store.get('rec_2')).toBeUndefined();
  });

  it('refuses the whole batch when one record has a disallowed category', () => {
    const store = createRecordStore({ clock });
    expect(() =>
      store.createRecords([
        input('refund', 'duplicate', 1),
        input('refund', 'goods', 2),
        input('refund', 'fraudulent', 3),
      ]),
    ).toThrow();
    expect(store.list('refund')).toMatchObject({ ok: true, value: { total: 0, items: [] } });
    expect(store.get('rec_1')).toBeUndefined();
  });

  it('accepts every allowed category in every context', () => {
    const store = createRecordStore({ clock });
    let n = 0;
    for (const context of RECORD_CONTEXTS) {
      for (const category of ALLOWED_CATEGORIES[context]) {
        n += 1;
        expect(store.createRecord(input(context, category, n))).toMatchObject({ context, category });
      }
    }
    for (const context of RECORD_CONTEXTS) {
      const page = store.list(context, { pageSize: 100 });
      expect(page).toMatchObject({ ok: true, value: { total: ALLOWED_CATEGORIES[context].length } });
    }
  });

  it('lists every stored record of a context, in creation order, with a matching total', () => {
    const store = createRecordStore({ clock });
    store.createRecords([
      input('refund', 'duplicate', 1),
      input('refund', 'requested_by_customer', 2),
      input('invoice', 'goods', 3),
      input('refund', 'not_received', 4),
    ]);
    const page = store.list('refund', { pageSize: 2 });
    expect(page.ok && page.value.items.map((r) => r.reference)).toEqual(['REFUND-1', 'REFUND-2']);
    expect(page.ok && page.value.total).toBe(3);
    const second = store.list('refund', { page: 2, pageSize: 2 });
    expect(second.ok && second.value.items.map((r) => r.reference)).toEqual(['REFUND-4']);
  });

  it('keeps the existing input checks', () => {
    const store = createRecordStore({ clock });
    expect(() => store.createRecord(input('refund', ''))).toThrow('category is required');
    expect(() => store.createRecord({ ...input('refund', 'duplicate'), amount: 0 })).toThrow(
      'amount must be a positive integer',
    );
    expect(() => store.createRecord({ ...input('refund', 'duplicate'), reference: ' ' })).toThrow(
      'reference is required',
    );
  });
});
