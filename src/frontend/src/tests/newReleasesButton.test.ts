import { describe, it, expect } from 'vitest';

import { getNewReleasesBadgeState } from '../utils/newReleasesBadge';

describe('newReleasesBadge.getNewReleasesBadgeState', () => {
  it('returns null when feature is disabled', () => {
    expect(getNewReleasesBadgeState(false, 0)).toBe(null);
    expect(getNewReleasesBadgeState(false, 5)).toBe(null);
  });

  it('returns null when count is zero and feature is enabled', () => {
    expect(getNewReleasesBadgeState(true, 0)).toBe(null);
  });

  it('returns null when count is negative', () => {
    expect(getNewReleasesBadgeState(true, -1)).toBe(null);
  });

  it('returns badge state with numeric label for counts 1–99', () => {
    const badge = getNewReleasesBadgeState(true, 1);
    expect(badge).not.toBe(null);
    expect(badge?.label).toBe('1');
    expect(badge?.count).toBe(1);
  });

  it('returns badge state with label "99" at the cap boundary', () => {
    const badge = getNewReleasesBadgeState(true, 99);
    expect(badge?.label).toBe('99');
    expect(badge?.count).toBe(99);
  });

  it('returns "99+" label when count exceeds 99', () => {
    expect(getNewReleasesBadgeState(true, 100)?.label).toBe('99+');
    expect(getNewReleasesBadgeState(true, 999)?.label).toBe('99+');
  });

  it('preserves the raw count in the state object regardless of capping', () => {
    const badge = getNewReleasesBadgeState(true, 200);
    expect(badge?.count).toBe(200);
  });
});
