/**
 * watchlistHelpers
 *
 * Pure utility functions for watchlist state derivation.
 * Extracted for testability (no React / DOM / API dependency).
 */

import type { Book } from '../types';
import type { WatchlistEntry } from '../types/watchlist';

// ---------------------------------------------------------------------------
// Key builders (used to index and look up entries)
// ---------------------------------------------------------------------------

/** Primary key: provider + provider_id (universal mode). */
export const watchlistProviderKey = (provider: string, providerId: string): string =>
  `${provider}::${providerId}`;

/**
 * Fallback key: normalised title + author (direct mode).
 * Not guaranteed unique but sufficient as a best-effort match.
 */
export const watchlistTitleKey = (title: string, author: string): string =>
  `${title.trim().toLowerCase()}::${author.trim().toLowerCase()}`;

// ---------------------------------------------------------------------------
// Index builder
// ---------------------------------------------------------------------------

/**
 * Build a secondary lookup map from an entry collection.
 * Keyed by providerKey (primary) and titleKey (fallback).
 */
export function buildWatchlistIndex(
  entries: Iterable<WatchlistEntry>,
): Map<string, WatchlistEntry> {
  const index = new Map<string, WatchlistEntry>();
  for (const entry of entries) {
    if (entry.provider && entry.provider_id) {
      index.set(watchlistProviderKey(entry.provider, entry.provider_id), entry);
    }
    const bookTitle = entry.book_data?.title ?? '';
    const bookAuthor = entry.book_data?.author ?? '';
    if (bookTitle) {
      index.set(watchlistTitleKey(bookTitle, bookAuthor), entry);
    }
  }
  return index;
}

// ---------------------------------------------------------------------------
// Lookup
// ---------------------------------------------------------------------------

/**
 * Resolve the saved watchlist entry for a given book, or null if not saved.
 * Prefers provider match; falls back to title+author.
 */
export function getWatchlistEntryForBook(
  book: Book,
  index: Map<string, WatchlistEntry>,
): WatchlistEntry | null {
  if (book.provider && book.provider_id) {
    const entry = index.get(watchlistProviderKey(book.provider, book.provider_id));
    if (entry && entry.status !== 'removed') return entry;
  }
  if (book.title) {
    const entry = index.get(watchlistTitleKey(book.title, book.author ?? ''));
    if (entry && entry.status !== 'removed') return entry;
  }
  return null;
}

// ---------------------------------------------------------------------------
// Badge
// ---------------------------------------------------------------------------

export interface WatchlistBadgeState {
  /** Display label capped at "99+". */
  label: string;
  /** The raw count (before capping). */
  count: number;
}

/**
 * Returns badge state when there are saved watchlist entries, or null when
 * the feature is disabled or the count is zero.
 */
export function getWatchlistBadgeState(
  featureEnabled: boolean,
  count: number,
): WatchlistBadgeState | null {
  if (!featureEnabled || count <= 0) return null;
  return {
    label: count > 99 ? '99+' : String(count),
    count,
  };
}
