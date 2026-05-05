import type { Book, ContentType } from './index';

// ---------------------------------------------------------------------------
// Watchlist status enum (mirrors Python WatchlistStatus StrEnum)
// ---------------------------------------------------------------------------

export type WatchlistStatus = 'saved' | 'requested' | 'removed';

// ---------------------------------------------------------------------------
// Core watchlist entry (mirrors the dict returned by watchlist_db functions)
// ---------------------------------------------------------------------------

export interface WatchlistEntry {
  id: number;
  user_id: number | null; // null in no-auth (anonymous) mode
  book_data: Book;
  content_type: ContentType;
  status: WatchlistStatus;
  note: string | null;
  // Provider identity fields (may be absent for manual/direct-mode books)
  provider: string | null;
  provider_id: string | null;
  // Series info (denormalised from book_data for convenience)
  series_name: string | null;
  series_position: number | null;
  // Request linkage (non-null when status === 'requested')
  request_id: number | null;
  // Timestamps
  created_at: string;
  updated_at: string;
}

// ---------------------------------------------------------------------------
// Summary (badge count)
// ---------------------------------------------------------------------------

export interface WatchlistSummary {
  count: number;
  feature_enabled: boolean;
}

// ---------------------------------------------------------------------------
// API request / response shapes
// ---------------------------------------------------------------------------

export interface WatchlistListResponse {
  entries: WatchlistEntry[];
}

export interface AddToWatchlistPayload {
  book_data: Book;
  content_type?: ContentType;
  note?: string;
}

export interface UpdateWatchlistNotePayload {
  note: string | null;
}
