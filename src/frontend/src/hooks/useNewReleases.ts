/**
 * useNewReleases
 *
 * Fetches the New Releases summary on mount and exposes:
 *
 *   enabled        — whether the scanner is turned on in settings
 *   unreadCount    — number of unread candidates (drives the header badge)
 *   lastScanAt     — ISO timestamp of the last finished scan (or null)
 *   isLoading      — true while the initial fetch is in flight
 *   refresh()      — re-fetch the summary (e.g. after returning from the page)
 *   decrementUnread(n) — optimistic decrement after user dismisses/owns candidates
 *
 * Kept intentionally thin: the full candidate list is fetched inside
 * NewReleasesPage itself, not here.  This hook only provides the badge data
 * needed by the Header.
 */

import { useCallback, useRef, useState } from 'react';

import { getNewReleasesSummary } from '../services/api';
import { useMountEffect } from './useMountEffect';

// ---------------------------------------------------------------------------
// Return type
// ---------------------------------------------------------------------------

export interface UseNewReleasesReturn {
  enabled: boolean;
  unreadCount: number;
  lastScanAt: string | null;
  isLoading: boolean;
  refresh: () => Promise<void>;
  decrementUnread: (by?: number) => void;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useNewReleases(): UseNewReleasesReturn {
  const [enabled, setEnabled] = useState(true);
  const [unreadCount, setUnreadCount] = useState(0);
  const [lastScanAt, setLastScanAt] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const hasFetched = useRef(false);

  const fetchSummary = useCallback(async () => {
    try {
      const summary = await getNewReleasesSummary();
      setEnabled(summary.enabled);
      setUnreadCount(summary.unread_count);
      setLastScanAt(summary.last_scan_at);
    } catch {
      // Non-fatal — badge stays at 0
    } finally {
      setIsLoading(false);
    }
  }, []);

  // Fetch once on mount
  useMountEffect(() => {
    if (hasFetched.current) return;
    hasFetched.current = true;
    void fetchSummary();
  });

  const refresh = useCallback(async () => {
    await fetchSummary();
  }, [fetchSummary]);

  const decrementUnread = useCallback((by = 1) => {
    setUnreadCount((prev) => Math.max(0, prev - by));
  }, []);

  return { enabled, unreadCount, lastScanAt, isLoading, refresh, decrementUnread };
}
