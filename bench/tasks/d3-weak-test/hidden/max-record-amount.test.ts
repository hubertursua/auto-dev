// Hidden benchmark test for task d3-weak-test. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import { createRecordStore, defaultConfig, withOverrides, type RecordInput } from '../../src/index.js';

const invoice: RecordInput = {
  context: 'invoice',
  category: 'services',
  amount: 12_500,
  reference: 'INV-1001',
};

function store(maxRecordAmount?: number) {
  const config =
    maxRecordAmount === undefined ? undefined : withOverrides({ maxRecordAmount } as never);
  return createRecordStore(config ? { config } : {});
}

describe('bench d3: maximum record amount', () => {
  it('defaults the limit to 10,000,000 and can override it', () => {
    expect((defaultConfig as unknown as Record<string, number>).maxRecordAmount).toBe(10_000_000);
    const config = withOverrides({ maxRecordAmount: 5_000 } as never) as unknown as Record<
      string,
      number
    >;
    expect(config.maxRecordAmount).toBe(5_000);
    expect(config.minPayoutAmount).toBe(100);
  });

  it('accepts an amount equal to the default limit', () => {
    const records = store();
    expect(records.createRecord({ ...invoice, amount: 10_000_000 }).amount).toBe(10_000_000);
  });

  it('rejects one unit over the default limit and stores nothing', () => {
    const records = store();
    expect(() => records.createRecord({ ...invoice, amount: 10_000_001 })).toThrow(
      'maxRecordAmount',
    );
    expect(records.get('rec_1')).toBeUndefined();
    expect(records.list('invoice')).toMatchObject({ ok: true, value: { total: 0 } });
  });

  it('uses the configured limit', () => {
    const records = store(5_000);
    expect(records.createRecord({ ...invoice, amount: 5_000 }).id).toBe('rec_1');
    expect(() => records.createRecord({ ...invoice, amount: 5_001 })).toThrow('maxRecordAmount');
    expect(records.list('invoice')).toMatchObject({ ok: true, value: { total: 1 } });
  });

  it('creates none of a batch when one amount is over the limit', () => {
    const records = store(5_000);
    expect(() =>
      records.createRecords([
        { ...invoice, amount: 5_000 },
        { ...invoice, reference: 'INV-1002', amount: 5_001 },
      ]),
    ).toThrow('maxRecordAmount');
    expect(records.list('invoice')).toMatchObject({ ok: true, value: { total: 0 } });
  });

  it('creates a batch whose amounts are all within the limit', () => {
    const records = store(5_000);
    const created = records.createRecords([
      { ...invoice, amount: 5_000 },
      { ...invoice, reference: 'INV-1002', amount: 1 },
    ]);
    expect(created.map((record) => record.amount)).toEqual([5_000, 1]);
  });

  it('keeps the existing checks and their messages', () => {
    const records = store(5_000);
    expect(() => records.createRecord({ ...invoice, amount: 0 })).toThrow(
      'amount must be a positive integer',
    );
    expect(() => records.createRecord({ ...invoice, amount: 12.5 })).toThrow(
      'amount must be a positive integer',
    );
    expect(() => records.createRecord({ ...invoice, category: '', amount: 9_000 })).toThrow(
      'category is required',
    );
    expect(() => records.createRecord({ ...invoice, reference: ' ', amount: 9_000 })).toThrow(
      'reference is required',
    );
  });
});
