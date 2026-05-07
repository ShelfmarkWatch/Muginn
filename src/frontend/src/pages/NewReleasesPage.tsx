/**
 * NewReleasesPage
 *
 * Displays release candidates found by the scanner. Cards show:
 *   - Cover thumbnail, title, author, release date, confidence band
 *   - Series info (when present)
 *   - Actions: Dismiss, Mark owned, Ignore author
 *
 * State is self-contained: fetches new candidates on mount, updates
 * optimistically on actions.
 */

import { type Dispatch, type SetStateAction, useCallback, useEffect, useState } from 'react';

import {
  dismissNewRelease,
  ignoreNewReleaseAuthor,
  listNewReleaseCandidates,
  markNewReleaseOwned,
  triggerNewReleaseScan,
  updateNewReleaseStatus,
} from '../services/api';
import type { ReleaseCandidate } from '../types/newReleases';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface NewReleasesPageProps {
  onShowToast: (message: string, type: 'success' | 'error' | 'info') => void;
  /** Called whenever the visible new-candidate count changes (drives badge). */
  onCountChange?: Dispatch<SetStateAction<number>>;
  /** True when the user is an admin (shows Scan Now button). */
  isAdmin?: boolean;
}

// ---------------------------------------------------------------------------
// Confidence band badge
// ---------------------------------------------------------------------------

const BAND_STYLES: Record<string, string> = {
  high: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300',
  likely: 'bg-sky-100 text-sky-700 dark:bg-sky-900/40 dark:text-sky-300',
  possible: 'bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300',
  low: 'bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-400',
};
const BAND_LABELS: Record<string, string> = {
  high: 'High confidence',
  likely: 'Likely',
  possible: 'Possible',
  low: 'Low confidence',
};

