// ---------------------------------------------------------------------------
// Author Watch — pure utility helpers (no React, no DOM)
// ---------------------------------------------------------------------------

/**
 * Returns the badge label + raw count for the AuthorWatchButton, or null when
 * there are no active watches to display (count <= 0).
 */
export function getAuthorWatchBadgeState(
  count: number,
): { label: string; count: number } | null {
  if (count <= 0) return null;
  return { label: count > 99 ? '99+' : String(count), count };
}
