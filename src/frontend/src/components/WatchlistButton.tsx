/**
 * WatchlistButton
 *
 * A circular icon-button that toggles a book's watchlist membership.
 * Renders identically to the Details and BookTargetDropdown icon buttons
 * that appear in CardView / CompactView / ListView action clusters.
 *
 * States:
 *  - idle-unsaved  → outline bookmark icon, hover-action background
 *  - idle-saved    → filled amber bookmark, hover-action background
 *  - loading       → spinner (same size as icon)
 *  - error         → brief red flash, then reverts (handled by caller via toast)
 *
 * The button is self-contained: it calls addToWatchlist / removeFromWatchlist
 * directly and reports outcomes via onSaved / onRemoved / onError callbacks so
 * the parent can show a toast without coupling to the API layer.
 */

import { useState } from 'react';

import { addToWatchlist, removeFromWatchlist } from '../services/api';
import type { Book } from '../types';
import type { WatchlistEntry } from '../types/watchlist';
import { Tooltip } from './shared/Tooltip';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface WatchlistButtonProps {
  book: Book;
  /** Current watchlist entry for this book, or null if not saved. */
  entry: WatchlistEntry | null;
  /** Called with the new entry after a successful add (HTTP 201 or 200). */
  onSaved?: (entry: WatchlistEntry, created: boolean) => void;
  /** Called after a successful remove. */
  onRemoved?: (entryId: number) => void;
  /** Called when an API call fails; caller is responsible for showing a toast. */
  onError?: (err: unknown) => void;
  size?: 'sm' | 'md';
  className?: string;
}

// ---------------------------------------------------------------------------
// Icon helpers
// ---------------------------------------------------------------------------

const ICON_SIZE: Record<'sm' | 'md', string> = {
  sm: 'h-4 w-4',
  md: 'h-4 w-4 sm:h-5 sm:w-5',
};

/** Outline bookmark — shown when the book is NOT on the watchlist. */
function BookmarkOutlineIcon({ className }: { className: string }) {
  return (
    <svg
      className={className}
      fill="none"
      stroke="currentColor"
      viewBox="0 0 24 24"
      strokeWidth={1.5}
      aria-hidden="true"
    >
      <path
        strokeLinecap="round"
        strokeLinejoin="round"
        d="M17.593 3.322c1.1.128 1.907 1.077 1.907 2.185V21L12 17.25 4.5 21V5.507c0-1.108.806-2.057 1.907-2.185a48.507 48.507 0 0 1 11.186 0Z"
      />
    </svg>
  );
}

/** Filled amber bookmark — shown when the book IS on the watchlist. */
function BookmarkFilledIcon({ className }: { className: string }) {
  return (
    <svg
      className={className}
      fill="currentColor"
      viewBox="0 0 24 24"
      aria-hidden="true"
    >
      <path
        fillRule="evenodd"
        d="M6.32 2.577a49.255 49.255 0 0 1 11.36 0c1.497.174 2.57 1.46 2.57 2.93V21a.75.75 0 0 1-1.085.67L12 18.089l-7.165 3.583A.75.75 0 0 1 3.75 21V5.507c0-1.47 1.073-2.756 2.57-2.93Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function WatchlistButton({
  book,
  entry,
  onSaved,
  onRemoved,
  onError,
  size = 'md',
  className = '',
}: WatchlistButtonProps) {
  const [isLoading, setIsLoading] = useState(false);

  const isSaved = entry !== null && entry.status === 'saved';
  const iconClass = ICON_SIZE[size];
  const tooltipLabel = isSaved ? 'Remove from watchlist' : 'Add to watchlist';

  const handleClick = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isLoading) return;
    setIsLoading(true);

    try {
      if (isSaved && entry) {
        await removeFromWatchlist(entry.id);
        onRemoved?.(entry.id);
      } else {
        const result = await addToWatchlist({ book_data: book });
        onSaved?.(result.entry, result.created);
      }
    } catch (err) {
      onError?.(err);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Tooltip content={tooltipLabel} position="top">
      <button
        type="button"
        className={`hover-action flex items-center justify-center rounded-full p-1.5 transition-all duration-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-amber-500 sm:p-2 ${
          isSaved ? 'text-amber-500 dark:text-amber-400' : 'text-gray-600 dark:text-gray-200'
        } ${className}`.trim()}
        onClick={(e) => void handleClick(e)}
        disabled={isLoading}
        aria-label={tooltipLabel}
        aria-pressed={isSaved}
      >
        {isLoading ? (
          <div
            className={`${iconClass} animate-spin rounded-full border-2 border-current border-t-transparent`}
          />
        ) : isSaved ? (
          <BookmarkFilledIcon className={iconClass} />
        ) : (
          <BookmarkOutlineIcon className={iconClass} />
        )}
        <span className="sr-only">{tooltipLabel}</span>
      </button>
    </Tooltip>
  );
}
