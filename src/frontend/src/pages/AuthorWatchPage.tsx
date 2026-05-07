/**
 * AuthorWatchPage
 *
 * Displays the user's author watches. Each card shows:
 *   - Author name
 *   - Auto-action badge (request / watchlist)
 *   - Content type badge (ebook / audiobook)
 *   - Last scanned timestamp
 *   - Enabled toggle
 *   - Scan-now button
 *   - Remove button
 *
 * Also provides an "Add author" form at the top of the page.
 *
 * State is managed by useAuthorWatch; this page owns its own loading/add state.
 */

import { useCallback, useState } from 'react';

import {
  addAuthorWatch,
  removeAuthorWatch,
  triggerAuthorWatchScan,
  updateAuthorWatch,
} from '../services/api';
import type { AuthorWatch, AutoAction } from '../types/authorWatch';
import { useAuthorWatch } from '../hooks/useAuthorWatch';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface AuthorWatchPageProps {
  onShowToast: (message: string, type: 'success' | 'error' | 'info') => void;
  /** Called with the new enabled-watch count whenever it changes. */
  onCountChange?: (count: number) => void;
}

// ---------------------------------------------------------------------------
// AutoAction badge
// ---------------------------------------------------------------------------

function AutoActionBadge({ action }: { action: AutoAction }) {
  if (action === 'request') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300">
        <svg className="h-2.5 w-2.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={2.5}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
        </svg>
        Auto-Request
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
      Auto-Watchlist
    </span>
  );
}

// ---------------------------------------------------------------------------
// Single watch card
// ---------------------------------------------------------------------------

interface WatchCardProps {
  watch: AuthorWatch;
  onRemove: (id: number) => Promise<void>;
  onToggle: (watch: AuthorWatch) => Promise<void>;
  onScan: (id: number) => Promise<void>;
}

function WatchCard({ watch, onRemove, onToggle, onScan }: WatchCardProps) {
  const [isRemoving, setIsRemoving] = useState(false);
  const [isTogglingEnabled, setIsTogglingEnabled] = useState(false);
  const [isScanning, setIsScanning] = useState(false);

  const handleRemove = async () => {
    setIsRemoving(true);
    try {
      await onRemove(watch.id);
    } finally {
      setIsRemoving(false);
    }
  };

  const handleToggle = async () => {
    setIsTogglingEnabled(true);
    try {
      await onToggle(watch);
    } finally {
      setIsTogglingEnabled(false);
    }
  };

  const handleScan = async () => {
    setIsScanning(true);
    try {
      await onScan(watch.id);
    } finally {
      setIsScanning(false);
    }
  };

  const isEnabled = watch.enabled === 1;

  return (
    <article
      className="animate-pop-up rounded-xl p-4 transition-shadow duration-300"
      style={{
        background: 'var(--bg-soft)',
        boxShadow: '0 2px 12px rgba(0,0,0,0.06)',
        opacity: isEnabled ? 1 : 0.6,
      }}
    >
      {/* Header row: author name + badges */}
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <h3
            className="truncate text-sm font-semibold sm:text-base"
            title={watch.author_name}
          >
            {watch.author_name}
          </h3>
          {/* Last scanned */}
          {watch.last_scanned_at ? (
            <p className="mt-0.5 text-xs opacity-50">
              Last scanned{' '}
              {new Date(watch.last_scanned_at).toLocaleDateString(undefined, {
                month: 'short',
                day: 'numeric',
                year: 'numeric',
              })}
            </p>
          ) : (
            <p className="mt-0.5 text-xs opacity-40">Never scanned</p>
          )}
        </div>

        {/* Badges */}
        <div className="flex shrink-0 flex-wrap gap-1.5">
          <AutoActionBadge action={watch.auto_action} />
          <span className="inline-flex items-center rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600 dark:bg-gray-800 dark:text-gray-300">
            {watch.content_type === 'ebook' ? 'eBook' : 'Audiobook'}
          </span>
        </div>
      </div>

      {/* Action row */}
      <div className="flex items-center gap-2">
        {/* Enabled toggle */}
        <button
          type="button"
          role="switch"
          aria-checked={isEnabled}
          onClick={() => void handleToggle()}
          disabled={isTogglingEnabled}
          className={[
            'relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border-2 border-transparent',
            'transition-colors duration-200 focus:outline-none disabled:cursor-wait disabled:opacity-60',
            isEnabled ? 'bg-amber-500' : 'bg-gray-300 dark:bg-gray-600',
          ].join(' ')}
          aria-label={isEnabled ? 'Disable watch' : 'Enable watch'}
        >
          <span
            className={[
              'pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow-sm transition-transform duration-200',
              isEnabled ? 'translate-x-4' : 'translate-x-0',
            ].join(' ')}
          />
        </button>
        <span className="text-xs opacity-60">{isEnabled ? 'Active' : 'Paused'}</span>

        {/* Spacer */}
        <div className="flex-1" />

        {/* Scan now */}
        <button
          type="button"
          onClick={() => void handleScan()}
          disabled={isScanning}
          className="hover-action inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium transition-all duration-200 disabled:cursor-wait disabled:opacity-60"
          title="Trigger a scan for this author now"
        >
          {isScanning ? (
            <div className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />
          ) : (
            <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0 3.181 3.183a8.25 8.25 0 0 0 13.803-3.7M4.031 9.865a8.25 8.25 0 0 1 13.803-3.7l3.181 3.182m0-4.991v4.99" />
            </svg>
          )}
          {isScanning ? 'Scanning…' : 'Scan now'}
        </button>

        {/* Remove */}
        <button
          type="button"
          onClick={() => void handleRemove()}
          disabled={isRemoving}
          className="hover-action flex items-center justify-center rounded-full p-1.5 text-gray-500 transition-all duration-200 hover:text-red-500 disabled:cursor-wait disabled:opacity-50 dark:text-gray-400 dark:hover:text-red-400"
          aria-label="Remove author watch"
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
    </article>
  );
}

