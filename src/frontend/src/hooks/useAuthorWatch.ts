/**
 * useAuthorWatch
 *
 * Fetches all author watches on mount and exposes:
 *
 *   watches           → AuthorWatch[]  (ordered by added_at, newest first)
 *   count             → number of enabled watches (used for the header badge)
 *   isLoading         → true while the initial fetch is in flight
 *   handleAdded(w)    → called after a watch is successfully created
 *   handleRemoved(id) → called after a watch is successfully deleted
 *   handleUpdated(w)  → called after a watch is successfully updated (toggle, etc.)
 *
 * State is kept in a Map keyed by watch id so updates are O(1).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { listAuthorWatches } from '../services/api';
import type { AuthorWatch } from '../types/authorWatch';

// ---------------------------------------------------------------------------
// Return type
// ---------------------------------------------------------------------------

export interface UseAuthorWatchReturn {
  /** All watches, sorted newest-first. */
  watches: AuthorWatch[];
  /** Count of enabled watches (for the header badge). */
  count: number;
  /** True while the initial fetch is in flight. */
  isLoading: boolean;
  /** Call after a watch is successfully added. */
  handleAdded: (watch: AuthorWatch) => void;
  /** Call after a watch is successfully removed. */
  handleRemoved: (watchId: number) => void;
  /** Call after a watch is successfully updated. */
  handleUpdated: (watch: AuthorWatch) => void;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useAuthorWatch(): UseAuthorWatchReturn {
  // id → watch (source of truth)
  const [watchesById, setWatchesById] = useState<Map<number, AuthorWatch>>(new Map());
  const [isLoading, setIsLoading] = useState(true);
  const hasFetched = useRef(false);

  // Fetch all watches once on mount
  useEffect(() => {
    if (hasFetched.current) return;
    hasFetched.current = true;

    void (async () => {
      try {
        const { watches } = await listAuthorWatches();
        setWatchesById(new Map(watches.map((w) => [w.id, w])));
      } catch {
        // Non-fatal — page will show empty state
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  // ---------------------------------------------------------------------------
  // Derived state
  // ---------------------------------------------------------------------------

  /** Sorted newest-first (descending added_at). */
  const watches = useMemo(
    () =>
      [...watchesById.values()].sort(
        (a, b) => new Date(b.added_at).getTime() - new Date(a.added_at).getTime(),
      ),
    [watchesById],
  );

  /** Badge count = total enabled watches. */
  const count = useMemo(
    () => watches.filter((w) => w.enabled === 1).length,
    [watches],
  );

  // ---------------------------------------------------------------------------
  // Mutations (optimistic — no re-fetch needed)
  // ---------------------------------------------------------------------------

  const handleAdded = useCallback((watch: AuthorWatch) => {
    setWatchesById((prev) => {
      const next = new Map(prev);
      next.set(watch.id, watch);
      return next;
    });
  }, []);

  const handleRemoved = useCallback((watchId: number) => {
    setWatchesById((prev) => {
      const next = new Map(prev);
      next.delete(watchId);
      return next;
    });
  }, []);

  const handleUpdated = useCallback((watch: AuthorWatch) => {
    setWatchesById((prev) => {
      const next = new Map(prev);
      next.set(watch.id, watch);
      return next;
    });
  }, []);

  return { watches, count, isLoading, handleAdded, handleRemoved, handleUpdated };
}
