import { describe, it, expect } from 'vitest';

import { getAuthorWatchBadgeState } from '../utils/authorWatchHelpers';

// ---------------------------------------------------------------------------
// getAuthorWatchBadgeState
// ---------------------------------------------------------------------------

describe('getAuthorWatchBadgeState', () => {
  it('returns null when count is 0', () => {
    expect(getAuthorWatchBadgeState(0)).toBeNull();
  });

  it('returns null when count is negative', () => {
    expect(getAuthorWatchBadgeState(-1)).toBeNull();
    expect(getAuthorWatchBadgeState(-100)).toBeNull();
  });

  it('returns badge state with label "1" for count 1', () => {
    const badge = getAuthorWatchBadgeState(1);
    expect(badge).not.toBeNull();
    expect(badge?.label).toBe('1');
    expect(badge?.count).toBe(1);
  });

  it('returns badge state with numeric label for counts 2–99', () => {
    const badge = getAuthorWatchBadgeState(42);
    expect(badge?.label).toBe('42');
    expect(badge?.count).toBe(42);
  });

  it('returns "99" at the cap boundary (exactly 99)', () => {
    const badge = getAuthorWatchBadgeState(99);
    expect(badge?.label).toBe('99');
    expect(badge?.count).toBe(99);
  });

  it('returns "99+" when count is 100', () => {
    const badge = getAuthorWatchBadgeState(100);
    expect(badge?.label).toBe('99+');
    expect(badge?.count).toBe(100);
  });

  it('returns "99+" for counts well above 99', () => {
    expect(getAuthorWatchBadgeState(500)?.label).toBe('99+');
  });

  it('preserves the raw count regardless of the "99+" cap', () => {
    expect(getAuthorWatchBadgeState(200)?.count).toBe(200);
  });
});
