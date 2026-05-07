/**
 * NewReleasesButton
 *
 * Header navigation button for the New Releases feature.
 * Three render states (matching spec):
 *
 *   1. Feature disabled (enabled=false)  → renders nothing
 *   2. Enabled, unreadCount === 0        → subdued button, no badge,
 *                                          subtitle "No new releases right now"
 *   3. Enabled, unreadCount >= 1         → active button, amber badge (99+ cap)
 *
 * Styled identically to the Watchlist button so it looks native in the Header.
 */

import { getNewReleasesBadgeState } from '../utils/newReleasesBadge';

interface NewReleasesButtonProps {
  /** Whether the scanner feature is enabled in settings. */
  enabled: boolean;
  /** Number of unread (new-status) candidates. */
  unreadCount: number;
  /** Called when the button is clicked. */
  onClick: () => void;
}

// Sparkles icon — matches the settings tab icon for visual consistency.
function SparklesIcon({ filled }: { filled: boolean }) {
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
        d="M9.813 15.904 9 18.75l-.813-2.846a4.5 4.5 0 0 0-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 0 0 3.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 0 0 3.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 0 0-3.09 3.09ZM18.259 8.715 18 9.75l-.259-1.035a3.375 3.375 0 0 0-2.455-2.456L14.25 6l1.036-.259a3.375 3.375 0 0 0 2.455-2.456L18 2.25l.259 1.035a3.375 3.375 0 0 0 2.456 2.456L21.75 6l-1.035.259a3.375 3.375 0 0 0-2.456 2.456ZM16.894 20.567 16.5 21.75l-.394-1.183a2.25 2.25 0 0 0-1.423-1.423L13.5 18.75l1.183-.394a2.25 2.25 0 0 0 1.423-1.423l.394-1.183.394 1.183a2.25 2.25 0 0 0 1.423 1.423l1.183.394-1.183.394a2.25 2.25 0 0 0-1.423 1.423Z"
      />
    </svg>
  );
}

export function NewReleasesButton({ enabled, unreadCount, onClick }: NewReleasesButtonProps) {
  // State 1: feature disabled — render nothing
  if (!enabled) return null;

  const badge = getNewReleasesBadgeState(enabled, unreadCount);
  const hasUnread = badge !== null;
  const badgeLabel = badge?.label ?? '0';

  return (
    <button
      type="button"
      onClick={onClick}
      className="hover-action relative flex items-center gap-2 rounded-full px-3 py-2 text-gray-900 transition-all duration-200 dark:text-gray-100"
      aria-label={hasUnread ? `New Releases — ${unreadCount} unread` : 'New Releases'}
      title={hasUnread ? 'New Releases' : 'New Releases — No new releases right now'}
    >
      <div className="relative">
        <SparklesIcon filled={hasUnread} />
        {/* State 3: badge */}
        {hasUnread && (
          <span className="absolute -top-1 -right-1 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-amber-500 text-[0.55rem] font-bold text-white">
            {badgeLabel}
          </span>
        )}
      </div>

      {/* State 2 vs 3 label */}
      <span className={`hidden text-sm font-medium sm:inline${!hasUnread ? ' opacity-50' : ''}`}>
        New Releases
      </span>
    </button>
  );
}
