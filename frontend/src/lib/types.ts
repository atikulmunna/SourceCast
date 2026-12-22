// ── Shared TypeScript types matching backend schemas ──────────────────────────

export interface User {
  id: string;
  email: string;
  name: string | null;
  role: string;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface AuthResponse extends TokenResponse {
  user: User;
}

export interface KnowledgeSpace {
  id: string;
  user_id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProcessingEstimate {
  estimated_seconds: number;
  estimated_label: string;
  is_long_content: boolean;
}

export interface SourcePreview {
  url: string;
  canonical_url: string | null;
  source_type: "youtube" | "podcast" | "audio";
  title: string | null;
  creator_name: string | null;
  thumbnail_url: string | null;
  duration_sec: number | null;
  duration_label: string | null;
  publish_date: string | null;
  language: string | null;
  processing_estimate: ProcessingEstimate | null;
  error: string | null;
}

export interface Source {
  id: string;
  source_type: string;
  source_url: string;
  canonical_url: string | null;
  title: string | null;
  creator_name: string | null;
  thumbnail_url: string | null;
  duration_sec: number | null;
  language: string;
  status: string;
  transcript_status: string;
  indexing_status: string;
  audio_storage_policy: string;
  created_at: string;
  updated_at: string;
}

export interface SourceIngestResponse {
  source: Source;
  job_id: string;
  job_status: string;
}

export interface Job {
  id: string;
  source_id: string | null;
  job_type: string;
  status: string;
  stage: string | null;
  progress: number;
  current_step: string | null;
  estimated_seconds_remaining: number | null;
  heartbeat_at: string | null;
  error_code: string | null;
  error_message: string | null;
  retry_count: number;
  max_retries: number;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  is_retryable: boolean;
}

export interface TranscriptSegment {
  id: string;
  segment_index: number;
  start_time_sec: string;
  end_time_sec: string;
  text: string;
  speaker_label: string | null;
  confidence_score: string | null;
}

export interface TranscriptPage {
  segments: TranscriptSegment[];
  total: number;
  page: number;
  limit: number;
  has_more: boolean;
}

/** How a citation can be played in the page; null when only a link is possible. */
export interface Playback {
  kind: "youtube" | "audio";
  url: string;
}

export interface EvidenceHit {
  chunk_id: string;
  source_id: string;
  space_id: string | null;
  source_title: string | null;
  start_time_sec: string;
  end_time_sec: string;
  excerpt: string;
  score: number;
  confidence_label: "High" | "Medium" | "Low" | string;
  navigation_url: string | null;
  playback: Playback | null;
  /** The model's quote from this passage; null when the answer did not cite it. */
  quote: string | null;
  quote_verified: boolean | null;
  quote_start_sec: string | null;
}

export interface AskQuestionResponse {
  answer: string;
  evidence: EvidenceHit[];
  insufficient_evidence: boolean;
}

export interface SourceComparison {
  source_id: string;
  source_title: string | null;
  evidence: EvidenceHit[];
  insufficient_evidence: boolean;
}

export interface ComparisonResponse {
  topic: string;
  answer: string;
  sources: SourceComparison[];
  insufficient_source_ids: string[];
}

export interface SavedInsight {
  id: string;
  user_id: string;
  space_id: string;
  source_id: string | null;
  evidence_item_id: string | null;
  title: string | null;
  content: string;
  tags: string[];
  created_at: string;
  updated_at: string;
}

export interface ResearchBrief {
  id: string;
  user_id: string;
  space_id: string;
  title: string;
  topic: string | null;
  content_markdown: string | null;
  source_ids: string[];
  status: "READY" | "FAILED";
  created_at: string;
  updated_at: string;
}

export interface ChatSession {
  id: string;
  user_id: string;
  space_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatEvidence {
  id: string;
  message_id: string;
  user_id: string;
  source_id: string | null;
  chunk_id: string | null;
  claim_text: string | null;
  excerpt: string;
  source_title: string | null;
  start_time_sec: string;
  end_time_sec: string;
  relevance_score: string | null;
  confidence_label: "High" | "Medium" | "Low" | "Insufficient";
  created_at: string;
  navigation_url: string | null;
  playback: Playback | null;
  /** The model's quote from this passage; null when the answer did not cite it. */
  quote: string | null;
  quote_verified: boolean | null;
  quote_start_sec: string | null;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  user_id: string;
  role: string;
  content: string;
  sequence_number: number;
  created_at: string;
  evidence: ChatEvidence[];
}

// ── API error shape from FastAPI ───────────────────────────────────────────────
export interface ApiError {
  detail: string | { msg: string; type: string }[];
}

export function getErrorMessage(error: unknown): string {
  if (!error || typeof error !== "object") return "An unexpected error occurred";
  const err = error as {
    code?: string;
    message?: string;
    response?: { status?: number; data?: ApiError | string };
  };
  if (!err.response) {
    if (err.code === "ECONNABORTED") {
      return "The backend took too long to respond. It may still be waking up.";
    }
    if (err.message === "Network Error") {
      return "Could not reach the backend. Check the API URL or wait for the service to wake up.";
    }
  }
  const data = err.response?.data;
  if (typeof data === "string" && data.trim()) return data;
  const detail = typeof data === "object" ? data?.detail : undefined;
  if (!detail) {
    if (err.response?.status === 500) {
      return "The server hit an error while processing this request.";
    }
    return err.message || "An unexpected error occurred";
  }
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join(", ");
  return "An unexpected error occurred";
}
