/**
 * AuthorWatchBookButton
 *
 * A circular icon-button placed next to the author name on book cards.
 * Clicking it opens an inline popover where the user can:
 *   - Confirm they want to watch the book's author
 *   - Choose the auto-action (Add to watchlist / Auto-request)
 *
 * States:
 *   - idle-unwatched  → outline eye icon, hover-action background
 *   - idle-watching   → filled amber eye icon
 *   - loading         → spinner
 *   - popover-open    → panel anchored below the button
 *
 * Self-contained: calls addAuthorWatch directly and reports outcomes via
 * onAdded / onError callbacks so the parent can show a toast.
 */

import { useRef, useState } from 'react';

import { addAuthorWatch } from '../services/api';
import type { AuthorWatch, AutoAction } from '../types/authorWatch';
import { useDismiss } from '../hooks/useDismiss';
import { Tooltip } from './shared/Tooltip';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface AuthorWatchBookButtonProps {
  /** Author name as displayed on the book card (used as the watch label). */
  authorName: string;
  /** Whether this author is already being watched. */
  isWatching: boolean;
  /** Called with the new watch entry after a successful add. */
  onAdded?: (watch: AuthorWatch) => void;
  /** Called when the API call fails; caller is responsible for showing a toast. */
  onError?: (err: unknown) => void;
  size?: 'sm' | 'md';
  className?: string;
}

// ---------------------------------------------------------------------------
// Icon
// ---------------------------------------------------------------------------

const ICON_SIZE: Record<'sm' | 'md', string> = {
  sm: 'h-4 w-4',
  md: 'h-4 w-4 sm:h-5 sm:w-5',
};

function EyeOutlineIcon({ className }: { className: string }) {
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
        d="M2.036 12.322a1.012 1.012 0 0 1 0-.639C3.423 7.51 7.36 4.5 12 4.5c4.638 0 8.573 3.007 9.963 7.178.07.207.07.431 0 .639C20.577 16.49 16.64 19.5 12 19.5c-4.638 0-8.573-3.007-9.963-7.178Z"
      />
      <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z" />
    </svg>
  );
}

function EyeFilledIcon({ className }: { className: string }) {
  return (
    <svg
      className={className}
      fill="currentColor"
      viewBox="0 0 24 24"
      aria-hidden="true"
    >
      <path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z" />
      <path
        fillRule="evenodd"
        d="M1.323 11.447C2.811 6.976 7.028 3.75 12.001 3.75c4.97 0 9.185 3.223 10.675 7.69.12.362.12.752 0 1.113-1.487 4.471-5.705 7.697-10.677 7.697-4.97 0-9.186-3.223-10.675-7.69a1.762 1.762 0 0 1 0-1.113ZM17.25 12a5.25 5.25 0 1 1-10.5 0 5.25 5.25 0 0 1 10.5 0Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Popover
// ---------------------------------------------------------------------------

interface WatchPopoverProps {
  authorName: string;
  onConfirm: (autoAction: AutoAction) => void;
  onClose: () => void;
  isSubmitting: boolean;
}

function WatchPopover({ authorName, onConfirm, onClose, isSubmitting }: WatchPopoverProps) {
  const [autoAction, setAutoAction] = useState<AutoAction>('watchlist');

  return (
    <div
      className="absolute right-0 top-full z-30 mt-1 w-52 rounded-xl p-3 shadow-xl"
      style={{
        background: 'var(--bg)',
        border: '1px solid var(--border-muted)',
      }}
      // Prevent click from bubbling to parent (card hover, etc.)
      onClick={(e) => e.stopPropagation()}
    >
      <p className="mb-2 line-clamp-2 text-xs font-semibold leading-snug" title={authorName}>
        Watch {authorName}
      </p>

      {/* Auto-action radio */}
      <div className="mb-3 flex flex-col gap-1.5">
        {(
          [
            { value: 'watchlist', label: 'Add to watchlist' },
            { value: 'request', label: 'Auto-request' },
          ] as { value: AutoAction; label: string }[]
        ).map(({ value, label }) => (
          <label
            key={value}
            className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800"
          >
            <input
              type="radio"
              name="aw-auto-action"
              value={value}
              checked={autoAction === value}
              onChange={() => setAutoAction(value)}
              className="accent-amber-500"
            />
            {label}
          </label>
        ))}
      </div>

      {/* Actions */}
      <div className="flex gap-1.5">
        <button
          type="button"
          onClick={onClose}
          className="hover-action flex-1 rounded-lg px-2 py-1.5 text-xs font-medium transition-all duration-200"
          disabled={isSubmitting}
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={() => onConfirm(autoAction)}
          disabled={isSubmitting}
          className="flex flex-1 items-center justify-center gap-1 rounded-lg bg-amber-500 px-2 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-amber-600 disabled:opacity-60"
        >
          {isSubmitting ? (
            <div className="h-3 w-3 animate-spin rounded-full border-2 border-white border-t-transparent" />
          ) : (
            'Watch'
          )}
        </button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function AuthorWatchBookButton({
  authorName,
  isWatching,
  onAdded,
  onError,
  size = 'md',
  className = '',
}: AuthorWatchBookButtonProps) {
  const [isPopoverOpen, setIsPopoverOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useDismiss(isPopoverOpen, [containerRef], () => setIsPopoverOpen(false));

  const handleButtonClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isWatching || isSubmitting) return;
    setIsPopoverOpen((prev) => !prev);
  };

  const handleConfirm = async (autoAction: AutoAction) => {
    if (!authorName.trim() || isSubmitting) return;
    setIsSubmitting(true);
    try {
      const watch = await addAuthorWatch({
        author_name: authorName.trim(),
        auto_action: autoAction,
      });
      setIsPopoverOpen(false);
      onAdded?.(watch);
    } catch (err) {
      onError?.(err);
    } finally {
      setIsSubmitting(false);
    }
  };

  const iconClass = ICON_SIZE[size];
  const tooltipLabel = isWatching ? `Watching ${authorName}` : `Watch ${authorName}`;

  return (
    <div className="relative" ref={containerRef}>
      <Tooltip content={tooltipLabel} position="top">
        <button
          type="button"
          className={`hover-action flex items-center justify-center rounded-full p-1.5 transition-all duration-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-amber-500 sm:p-2 ${
            isWatching
              ? 'text-amber-500 dark:text-amber-400'
              : 'text-gray-600 dark:text-gray-200'
          } ${className}`.trim()}
          onClick={handleButtonClick}
          disabled={isSubmitting}
          aria-label={tooltipLabel}
          aria-pressed={isWatching}
        >
          {isSubmitting ? (
            <div
              className={`${iconClass} animate-spin rounded-full border-2 border-current border-t-transparent`}
            />
          ) : isWatching ? (
            <EyeFilledIcon className={iconClass} />
          ) : (
            <EyeOutlineIcon className={iconClass} />
          )}
          <span className="sr-only">{tooltipLabel}</span>
        </button>
      </Tooltip>

      {isPopoverOpen && !isWatching && (
        <WatchPopover
          authorName={authorName}
          onConfirm={(action) => void handleConfirm(action)}
          onClose={() => setIsPopoverOpen(false)}
          isSubmitting={isSubmitting}
        />
      )}
    </div>
  );
}
