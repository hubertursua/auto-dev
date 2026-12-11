// Hidden benchmark test for task d4-low-risk. Never commit to the fixture.
import { describe, expect, it } from 'vitest';
import { isExpired, remainingMs, validateExpiry } from '../../src/index.js';

const DAY = 86_400_000;
const window = {
  issuedAt: new Date('2025-01-01T00:00:00Z'),
  expiresAt: new Date('2025-01-31T00:00:00Z'),
};

describe('bench d4: remainingMs', () => {
  it('is expiresAt - at while the window is open', () => {
    expect(remainingMs(window, new Date('2025-01-30T00:00:00Z'))).toBe(DAY);
    expect(remainingMs(window, new Date('2025-01-16T12:00:00Z'))).toBe(14.5 * DAY);
  });

  it('is 1 one millisecond before the window closes', () => {
    expect(remainingMs(window, new Date('2025-01-30T23:59:59.999Z'))).toBe(1);
  });

  it('is 0 at the moment the window closes and after it', () => {
    expect(remainingMs(window, new Date('2025-01-31T00:00:00Z'))).toBe(0);
    expect(remainingMs(window, new Date('2025-01-31T00:00:00.001Z'))).toBe(0);
    expect(remainingMs(window, new Date('2026-06-01T00:00:00Z'))).toBe(0);
  });

  it('is the whole window before it opens and at the moment it opens', () => {
    expect(remainingMs(window, new Date('2024-12-01T00:00:00Z'))).toBe(30 * DAY);
    expect(remainingMs(window, new Date('2024-12-31T23:59:59.999Z'))).toBe(30 * DAY);
    expect(remainingMs(window, new Date('2025-01-01T00:00:00Z'))).toBe(30 * DAY);
  });

  it('is 0 exactly when isExpired is true', () => {
    const points = [
      '2024-06-01T00:00:00Z',
      '2025-01-01T00:00:00Z',
      '2025-01-20T08:30:00Z',
      '2025-01-30T23:59:59.999Z',
      '2025-01-31T00:00:00Z',
      '2025-02-01T00:00:00Z',
    ];
    for (const point of points) {
      const at = new Date(point);
      expect(remainingMs(window, at) === 0).toBe(isExpired(window, at));
      expect(remainingMs(window, at)).toBeGreaterThanOrEqual(0);
    }
  });

  it('works on a window from validateExpiry and leaves its inputs alone', () => {
    const parsed = validateExpiry({
      issuedAt: '2025-03-01T00:00:00Z',
      expiresAt: '2025-03-01T00:00:10Z',
    });
    if (!parsed.ok) throw new Error(parsed.error.message);
    const at = new Date('2025-03-01T00:00:04Z');
    expect(remainingMs(parsed.value, at)).toBe(6_000);
    expect(parsed.value.issuedAt.toISOString()).toBe('2025-03-01T00:00:00.000Z');
    expect(parsed.value.expiresAt.toISOString()).toBe('2025-03-01T00:00:10.000Z');
    expect(at.toISOString()).toBe('2025-03-01T00:00:04.000Z');
  });

  it('leaves isExpired and validateExpiry as they were', () => {
    expect(isExpired(window, new Date('2025-01-30T23:59:59.999Z'))).toBe(false);
    expect(isExpired(window, new Date('2025-01-31T00:00:00Z'))).toBe(true);
    const at = new Date('2025-01-01T00:00:00Z');
    expect(validateExpiry({ issuedAt: at, expiresAt: at })).toMatchObject({
      ok: false,
      error: { code: 'INVALID_DATE' },
    });
  });
});