function ConfidenceBadge({ band }: { band: string }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold ${BAND_STYLES[band] ?? BAND_STYLES.low}`}
    >
      {BAND_LABELS[band] ?? band}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Cover thumbnail
// ---------------------------------------------------------------------------

function CoverThumbnail({ candidate }: { candidate: ReleaseCandidate }) {
  const [imgError, setImgError] = useState(false);
  const [imgLoaded, setImgLoaded] = useState(false);

  if (!candidate.cover_url || imgError) {
    return (
      <div
        className="flex h-full w-full items-center justify-center rounded-l-xl text-[10px] font-medium opacity-40"
        style={{ background: 'var(--border-muted)' }}
      >
        No Cover
      </div>
    );
  }

  return (
    <div className="relative h-full w-full overflow-hidden rounded-l-xl">
      {!imgLoaded && (
        <div className="absolute inset-0 animate-pulse bg-linear-to-r from-gray-200 via-gray-100 to-gray-200 dark:from-gray-700 dark:via-gray-600 dark:to-gray-700" />
      )}
      <img
        src={candidate.cover_url}
        alt={candidate.title}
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
// Candidate card
// ---------------------------------------------------------------------------

interface CandidateCardProps {
  candidate: ReleaseCandidate;
  onDismiss: (id: number) => Promise<void>;
  onMarkOwned: (id: number) => Promise<void>;
  onIgnoreAuthor: (id: number) => Promise<void>;
  onUndismiss?: (id: number) => Promise<void>;
}

function CandidateCard({ candidate, onDismiss, onMarkOwned, onIgnoreAuthor, onUndismiss }: CandidateCardProps) {
  const [isDismissing, setIsDismissing] = useState(false);
  const [isMarkingOwned, setIsMarkingOwned] = useState(false);
  const [isIgnoring, setIsIgnoring] = useState(false);
  const [isUndismissing, setIsUndismissing] = useState(false);

  const releaseYear = candidate.release_date ? candidate.release_date.slice(0, 4) : null;

  const handleDismiss = async () => {
    setIsDismissing(true);
    try {
      await onDismiss(candidate.id);
    } finally {
      setIsDismissing(false);
    }
  };

  const handleMarkOwned = async () => {
    setIsMarkingOwned(true);
    try {
      await onMarkOwned(candidate.id);
    } finally {
      setIsMarkingOwned(false);
    }
  };

  const handleIgnoreAuthor = async () => {
    setIsIgnoring(true);
    try {
      await onIgnoreAuthor(candidate.id);
    } finally {
      setIsIgnoring(false);
    }
  };

  const handleUndismiss = async () => {
    if (!onUndismiss) return;
    setIsUndismissing(true);
    try {
      await onUndismiss(candidate.id);
    } finally {
      setIsUndismissing(false);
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
        <CoverThumbnail candidate={candidate} />
      </div>

      {/* Content */}
      <div className="flex min-w-0 flex-1 flex-col justify-between p-3 py-2.5">
        <div className="min-w-0 space-y-1">
          {/* Title + confidence badge */}
          <div className="flex items-start justify-between gap-2">
            <h3
              className="line-clamp-2 min-w-0 flex-1 text-sm leading-snug font-semibold sm:text-base"
              title={candidate.title}
            >
              {candidate.title}
            </h3>
            <div className="shrink-0">
              <ConfidenceBadge band={candidate.confidence_band} />
            </div>
          </div>

          {/* Author */}
          <p className="truncate text-xs opacity-70 sm:text-sm">
            {candidate.author ?? 'Unknown author'}
          </p>

          {/* Metadata row */}
          <div className="flex flex-wrap gap-1.5 text-xs opacity-60">
            {releaseYear && <span>{releaseYear}</span>}
            {releaseYear && candidate.series_name && <span>•</span>}
            {candidate.series_name && (
              <span>
                {candidate.series_name}
                {candidate.series_position != null ? ` #${candidate.series_position}` : ''}
              </span>
            )}
          </div>
        </div>

        {/* Actions */}
        <div className="mt-auto flex items-center gap-1.5">
          {candidate.status === 'dismissed' ? (
            /* ---- Dismissed state: undo button only ---- */
            <button
              type="button"
              onClick={() => void handleUndismiss()}
              disabled={isUndismissing}
              className="inline-flex items-center gap-1 rounded-sm border border-(--border-muted) bg-(--bg-soft) px-2.5 py-1.5 text-xs font-medium transition-colors hover:bg-(--hover-surface) disabled:cursor-wait disabled:opacity-70"
            >
              {isUndismissing ? (
                <span className="h-3 w-3 animate-spin rounded-full border border-current border-t-transparent" />
              ) : (
                <svg className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M9 15 3 9m0 0 6-6M3 9h12a6 6 0 0 1 0 12h-3" />
                </svg>
              )}
              Undo dismiss
            </button>
          ) : (
            /* ---- Normal state: owned + dismiss + ignore ---- */
            <>
              {/* Mark owned */}
              <button
                type="button"
                onClick={() => void handleMarkOwned()}
                disabled={isMarkingOwned || isDismissing || isIgnoring}
                className="inline-flex items-center gap-1 rounded-sm bg-emerald-600 px-2.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-emerald-700 disabled:cursor-wait disabled:opacity-70"
              >
                {isMarkingOwned ? (
                  <span className="h-3 w-3 animate-spin rounded-full border border-white border-t-transparent" />
                ) : (
                  <svg className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" />
                  </svg>
                )}
                I own this
              </button>

              {/* Dismiss */}
              <button
                type="button"
                onClick={() => void handleDismiss()}
                disabled={isDismissing || isMarkingOwned || isIgnoring}
                className="inline-flex items-center gap-1 rounded-sm border border-(--border-muted) bg-(--bg-soft) px-2.5 py-1.5 text-xs font-medium transition-colors hover:bg-(--hover-surface) disabled:cursor-wait disabled:opacity-70"
              >
                {isDismissing ? (
                  <span className="h-3 w-3 animate-spin rounded-full border border-current border-t-transparent" />
                ) : (
                  <svg className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
                  </svg>
                )}
                Dismiss
              </button>

              {/* Ignore author */}
              <button
                type="button"
                onClick={() => void handleIgnoreAuthor()}
                disabled={isIgnoring || isDismissing || isMarkingOwned}
                title={`Ignore all releases by ${candidate.author ?? 'this author'}`}
                className="ml-auto inline-flex items-center justify-center rounded-sm border border-(--border-muted) bg-(--bg-soft) p-1.5 text-xs transition-colors hover:bg-(--hover-surface) hover:text-red-500 disabled:cursor-wait disabled:opacity-70"
                aria-label="Ignore author"
              >
                {isIgnoring ? (
                  <span className="h-3 w-3 animate-spin rounded-full border border-current border-t-transparent" />
                ) : (
                  <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth={1.5} viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M18.364 18.364A9 9 0 0 0 5.636 5.636m12.728 12.728A9 9 0 0 1 5.636 5.636m12.728 12.728L5.636 5.636" />
                  </svg>
                )}
              </button>
            </>
          )}
        </div>
      </div>
    </article>
  );
}

