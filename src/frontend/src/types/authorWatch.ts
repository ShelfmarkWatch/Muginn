// ---------------------------------------------------------------------------
// Author Watch types
// Mirrors the Python models in shelfmark/author_watch/models.py and the
// JSON shapes returned by /api/author-watch/*.
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Enums (StrEnum mirrors)
// ---------------------------------------------------------------------------

/** What the scanner does when it finds a new book for a watched author. */
export type AutoAction = 'request' | 'watchlist';

/** Outcome recorded in author_watch_seen_books.action_taken. */
export type ActionTaken = 'requested' | 'watchlisted' | 'skipped';

// ---------------------------------------------------------------------------
// Core shape — mirrors the dict returned by author_watch/db.py functions
// ---------------------------------------------------------------------------

export interface AuthorWatch {
  id: number;
  user_id: number | null;
  author_name: string;
  hardcover_author_id: number | null;
  openlibrary_author_key: string | null;
  auto_action: AutoAction;
  content_type: 'ebook' | 'audiobook';
  enabled: 0 | 1; // SQLite stores booleans as integers
  last_scanned_at: string | null;
  added_at: string;
}

// ---------------------------------------------------------------------------
// API response shapes
// ---------------------------------------------------------------------------

export interface AuthorWatchListResponse {
  watches: AuthorWatch[];
}

// ---------------------------------------------------------------------------
// API request payload shapes
// ---------------------------------------------------------------------------

export interface AddAuthorWatchPayload {
  author_name: string;
  auto_action?: AutoAction;
  content_type?: 'ebook' | 'audiobook';
}

export interface UpdateAuthorWatchPayload {
  auto_action?: AutoAction;
  enabled?: boolean;
}
