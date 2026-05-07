// ---------------------------------------------------------------------------
// New Releases types
// Mirrors the Python models in shelfmark/new_releases/models.py and the
// JSON shapes returned by /api/new-releases/*.
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Enums (StrEnum mirrors)
// ---------------------------------------------------------------------------

export type CandidateStatus = 'new' | 'seen' | 'dismissed' | 'owned';
export type ConfidenceBand = 'low' | 'possible' | 'likely' | 'high';

// ---------------------------------------------------------------------------
// Core shapes
// ---------------------------------------------------------------------------

export interface ReleaseCandidate {
  id: number;
  tracked_author_id: number;
  provider: string;
  provider_id: string;
  title: string;
  author: string | null;
  release_date: string | null;
  isbn_13: string | null;
  asin: string | null;
  cover_url: string | null;
  series_name: string | null;
  series_position: number | null;
  confidence_score: number;
  confidence_band: ConfidenceBand;
  reason_json: string[];
  status: CandidateStatus;
  // Timestamps
  created_at: string;
  updated_at: string;
  last_seen_at: string;
}

// ---------------------------------------------------------------------------
// API response shapes
// ---------------------------------------------------------------------------

export interface NewReleasesSummary {
  enabled: boolean;
  unread_count: number;
  last_scan_at: string | null;
}

export interface NewReleasesListResponse {
  candidates: ReleaseCandidate[];
}

export interface CandidateActionResponse {
  ok: boolean;
  id: number;
  status: CandidateStatus;
}

export interface IgnoreAuthorResponse {
  ok: boolean;
  author_id: number;
  dismissed_count: number;
}