// ---------------------------------------------------------------------------
// Empty state
// ---------------------------------------------------------------------------

interface EmptyStateProps {
  isAdmin?: boolean;
  onScanNow?: () => void;
  isScanning?: boolean;
}

function EmptyState({ isAdmin = false, onScanNow, isScanning = false }: EmptyStateProps) {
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
          d="M9.813 15.904 9 18.75l-.813-2.846a4.5 4.5 0 0 0-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 0 0 3.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 0 0 3.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 0 0-3.09 3.09ZM18.259 8.715 18 9.75l-.259-1.035a3.375 3.375 0 0 0-2.455-2.456L14.25 6l1.036-.259a3.375 3.375 0 0 0 2.455-2.456L18 2.25l.259 1.035a3.375 3.375 0 0 0 2.456 2.456L21.75 6l-1.035.259a3.375 3.375 0 0 0-2.456 2.456ZM16.894 20.567 16.5 21.75l-.394-1.183a2.25 2.25 0 0 0-1.423-1.423L13.5 18.75l1.183-.394a2.25 2.25 0 0 0 1.423-1.423l.394-1.183.394 1.183a2.25 2.25 0 0 0 1.423 1.423l1.183.394-1.183.394a2.25 2.25 0 0 0-1.423 1.423Z"
        />
      </svg>
      <div className="space-y-3">
        <p className="text-base font-medium">No new releases right now</p>
        <p className="text-sm opacity-70">
          {isAdmin
            ? 'Trigger a scan to check for new books from your watched authors.'
            : 'Check back after the next scan runs.'}
        </p>
        {isAdmin && onScanNow && (
          <button
            type="button"
            onClick={onScanNow}
            disabled={isScanning}
            className="inline-flex items-center gap-1.5 rounded-full border border-(--border-muted) bg-(--bg-soft) px-4 py-2 text-sm font-medium opacity-100 transition-colors hover:bg-(--hover-surface) disabled:cursor-wait disabled:opacity-50"
          >
            {isScanning ? (
              <span className="h-3.5 w-3.5 animate-spin rounded-full border border-current border-t-transparent" />
            ) : (
              <svg className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0l3.181 3.183a8.25 8.25 0 0013.803-3.7M4.031 9.865a8.25 8.25 0 0113.803-3.7l3.181 3.182m0-4.991v4.99" />
              </svg>
            )}
            Scan now
          </button>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export function NewReleasesPage({ onShowToast, onCountChange, isAdmin = false }: NewReleasesPageProps) {
  const [candidates, setCandidates] = useState<ReleaseCandidate[]>([]);
  const [dismissedCandidates, setDismissedCandidates] = useState<ReleaseCandidate[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isScanning, setIsScanning] = useState(false);

  const loadCandidates = useCallback(async () => {
    setIsLoading(true);
    try {
      const { candidates: fetched } = await listNewReleaseCandidates({ statuses: ['new', 'seen'] });
      setCandidates(fetched);
      setDismissedCandidates([]);
      onCountChange?.(fetched.filter((c) => c.status === 'new').length);
    } catch {
      onShowToast('Failed to load new releases', 'error');
    } finally {
      setIsLoading(false);
    }
  }, [onShowToast, onCountChange]);

  useEffect(() => {
    void loadCandidates();
  }, [loadCandidates]);

  // ---------------------------------------------------------------------------
  // Action handlers
  // ---------------------------------------------------------------------------

  const handleDismiss = useCallback(async (id: number) => {
    const candidate = candidates.find((c) => c.id === id);
    if (!candidate) return;
    try {
      await dismissNewRelease(id);
      // Optimistically move to dismissed tray instead of removing
      setCandidates((prev) => prev.filter((c) => c.id !== id));
      setDismissedCandidates((prev) => [{ ...candidate, status: 'dismissed' }, ...prev]);
      onCountChange?.((prev) => Math.max(0, prev - 1));
    } catch {
      onShowToast('Failed to dismiss release', 'error');
    }
  }, [candidates, onShowToast, onCountChange]);

  const handleUndismiss = useCallback(async (id: number) => {
    const candidate = dismissedCandidates.find((c) => c.id === id);
    if (!candidate) return;
    try {
      await updateNewReleaseStatus(id, 'new');
      // Move back to main list at the top
      setDismissedCandidates((prev) => prev.filter((c) => c.id !== id));
      setCandidates((prev) => [{ ...candidate, status: 'new' }, ...prev]);
      onCountChange?.((prev) => prev + 1);
    } catch {
      onShowToast('Failed to undo dismiss', 'error');
    }
  }, [dismissedCandidates, onShowToast, onCountChange]);

  const handleClearAllDismissed = useCallback(() => {
    // Cards are already dismissed in DB — just clear the local session tray
    setDismissedCandidates([]);
  }, []);

  const handleScanNow = useCallback(async () => {
    setIsScanning(true);
    try {
      await triggerNewReleaseScan();
      onShowToast('Scan triggered — results will appear shortly', 'info');
    } catch {
      onShowToast('Failed to trigger scan', 'error');
    } finally {
      setIsScanning(false);
    }
  }, [onShowToast]);

  const handleMarkOwned = useCallback(async (id: number) => {
    try {
      await markNewReleaseOwned(id);
      setCandidates((prev) => prev.filter((c) => c.id !== id));
      onCountChange?.((prev) => Math.max(0, prev - 1));
    } catch {
      onShowToast('Failed to mark as owned', 'error');
    }
  }, [onShowToast, onCountChange]);

  const handleIgnoreAuthor = useCallback(async (id: number) => {
    const candidate = candidates.find((c) => c.id === id);
    try {
      const result = await ignoreNewReleaseAuthor(id);
      // Remove all candidates from this author from both lists
      const authorId = candidate?.tracked_author_id;
      setCandidates((prev) =>
        prev.filter((c) => c.tracked_author_id !== authorId),
      );
      setDismissedCandidates((prev) =>
        prev.filter((c) => c.tracked_author_id !== authorId),
      );
      const removed = result.dismissed_count;
      onCountChange?.((prev) => Math.max(0, prev - removed));
      onShowToast(
        `Ignored ${candidate?.author ?? 'author'} — ${removed} release${removed === 1 ? '' : 's'} removed`,
        'info',
      );
    } catch {
      onShowToast('Failed to ignore author', 'error');
    }
  }, [candidates, onShowToast, onCountChange]);

  return (
    <div className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      {/* Page header */}
      <div className="flex items-center gap-3">
        <svg
          className="h-6 w-6 opacity-70"
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
          strokeWidth={1.5}
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M9.813 15.904 9 18.75l-.813-2.846a4.5 4.5 0 0 0-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 0 0 3.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 0 0 3.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 0 0-3.09 3.09ZM18.259 8.715 18 9.75l-.259-1.035a3.375 3.375 0 0 0-2.455-2.456L14.25 6l1.036-.259a3.375 3.375 0 0 0 2.455-2.456L18 2.25l.259 1.035a3.375 3.375 0 0 0 2.456 2.456L21.75 6l-1.035.259a3.375 3.375 0 0 0-2.456 2.456Z"
          />
        </svg>
        <h1 className="text-xl font-semibold sm:text-2xl">New Releases</h1>
        {!isLoading && candidates.length > 0 && (
          <span
            className="rounded-full px-2.5 py-0.5 text-xs font-medium"
            style={{ background: 'var(--hover-action)' }}
          >
            {candidates.length} {candidates.length === 1 ? 'release' : 'releases'}
          </span>
        )}
        {isAdmin && (
          <button
            type="button"
            onClick={() => void handleScanNow()}
            disabled={isScanning}
            className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-(--border-muted) bg-(--bg-soft) px-3 py-1.5 text-xs font-medium transition-colors hover:bg-(--hover-surface) disabled:cursor-wait disabled:opacity-50"
            title="Trigger an immediate scan"
          >
            {isScanning ? (
              <span className="h-3 w-3 animate-spin rounded-full border border-current border-t-transparent" />
            ) : (
              <svg className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0l3.181 3.183a8.25 8.25 0 0013.803-3.7M4.031 9.865a8.25 8.25 0 0113.803-3.7l3.181 3.182m0-4.991v4.99" />
              </svg>
            )}
            Scan now
          </button>
        )}
      </div>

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

      {/* Empty state — only when the main list AND the dismissed tray are both empty */}
      {!isLoading && candidates.length === 0 && dismissedCandidates.length === 0 && (
        <EmptyState isAdmin={isAdmin} onScanNow={handleScanNow} isScanning={isScanning} />
      )}

      {/* Candidate grid */}
      {!isLoading && candidates.length > 0 && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {candidates.map((candidate) => (
            <CandidateCard
              key={candidate.id}
              candidate={candidate}
              onDismiss={handleDismiss}
              onMarkOwned={handleMarkOwned}
              onIgnoreAuthor={handleIgnoreAuthor}
            />
          ))}
        </div>
      )}

      {/* Dismissed tray */}
      {!isLoading && dismissedCandidates.length > 0 && (
        <div className="space-y-3">
          {/* Section header */}
          <div className="flex items-center gap-3">
            <h2 className="text-sm font-medium opacity-50">Dismissed this session</h2>
            <span
              className="rounded-full px-2 py-0.5 text-xs font-medium opacity-60"
              style={{ background: 'var(--hover-action)' }}
            >
              {dismissedCandidates.length}
            </span>
            <button
              type="button"
              onClick={handleClearAllDismissed}
              className="ml-auto inline-flex items-center gap-1 rounded-sm border border-(--border-muted) bg-(--bg-soft) px-2.5 py-1 text-xs font-medium transition-colors hover:bg-(--hover-surface)"
            >
              <svg className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
              </svg>
              Clear all dismissed
            </button>
          </div>

          {/* Dismissed cards grid — same layout, reduced opacity */}
          <div className="grid grid-cols-1 gap-4 opacity-60 sm:grid-cols-2 lg:grid-cols-3">
            {dismissedCandidates.map((candidate) => (
              <CandidateCard
                key={candidate.id}
                candidate={candidate}
                onDismiss={handleDismiss}
                onMarkOwned={handleMarkOwned}
                onIgnoreAuthor={handleIgnoreAuthor}
                onUndismiss={handleUndismiss}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
