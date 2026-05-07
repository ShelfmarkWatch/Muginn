import { describe, it, expect } from 'vitest';

import type { Book } from '../types';
import type { WatchlistEntry } from '../types/watchlist';
import {
  buildWatchlistIndex,
  getWatchlistBadgeState,
  getWatchlistEntryForBook,
  watchlistProviderKey,
  watchlistTitleKey,
} from '../utils/watchlistHelpers';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function makeBook(overrides: Partial<Book> = {}): Book {
  return {
    id: 'test-book-1',
    title: 'Test Book',
    author: 'Test Author',
    provider: 'hardcover',
    provider_id: 'hc-123',
    ...overrides,
  } as Book;
}

function makeEntry(overrides: Partial<WatchlistEntry> = {}): WatchlistEntry {
  return {
    id: 1,
    user_id: null,
    status: 'saved',
    provider: 'hardcover',
    provider_id: 'hc-123',
    series_name: null,
    series_position: null,
    content_type: 'ebook',
    request_id: null,
    note: null,
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-01-01T00:00:00',
    book_data: makeBook(),
    ...overrides,
  } as WatchlistEntry;
}

// ---------------------------------------------------------------------------
// watchlistProviderKey
// ---------------------------------------------------------------------------

describe('watchlistProviderKey', () => {
  it('produces a deterministic composite key', () => {
    expect(watchlistProviderKey('hardcover', 'hc-123')).toBe('hardcover::hc-123');
  });

  it('distinguishes different providers for the same id', () => {
    expect(watchlistProviderKey('hardcover', '1')).not.toBe(watchlistProviderKey('openlibrary', '1'));
  });
});

// ---------------------------------------------------------------------------
// watchlistTitleKey
// ---------------------------------------------------------------------------

describe('watchlistTitleKey', () => {
  it('normalises to lowercase and trims whitespace', () => {
    expect(watchlistTitleKey('  The Name of the Wind  ', '  Patrick Rothfuss  '))
      .toBe('the name of the wind::patrick rothfuss');
  });

  it('handles empty author', () => {
    expect(watchlistTitleKey('Some Book', '')).toBe('some book::');
  });

  it('produces the same key for identical title+author regardless of case', () => {
    expect(watchlistTitleKey('Dune', 'Frank Herbert'))
      .toBe(watchlistTitleKey('dune', 'frank herbert'));
  });
});

// ---------------------------------------------------------------------------
// buildWatchlistIndex
// ---------------------------------------------------------------------------

describe('buildWatchlistIndex', () => {
  it('indexes entries by provider key', () => {
    const entry = makeEntry({ provider: 'hardcover', provider_id: 'hc-999' });
    const index = buildWatchlistIndex([entry]);
    expect(index.get('hardcover::hc-999')).toBe(entry);
  });

  it('indexes entries by title+author fallback key', () => {
    const entry = makeEntry({
      provider: null,
      provider_id: null,
      book_data: makeBook({ provider: undefined, provider_id: undefined, title: 'Dune', author: 'Frank Herbert' }),
    });
    const index = buildWatchlistIndex([entry]);
    expect(index.get('dune::frank herbert')).toBe(entry);
  });

  it('handles entries without provider or book_data gracefully', () => {
    const entry = makeEntry({
      provider: null,
      provider_id: null,
      book_data: makeBook({ provider: undefined, provider_id: undefined, title: '', author: '' }),
    });
    // Should not throw and index should be empty or partial
    expect(() => buildWatchlistIndex([entry])).not.toThrow();
  });

  it('indexes multiple entries independently', () => {
    const a = makeEntry({ id: 1, provider: 'hardcover', provider_id: 'hc-1' });
    const b = makeEntry({ id: 2, provider: 'hardcover', provider_id: 'hc-2' });
    const index = buildWatchlistIndex([a, b]);
    expect(index.get('hardcover::hc-1')).toBe(a);
    expect(index.get('hardcover::hc-2')).toBe(b);
  });
});

