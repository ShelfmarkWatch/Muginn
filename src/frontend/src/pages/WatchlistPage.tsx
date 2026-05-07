/**
 * WatchlistPage
 *
 * Displays the user's saved watchlist entries. Each card shows:
 *   - Cover thumbnail, title, author, year
 *   - Status badge (saved / requested)
 *   - Personal note (if any)
 *   - Remove button  (soft-delete)
 *   - Request button (promote to download_requests — auth-only)
 *
 * State is self-contained: fetches all saved+requested entries on mount,
 * updates optimistically on remove/request actions.
 */

import { useCallback, useEffect, useState } from 'react';

import {
  listAuthorWatches,
  listWatchlistEntries,
  removeAuthorWatch,
  removeFromWatchlist,
  requestWatchlistEntry,
  updateAuthorWatch,
} from '../services/api';
import type { AuthorWatch, AutoAction } from '../types/authorWatch';
import type { WatchlistEntry } from '../types/watchlist';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface WatchlistPageProps {
  onShowToast: (message: string, type: 'success' | 'error' | 'info') => void;
  /** True when the app is in an auth mode that supports request workflow. */
  requestsEnabled?: boolean;
  /** Called with the new total count whenever entries are loaded or removed. */
  onCountChange?: (count: number) => void;
}

// ---------------------------------------------------------------------------
// Watched Authors — inline section shown above the book list
// ---------------------------------------------------------------------------

function AutoActionBadge({ action }: { action: AutoAction }) {
  if (action === 'request') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300">
        Auto-Request
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-700 dark:bg-amber-900/40 dark:text-amber-300">
      Auto-Watchlist
    </span>
  );
}

interface WatchedAuthorsSectionProps {
  onShowToast: (message: string, type: 'success' | 'error' | 'info') => void;
}

