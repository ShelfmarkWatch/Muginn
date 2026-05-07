/**
 * newReleasesBadge
 *
 * Pure utility functions for deriving the New Releases header button state.
 * Extracted for testability (no DOM / React dependency).
 */

export interface NewReleasesBadgeState {
  /** Display label for the badge (capped at "99+"). */
  label: string;
  /** The raw count passed in (before capping). */
  count: number;
}

/**
 * Returns the badge state when there are unread new-release candidates, or
 * `null` when the feature is disabled or the count is zero.
 *
 * @param enabled  - Whether the scanner feature is enabled in settings.
 * @param count    - Number of unread (new-status) candidates.
 */
export function getNewReleasesBadgeState(
  enabled: boolean,
  count: number,
): NewReleasesBadgeState | null {
  if (!enabled || count <= 0) return null;
  return {
    label: count > 99 ? '99+' : String(count),
    count,
  };
}