// ---------------------------------------------------------------------------
// Add author form
// ---------------------------------------------------------------------------

interface AddAuthorFormProps {
  onAdd: (authorName: string, autoAction: AutoAction, contentType: 'ebook' | 'audiobook') => Promise<void>;
}

function AddAuthorForm({ onAdd }: AddAuthorFormProps) {
  const [authorName, setAuthorName] = useState('');
  const [autoAction, setAutoAction] = useState<AutoAction>('watchlist');
  const [contentType, setContentType] = useState<'ebook' | 'audiobook'>('ebook');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = authorName.trim();
    if (!trimmed) return;
    setIsSubmitting(true);
    try {
      await onAdd(trimmed, autoAction, contentType);
      setAuthorName('');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form
      onSubmit={(e) => void handleSubmit(e)}
      className="mb-6 rounded-xl p-4"
      style={{ background: 'var(--bg-soft)', boxShadow: '0 2px 12px rgba(0,0,0,0.06)' }}
    >
      <h2 className="mb-3 text-sm font-semibold opacity-70">Watch a new author</h2>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
        {/* Author name input */}
        <div className="flex-1">
          <label htmlFor="aw-author-name" className="mb-1 block text-xs font-medium opacity-60">
            Author name
          </label>
          <input
            id="aw-author-name"
            type="text"
            value={authorName}
            onChange={(e) => setAuthorName(e.target.value)}
            placeholder="e.g. Brandon Sanderson"
            className="w-full rounded-lg border border-gray-200 bg-transparent px-3 py-2 text-sm outline-none transition-colors focus:border-amber-400 dark:border-gray-700 dark:focus:border-amber-500"
            disabled={isSubmitting}
            required
          />
        </div>

        {/* Auto-action select */}
        <div>
          <label htmlFor="aw-auto-action" className="mb-1 block text-xs font-medium opacity-60">
            On new book
          </label>
          <select
            id="aw-auto-action"
            value={autoAction}
            onChange={(e) => setAutoAction(e.target.value as AutoAction)}
            className="rounded-lg border border-gray-200 bg-transparent px-3 py-2 text-sm outline-none transition-colors focus:border-amber-400 dark:border-gray-700 dark:focus:border-amber-500"
            disabled={isSubmitting}
          >
            <option value="watchlist">Add to watchlist</option>
            <option value="request">Auto-request</option>
          </select>
        </div>

        {/* Content type select */}
        <div>
          <label htmlFor="aw-content-type" className="mb-1 block text-xs font-medium opacity-60">
            Format
          </label>
          <select
            id="aw-content-type"
            value={contentType}
            onChange={(e) => setContentType(e.target.value as 'ebook' | 'audiobook')}
            className="rounded-lg border border-gray-200 bg-transparent px-3 py-2 text-sm outline-none transition-colors focus:border-amber-400 dark:border-gray-700 dark:focus:border-amber-500"
            disabled={isSubmitting}
          >
            <option value="ebook">eBook</option>
            <option value="audiobook">Audiobook</option>
          </select>
        </div>

        {/* Submit */}
        <button
          type="submit"
          disabled={isSubmitting || !authorName.trim()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-amber-600 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {isSubmitting ? (
            <div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
          ) : (
            <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
            </svg>
          )}
          {isSubmitting ? 'Adding…' : 'Add'}
        </button>
      </div>
    </form>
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
          d="M2.036 12.322a1.012 1.012 0 0 1 0-.639C3.423 7.51 7.36 4.5 12 4.5c4.638 0 8.573 3.007 9.963 7.178.07.207.07.431 0 .639C20.577 16.49 16.64 19.5 12 19.5c-4.638 0-8.573-3.007-9.963-7.178Z"
        />
        <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z" />
      </svg>
      <div>
        <p className="text-base font-medium">No authors being watched</p>
        <p className="mt-1 text-sm opacity-70">
          Add an author above to automatically track new releases.
        </p>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export function AuthorWatchPage({ onShowToast, onCountChange }: AuthorWatchPageProps) {
  const { watches, count, isLoading, handleAdded, handleRemoved, handleUpdated } =
    useAuthorWatch();

  // Propagate count to App.tsx header badge whenever it changes
  const prevCountRef = useState<number | null>(null);
  if (prevCountRef[0] !== count) {
    prevCountRef[1](count);
    onCountChange?.(count);
  }

  // ---------------------------------------------------------------------------
  // Add
  // ---------------------------------------------------------------------------
  const handleAdd = useCallback(
    async (
      authorName: string,
      autoAction: AutoAction,
      contentType: 'ebook' | 'audiobook',
    ) => {
      try {
        const watch = await addAuthorWatch({ author_name: authorName, auto_action: autoAction, content_type: contentType });
        handleAdded(watch);
        onShowToast(`Now watching ${watch.author_name}`, 'success');
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Failed to add author watch';
        onShowToast(msg, 'error');
      }
    },
    [handleAdded, onShowToast],
  );

  // ---------------------------------------------------------------------------
  // Remove
  // ---------------------------------------------------------------------------
  const handleRemove = useCallback(
    async (watchId: number) => {
      const watch = watches.find((w) => w.id === watchId);
      try {
        await removeAuthorWatch(watchId);
        handleRemoved(watchId);
        onShowToast(
          `Stopped watching ${watch?.author_name ?? 'author'}`,
          'info',
        );
      } catch {
        onShowToast('Failed to remove author watch', 'error');
      }
    },
    [watches, handleRemoved, onShowToast],
  );

  // ---------------------------------------------------------------------------
  // Toggle enabled
  // ---------------------------------------------------------------------------
  const handleToggle = useCallback(
    async (watch: AuthorWatch) => {
      const newEnabled = watch.enabled === 0;
      try {
        const updated = await updateAuthorWatch(watch.id, { enabled: newEnabled });
        handleUpdated(updated);
      } catch {
        onShowToast('Failed to update watch', 'error');
      }
    },
    [handleUpdated, onShowToast],
  );

  // ---------------------------------------------------------------------------
  // Scan now
  // ---------------------------------------------------------------------------
  const handleScan = useCallback(
    async (watchId: number) => {
      try {
        await triggerAuthorWatchScan(watchId);
        onShowToast('Scan triggered', 'info');
      } catch {
        onShowToast('Failed to trigger scan', 'error');
      }
    },
    [onShowToast],
  );

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      {/* Page header */}
      <div className="mb-6 flex items-center gap-3">
        <svg
          className="h-6 w-6 text-amber-500"
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
          strokeWidth={1.75}
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M2.036 12.322a1.012 1.012 0 0 1 0-.639C3.423 7.51 7.36 4.5 12 4.5c4.638 0 8.573 3.007 9.963 7.178.07.207.07.431 0 .639C20.577 16.49 16.64 19.5 12 19.5c-4.638 0-8.573-3.007-9.963-7.178Z"
          />
          <path strokeLinecap="round" strokeLinejoin="round" d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z" />
        </svg>
        <h1 className="text-xl font-semibold sm:text-2xl">Author Watch</h1>
        {!isLoading && watches.length > 0 && (
          <span
            className="ml-auto rounded-full px-2.5 py-0.5 text-xs font-medium"
            style={{ background: 'var(--hover-action)' }}
          >
            {count} active / {watches.length} total
          </span>
        )}
      </div>

      {/* Add form — always visible */}
      <AddAuthorForm onAdd={handleAdd} />

      {/* Loading skeleton */}
      {isLoading && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <div
              // eslint-disable-next-line react/no-array-index-key
              key={i}
              className="h-[120px] animate-pulse rounded-xl"
              style={{ background: 'var(--bg-soft)' }}
            />
          ))}
        </div>
      )}

      {/* Empty state */}
      {!isLoading && watches.length === 0 && <EmptyState />}

      {/* Watch list */}
      {!isLoading && watches.length > 0 && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {watches.map((watch) => (
            <WatchCard
              key={watch.id}
              watch={watch}
              onRemove={handleRemove}
              onToggle={handleToggle}
              onScan={handleScan}
            />
          ))}
        </div>
      )}
    </div>
  );
}
