/**
 * AuthorWatchButton
 *
 * Header navigation button for the Author Watch feature.
 * Renders identically to NewReleasesButton — same styling, same badge pattern.
 *
 *   count === 0  → button visible, no badge (always rendered when wired)
 *   count >= 1   → button + amber count badge (99+ cap)
 */

import { getAuthorWatchBadgeState } from '../utils/authorWatchHelpers';

interface AuthorWatchButtonProps {
  /** Total number of enabled watches (drives the header badge). */
  count: number;
  /** Called when the button is clicked. */
  onClick: () => void;
}

// Eye icon — visually communicates "watching authors"
function EyeIcon({ filled }: { filled: boolean }) {
  return (
    <svg
      className="h-5 w-5"
      fill={filled ? 'currentColor' : 'none'}
      stroke="currentColor"
      viewBox="0 0 24 24"
      strokeWidth="1.5"
      aria-hidden="true"
    >
      <path
        strokeLinecap="round"
        strokeLinejoin="round"
        d="M2.036 12.322a1.012 1.012 0 0 1 0-.639C3.423 7.51 7.36 4.5 12 4.5c4.638 0 8.573 3.007 9.963 7.178.07.207.07.431 0 .639C20.577 16.49 16.64 19.5 12 19.5c-4.638 0-8.573-3.007-9.963-7.178Z"
      />
      <path
        strokeLinecap="round"
        strokeLinejoin="round"
        d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"
      />
    </svg>
  );
}

export function AuthorWatchButton({ count, onClick }: AuthorWatchButtonProps) {
  const badge = getAuthorWatchBadgeState(count);
  const hasBadge = badge !== null;

  return (
    <button
      type="button"
      onClick={onClick}
      className="hover-action relative flex items-center gap-2 rounded-full px-3 py-2 text-gray-900 transition-all duration-200 dark:text-gray-100"
      aria-label={hasBadge ? `Author Watch — ${count} active` : 'Author Watch'}
      title="Author Watch"
    >
      <div className="relative">
        <EyeIcon filled={hasBadge} />
        {/* Badge — only when count > 0 */}
        {hasBadge && (
          <span className="absolute -top-1 -right-1 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-amber-500 text-[0.55rem] font-bold text-white">
            {badge.label}
          </span>
        )}
      </div>

      <span className={`hidden text-sm font-medium sm:inline${!hasBadge ? ' opacity-50' : ''}`}>
        Author Watch
      </span>
    </button>
  );
}
