/**
 * useWatchlist
 *
 * Fetches the user's watchlist on mount and exposes:
 *
 *   getEntryForBook(book)  → WatchlistEntry | null
 *     Looks up a saved entry by provider+provider_id (universal mode) or by
 *     title+author fallback (direct mode).  Returns null if not saved.
 *
 *   handleSaved(entry, created)   — called by WatchlistButton after add
 *   handleRemoved(entryId)        — called by WatchlistButton after remove
 *
 * State is kept in a Map keyed by entry id so updates are O(1).
 * The lookup helper builds a secondary index by provider key for O(1) lookups
 * from search results.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { listWatchlistEntries } from '../services/api';
import type { Book } from '../types';
import type { WatchlistEntry } from '../types/watchlist';
import { buildWatchlistIndex, getWatchlistEntryForBook } from '../utils/watchlistHelpers';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface UseWatchlistReturn {
  /** Resolve the saved entry for a given search-result book, or null. */
  getEntryForBook: (book: Book) => WatchlistEntry | null;
  /** Call after WatchlistButton successfully adds an entry. */
  handleSaved: (entry: WatchlistEntry, created: boolean) => void;
  /** Call after WatchlistButton successfully removes an entry. */
  handleRemoved: (entryId: number) => void;
  /** True while the initial fetch is in flight. */
  isLoading: boolean;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useWatchlist(): UseWatchlistReturn {
  // id → entry (source of truth)
  const [entriesById, setEntriesById] = useState<Map<number, WatchlistEntry>>(new Map());
  const [isLoading, setIsLoading] = useState(true);
  const hasFetched = useRef(false);

  // Fetch saved entries once on mount
  useEffect(() => {
    if (hasFetched.current) return;
    hasFetched.current = true;

    void (async () => {
      try {
        const { entries } = await listWatchlistEntries(['saved', 'requested']);
        setEntriesById(new Map(entries.map((e) => [e.id, e])));
      } catch {
        // Non-fatal — watchlist buttons simply show unsaved state
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  // ---------------------------------------------------------------------------
  // Secondary index: provider key → entry   (rebuilt whenever map changes)
  // ---------------------------------------------------------------------------
  const byProviderKey = useMemo(
    () => buildWatchlistIndex(entriesById.values()),
    [entriesById],
  );

  // ---------------------------------------------------------------------------
  // Lookup
  // ---------------------------------------------------------------------------
  const getEntryForBook = useCallback(
    (book: Book): WatchlistEntry | null => getWatchlistEntryForBook(book, byProviderKey),
    [byProviderKey],
  );

  // ---------------------------------------------------------------------------
  // Mutations (optimistic — no re-fetch needed)
  // ---------------------------------------------------------------------------
  const handleSaved = useCallback((entry: WatchlistEntry) => {
    setEntriesById((prev) => {
      const next = new Map(prev);
      next.set(entry.id, entry);
      return next;
    });
  }, []);

  const handleRemoved = useCallback((entryId: number) => {
    setEntriesById((prev) => {
      const next = new Map(prev);
      next.delete(entryId);
      return next;
    });
  }, []);

  return { getEntryForBook, handleSaved, handleRemoved, isLoading };
}