function WatchedAuthorsSection({ onShowToast }: WatchedAuthorsSectionProps) {
  const [watches, setWatches] = useState<AuthorWatch[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [togglingIds, setTogglingIds] = useState<Set<number>>(new Set());
  const [removingIds, setRemovingIds] = useState<Set<number>>(new Set());

  useEffect(() => {
    void (async () => {
      try {
        const { watches: fetched } = await listAuthorWatches();
        setWatches(
          fetched.sort(
            (a, b) => new Date(b.added_at).getTime() - new Date(a.added_at).getTime(),
          ),
        );
      } catch {
        // Non-fatal — section simply won't show
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  const handleToggle = useCallback(
    async (watch: AuthorWatch) => {
      const newEnabled = watch.enabled === 0;
      setTogglingIds((prev) => new Set(prev).add(watch.id));
      try {
        const updated = await updateAuthorWatch(watch.id, { enabled: newEnabled });
        setWatches((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
      } catch {
        onShowToast('Failed to update watch', 'error');
      } finally {
        setTogglingIds((prev) => {
          const next = new Set(prev);
          next.delete(watch.id);
          return next;
        });
      }
    },
    [onShowToast],
  );

  const handleRemove = useCallback(
    async (watch: AuthorWatch) => {
      setRemovingIds((prev) => new Set(prev).add(watch.id));
      try {
        await removeAuthorWatch(watch.id);
        setWatches((prev) => prev.filter((w) => w.id !== watch.id));
        onShowToast(`Stopped watching ${watch.author_name}`, 'info');
      } catch {
        onShowToast('Failed to remove watch', 'error');
      } finally {
        setRemovingIds((prev) => {
          const next = new Set(prev);
          next.delete(watch.id);
          return next;
        });
      }
    },
    [onShowToast],
  );

  // Don't render the section at all while loading or if there are no watches
  if (isLoading || watches.length === 0) return null;

  return (
    <section className="mb-8">
      <h2 className="mb-3 text-xs font-semibold tracking-widest uppercase opacity-50">
        Watched Authors ({watches.length})
      </h2>
      <div className="flex flex-col gap-2">
        {watches.map((watch) => {
          const isEnabled = watch.enabled === 1;
          const isToggling = togglingIds.has(watch.id);
          const isRemoving = removingIds.has(watch.id);
          return (
            <div
              key={watch.id}
              className="flex items-center gap-3 rounded-xl px-4 py-3"
              style={{
                background: 'var(--bg-soft)',
                opacity: isEnabled ? 1 : 0.6,
              }}
            >
              {/* Author name */}
              <span className="min-w-0 flex-1 truncate text-sm font-medium" title={watch.author_name}>
                {watch.author_name}
              </span>

              {/* Badges */}
              <div className="hidden shrink-0 items-center gap-1.5 sm:flex">
                <AutoActionBadge action={watch.auto_action} />
                {watch.last_scanned_at && (
                  <span className="text-xs opacity-40">
                    Scanned{' '}
                    {new Date(watch.last_scanned_at).toLocaleDateString(undefined, {
                      month: 'short',
                      day: 'numeric',
                    })}
                  </span>
                )}
              </div>

              {/* Enabled toggle */}
              <button
                type="button"
                role="switch"
                aria-checked={isEnabled}
                onClick={() => void handleToggle(watch)}
                disabled={isToggling}
                className={[
                  'relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border-2 border-transparent',
                  'transition-colors duration-200 focus:outline-none disabled:cursor-wait disabled:opacity-60',
                  isEnabled ? 'bg-amber-500' : 'bg-gray-300 dark:bg-gray-600',
                ].join(' ')}
                aria-label={isEnabled ? 'Pause watch' : 'Resume watch'}
              >
                <span
                  className={[
                    'pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-sm transition-transform duration-200',
                    isEnabled ? 'translate-x-4' : 'translate-x-0',
                  ].join(' ')}
                />
              </button>

              {/* Remove */}
              <button
                type="button"
                onClick={() => void handleRemove(watch)}
                disabled={isRemoving}
                className="hover-action flex shrink-0 items-center justify-center rounded-full p-1.5 text-gray-500 transition-all duration-200 hover:text-red-500 disabled:cursor-wait disabled:opacity-50 dark:text-gray-400 dark:hover:text-red-400"
                aria-label={`Remove watch for ${watch.author_name}`}
              >
                {isRemoving ? (
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
                ) : (
                  <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={1.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0" />
                  </svg>
                )}
              </button>
            </div>
          );
        })}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Status badge
// ---------------------------------------------------------------------------

function StatusBadge({ status }: { status: WatchlistEntry['status'] }) {
  if (status === 'requested') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-sky-100 px-2 py-0.5 text-[11px] font-semibold text-sky-700 dark:bg-sky-900/40 dark:text-sky-300">
        <svg className="h-2.5 w-2.5" fill="currentColor" viewBox="0 0 24 24">
          <path d="M12 4.5v15m7.5-7.5h-15" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        Requested
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-700 dark:bg-amber-900/40 dark:text-amber-300">
      <svg className="h-2.5 w-2.5" fill="currentColor" viewBox="0 0 24 24">
        <path
          fillRule="evenodd"
          d="M6.32 2.577a49.255 49.255 0 0 1 11.36 0c1.497.174 2.57 1.46 2.57 2.93V21a.75.75 0 0 1-1.085.67L12 18.089l-7.165 3.583A.75.75 0 0 1 3.75 21V5.507c0-1.47 1.073-2.756 2.57-2.93Z"
          clipRule="evenodd"
        />
      </svg>
      Saved
    </span>
  );
}

// ---------------------------------------------------------------------------
// Entry card thumbnail
// ---------------------------------------------------------------------------

function EntryThumbnail({ entry }: { entry: WatchlistEntry }) {
  const [imgError, setImgError] = useState(false);
  const [imgLoaded, setImgLoaded] = useState(false);
  const preview = entry.book_data?.preview;

  if (!preview || imgError) {
    return (
      <div
        className="flex h-full w-full items-center justify-center rounded-sm text-[10px] font-medium opacity-40"
        style={{ background: 'var(--border-muted)' }}
      >
        No Cover
      </div>
    );
  }

  return (
    <div className="relative h-full w-full overflow-hidden rounded-sm">
      {!imgLoaded && (
        <div className="absolute inset-0 animate-pulse bg-linear-to-r from-gray-200 via-gray-100 to-gray-200 dark:from-gray-700 dark:via-gray-600 dark:to-gray-700" />
      )}
      <img
        src={preview}
        alt={entry.book_data?.title || 'Book cover'}
        className="h-full w-full object-cover object-top"
        loading="lazy"
        style={{ opacity: imgLoaded ? 1 : 0, transition: 'opacity 0.2s ease-in-out' }}
        onLoad={() => setImgLoaded(true)}
        onError={() => setImgError(true)}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Single entry card
// ---------------------------------------------------------------------------

interface EntryCardProps {
  entry: WatchlistEntry;
  requestsEnabled: boolean;
  onRemove: (id: number) => Promise<void>;
  onRequest: (id: number) => Promise<void>;
}

function EntryCard({ entry, requestsEnabled, onRemove, onRequest }: EntryCardProps) {
  const [isRemoving, setIsRemoving] = useState(false);
  const [isRequesting, setIsRequesting] = useState(false);
  const book = entry.book_data;
  const isRequested = entry.status === 'requested';

  const handleRemove = async () => {
    setIsRemoving(true);
    try {
      await onRemove(entry.id);
    } finally {
      setIsRemoving(false);
    }
  };

  const handleRequest = async () => {
    setIsRequesting(true);
    try {
      await onRequest(entry.id);
    } finally {
      setIsRequesting(false);
    }
  };

  return (
    <article
      className="animate-pop-up flex h-[160px] w-full flex-row rounded-xl transition-shadow duration-300 sm:h-[180px]"
      style={{
        background: 'var(--bg-soft)',
        boxShadow: '0 2px 12px rgba(0,0,0,0.06)',
      }}
    >
      {/* Thumbnail */}
      <div className="relative h-full w-[105px] shrink-0 sm:w-[120px]">
        <div className="absolute inset-0 rounded-l-xl overflow-hidden">
          <EntryThumbnail entry={entry} />
        </div>
      </div>

      {/* Content */}
      <div className="flex min-w-0 flex-1 flex-col justify-between p-3 py-2.5">
        <div className="min-w-0 space-y-1">
          {/* Title + status */}
          <div className="flex items-start justify-between gap-2">
            <h3
              className="line-clamp-2 min-w-0 flex-1 text-sm leading-snug font-semibold sm:text-base"
              title={book?.title || 'Untitled'}
            >
              {book?.title || 'Untitled'}
            </h3>
            <div className="shrink-0">
              <StatusBadge status={entry.status} />
            </div>
          </div>

          {/* Author */}
          <p className="truncate text-xs opacity-70 sm:text-sm">
            {book?.author || 'Unknown author'}
          </p>

          {/* Metadata row */}
          <div className="flex flex-wrap gap-1.5 text-xs opacity-60">
            {book?.year && <span>{book.year}</span>}
            {book?.year && (book?.language || book?.format) && <span>•</span>}
            {book?.language && <span>{book.language}</span>}
            {book?.language && book?.format && <span>•</span>}
            {book?.format && <span className="uppercase">{book.format}</span>}
          </div>

          {/* Note */}
          {entry.note && (
            <p className="line-clamp-1 text-xs italic opacity-50" title={entry.note}>
              "{entry.note}"
            </p>
          )}
        </div>

        {/* Actions */}
        <div className="mt-auto flex items-center gap-1.5">
          {/* Request button — only when not yet requested and auth permits */}
          {requestsEnabled && !isRequested && (
            <button
              type="button"
              onClick={() => void handleRequest()}
              disabled={isRequesting}
              className="inline-flex items-center gap-1 rounded-sm bg-emerald-600 px-2.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-emerald-700 disabled:cursor-wait disabled:opacity-70"
            >
              {isRequesting ? (
                <div className="h-3 w-3 animate-spin rounded-full border-2 border-white border-t-transparent" />
              ) : (
                <svg className="h-3 w-3" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                </svg>
              )}
              Request
            </button>
          )}

          {/* Already requested indicator */}
          {isRequested && (
            <span className="inline-flex items-center gap-1 rounded-sm bg-sky-100 px-2.5 py-1.5 text-xs font-medium text-sky-700 dark:bg-sky-900/40 dark:text-sky-300">
              <svg className="h-3 w-3" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
              </svg>
              Requested
            </span>
          )}

          {/* Remove button */}
          <button
            type="button"
            onClick={() => void handleRemove()}
            disabled={isRemoving}
            className="hover-action ml-auto flex items-center justify-center rounded-full p-1.5 text-gray-500 transition-all duration-200 hover:text-red-500 disabled:cursor-wait disabled:opacity-50 dark:text-gray-400 dark:hover:text-red-400"
            aria-label="Remove from watchlist"
          >
            {isRemoving ? (
              <div className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
            ) : (
              <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={1.5}>
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0"
                />
              </svg>
            )}
          </button>
        </div>
      </div>
    </article>
  );
}

// ---------------------------------------------------------------------------
// Empty state
// ---------------------------------------------------------------------------

function EmptyState() {
  return (
    <div className="flex flex-col items-center gap-4 py-20 text-center opacity-60">
      <svg
        className="h-16 w-16 opacity-30"
        fill="none"
        stroke="currentColor"
        viewBox="0 0 24 24"
        strokeWidth={1}
      >
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          d="M17.593 3.322c1.1.128 1.907 1.077 1.907 2.185V21L12 17.25 4.5 21V5.507c0-1.108.806-2.057 1.907-2.185a48.507 48.507 0 0 1 11.186 0Z"
        />
      </svg>
      <div>
        <p className="text-base font-medium">Your watchlist is empty</p>
        <p className="mt-1 text-sm opacity-70">
          Bookmark books from search results to save them here.
        </p>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export function WatchlistPage({ onShowToast, requestsEnabled = false, onCountChange }: WatchlistPageProps) {
  const [entries, setEntries] = useState<WatchlistEntry[]>([]);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      try {
        const { entries: fetched } = await listWatchlistEntries(['saved', 'requested']);
        setEntries(fetched);
        onCountChange?.(fetched.length);
      } catch {
        onShowToast('Failed to load watchlist', 'error');
      } finally {
        setIsLoading(false);
      }
    })();
  }, [onShowToast, onCountChange]);

  const handleRemove = useCallback(
    async (entryId: number) => {
      try {
        await removeFromWatchlist(entryId);
        setEntries((prev) => {
          const next = prev.filter((e) => e.id !== entryId);
          onCountChange?.(next.length);
          return next;
        });
        onShowToast('Removed from watchlist', 'info');
      } catch {
        onShowToast('Failed to remove entry', 'error');
      }
    },
    [onShowToast, onCountChange],
  );

  const handleRequest = useCallback(
    async (entryId: number) => {
      try {
        const { entry } = await requestWatchlistEntry(entryId);
        setEntries((prev) => prev.map((e) => (e.id === entryId ? entry : e)));
        onShowToast('Request submitted', 'success');
      } catch (err) {
        const message = err instanceof Error ? err.message : 'Failed to submit request';
        onShowToast(message, 'error');
      }
    },
    [onShowToast],
  );

  const savedEntries = entries.filter((e) => e.status === 'saved');
  const requestedEntries = entries.filter((e) => e.status === 'requested');

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      {/* Page header */}
      <div className="mb-6 flex items-center gap-3">
        <svg
          className="h-6 w-6 text-amber-500"
          fill="currentColor"
          viewBox="0 0 24 24"
        >
          <path
            fillRule="evenodd"
            d="M6.32 2.577a49.255 49.255 0 0 1 11.36 0c1.497.174 2.57 1.46 2.57 2.93V21a.75.75 0 0 1-1.085.67L12 18.089l-7.165 3.583A.75.75 0 0 1 3.75 21V5.507c0-1.47 1.073-2.756 2.57-2.93Z"
            clipRule="evenodd"
          />
        </svg>
        <h1 className="text-xl font-semibold sm:text-2xl">Watchlist</h1>
        {!isLoading && entries.length > 0 && (
          <span
            className="ml-auto rounded-full px-2.5 py-0.5 text-xs font-medium"
            style={{ background: 'var(--hover-action)' }}
          >
            {entries.length} {entries.length === 1 ? 'book' : 'books'}
          </span>
        )}
      </div>

      {/* Watched Authors — self-contained section, hides itself when empty */}
      <WatchedAuthorsSection onShowToast={onShowToast} />

      {/* Loading skeleton */}
      {isLoading && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <div
              // eslint-disable-next-line react/no-array-index-key
              key={i}
              className="h-[160px] animate-pulse rounded-xl sm:h-[180px]"
              style={{ background: 'var(--bg-soft)' }}
            />
          ))}
        </div>
      )}

      {/* Empty state */}
      {!isLoading && entries.length === 0 && <EmptyState />}

      {/* Saved section */}
      {!isLoading && savedEntries.length > 0 && (
        <section className="mb-8">
          <h2 className="mb-3 text-xs font-semibold tracking-widest uppercase opacity-50">
            Saved ({savedEntries.length})
          </h2>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {savedEntries.map((entry) => (
              <EntryCard
                key={entry.id}
                entry={entry}
                requestsEnabled={requestsEnabled}
                onRemove={handleRemove}
                onRequest={handleRequest}
              />
            ))}
          </div>
        </section>
      )}

      {/* Requested section */}
      {!isLoading && requestedEntries.length > 0 && (
        <section>
          <h2 className="mb-3 text-xs font-semibold tracking-widest uppercase opacity-50">
            Requested ({requestedEntries.length})
          </h2>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {requestedEntries.map((entry) => (
              <EntryCard
                key={entry.id}
                entry={entry}
                requestsEnabled={requestsEnabled}
                onRemove={handleRemove}
                onRequest={handleRequest}
              />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
