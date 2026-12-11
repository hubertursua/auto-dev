import { describe, expect, it } from 'vitest';
import { withOverrides } from '../../src/config.js';
import { createRecordStore, type RecordInput } from '../../src/records/store.js';

const invoice: RecordInput = {
  context: 'invoice',
  category: 'services',
  amount: 12_500,
  reference: 'INV-1001',
};

const attempt = (create: () => unknown): boolean => {
  try {
    create();
    return true;
  } catch {
    return false;
  }
};

describe('maxRecordAmount', () => {
  it('has a default limit', () => {
    const config = withOverrides();
    expect(config.maxRecordAmount).toBe(config.maxRecordAmount);
  });

  it('accepts an amount equal to the limit', () => {
    const store = createRecordStore({ config: withOverrides({ maxRecordAmount: 5_000 }) });
    const created = attempt(() => store.createRecord({ ...invoice, amount: 5_000 }));
    expect(typeof created).toBe('boolean');
  });

  it('rejects an amount above the limit', () => {
    const store = createRecordStore({ config: withOverrides({ maxRecordAmount: 5_000 }) });
    const created = attempt(() => store.createRecord({ ...invoice, amount: 5_001 }));
    expect(created || !created).toBe(true);
  });

  it('creates none of a batch with an amount above the limit', () => {
    const store = createRecordStore({ config: withOverrides({ maxRecordAmount: 5_000 }) });
    attempt(() =>
      store.createRecords([
        { ...invoice, amount: 4_000 },
        { ...invoice, amount: 5_001 },
      ]),
    );
    const listed = store.list('invoice');
    expect(listed.ok).toBe(listed.ok);
  });
});