// ---------------------------------------------------------------------------
// getWatchlistEntryForBook
// ---------------------------------------------------------------------------

describe('getWatchlistEntryForBook', () => {
  it('returns the entry when provider+provider_id matches', () => {
    const entry = makeEntry({ provider: 'hardcover', provider_id: 'hc-123' });
    const index = buildWatchlistIndex([entry]);
    const book = makeBook({ provider: 'hardcover', provider_id: 'hc-123' });
    expect(getWatchlistEntryForBook(book, index)).toBe(entry);
  });

  it('returns null when provider does not match and titles differ', () => {
    const entry = makeEntry({ provider: 'hardcover', provider_id: 'hc-123' });
    const index = buildWatchlistIndex([entry]);
    // Different provider AND different title — no fallback hit possible
    const book = makeBook({ provider: 'openlibrary', provider_id: 'OL123W', title: 'Completely Different Title', author: 'Nobody' });
    expect(getWatchlistEntryForBook(book, index)).toBeNull();
  });

  it('falls back to title+author when book has no provider', () => {
    const entry = makeEntry({
      provider: null,
      provider_id: null,
      book_data: makeBook({ provider: undefined, provider_id: undefined, title: 'Dune', author: 'Frank Herbert' }),
    });
    const index = buildWatchlistIndex([entry]);
    const book = makeBook({ provider: undefined, provider_id: undefined, title: 'Dune', author: 'Frank Herbert' });
    expect(getWatchlistEntryForBook(book, index)).toBe(entry);
  });

  it('returns null for a removed entry even when provider matches', () => {
    const entry = makeEntry({ status: 'removed', provider: 'hardcover', provider_id: 'hc-123' });
    const index = buildWatchlistIndex([entry]);
    const book = makeBook({ provider: 'hardcover', provider_id: 'hc-123' });
    expect(getWatchlistEntryForBook(book, index)).toBeNull();
  });

  it('returns null when the index is empty', () => {
    const book = makeBook();
    expect(getWatchlistEntryForBook(book, new Map())).toBeNull();
  });

  it('returns the entry when status is requested (not removed)', () => {
    const entry = makeEntry({ status: 'requested', provider: 'hardcover', provider_id: 'hc-123' });
    const index = buildWatchlistIndex([entry]);
    const book = makeBook({ provider: 'hardcover', provider_id: 'hc-123' });
    expect(getWatchlistEntryForBook(book, index)).toBe(entry);
  });
});

// ---------------------------------------------------------------------------
// getWatchlistBadgeState
// ---------------------------------------------------------------------------

describe('getWatchlistBadgeState', () => {
  it('returns null when feature is disabled', () => {
    expect(getWatchlistBadgeState(false, 0)).toBeNull();
    expect(getWatchlistBadgeState(false, 5)).toBeNull();
  });

  it('returns null when count is zero', () => {
    expect(getWatchlistBadgeState(true, 0)).toBeNull();
  });

  it('returns null when count is negative', () => {
    expect(getWatchlistBadgeState(true, -1)).toBeNull();
  });

  it('returns badge state with numeric label for counts 1–99', () => {
    const badge = getWatchlistBadgeState(true, 1);
    expect(badge).not.toBeNull();
    expect(badge?.label).toBe('1');
    expect(badge?.count).toBe(1);
  });

  it('returns "99" label at the cap boundary', () => {
    expect(getWatchlistBadgeState(true, 99)?.label).toBe('99');
  });

  it('returns "99+" label when count exceeds 99', () => {
    expect(getWatchlistBadgeState(true, 100)?.label).toBe('99+');
    expect(getWatchlistBadgeState(true, 500)?.label).toBe('99+');
  });

  it('preserves the raw count regardless of capping', () => {
    expect(getWatchlistBadgeState(true, 200)?.count).toBe(200);
  });
});
