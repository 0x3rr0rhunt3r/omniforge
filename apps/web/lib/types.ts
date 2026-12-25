/**
 * Mirrors of the API response models.
 *
 * These are hand-written for Phases 1–2 and kept in sync with
 * `apps/api/openapi.json` by review. Generating them with `openapi-typescript`
 * is tracked as a follow-up so the browser build gains no runtime dependency.
 */

export type Losslessness =
  | "lossless"
  | "copy"
  | "no_additional_loss"
  | "lossy"
  | "destructive"
  | "unsupported";

export type CategoryId = "image" | "video" | "audio" | "document" | "archive";

export interface Format {
  id: string;
  label: string;
  kind: "raster" | "vector" | "video" | "audio" | "document" | "archive";
  extensions: string[];
  mimes: string[];
  alpha: boolean;
  animation: boolean;
  available: boolean;
  decode_only: boolean;
  tool: string | null;
  notes: string | null;
}

export interface Category {
  id: CategoryId;
  label: string;
  default_losslessness: Losslessness;
  available?: boolean;
  reason?: string | null;
  formats: Format[];
}

export interface Conversion {
  category: CategoryId;
  source: string;
  target: string;
  losslessness: Losslessness;
  available: boolean;
  requires: string[];
  note: string | null;
}

export interface Preset {
  id: string;
  label: string;
  description: string;
  lossless_only: boolean;
  params: Record<string, Record<string, unknown>>;
}

export interface Limits {
  max_upload_bytes: Partial<Record<CategoryId, number>>;
  max_image_pixels: number;
  max_video_duration_seconds: number;
  max_document_pages: number;
  max_archive_entries: number;
  max_archive_uncompressed_bytes: number;
  session_quota_bytes: number;
  output_ttl_seconds: number;
  chunk_size_bytes: number;
  timeouts_seconds: Record<string, number>;
}

export interface FeatureFlag {
  enabled: boolean;
  reason: string | null;
  adapters: string[];
}

export interface CapabilitiesResponse {
  version: string;
  name: string;
  description: string;
  supported_phase: number;
  categories: Category[];
  presets: Preset[];
  conversions: Conversion[];
  limits: Limits;
  features: {
    downloader: FeatureFlag;
    documents: FeatureFlag;
    archives: FeatureFlag;
  };
  stats: {
    formats_total: number;
    formats_available: number;
    conversions_total: number;
    conversions_available: number;
  };
}

export type JobStatus =
  | "queued"
  | "validating"
  | "running"
  | "verifying"
  | "succeeded"
  | "failed"
  | "canceled"
  | "expired";

export interface ImageProbe {
  format_id: string;
  mime: string;
  width: number;
  height: number;
  mode: string;
  frames: number;
  animated: boolean;
  has_alpha: boolean;
  bit_depth: number;
  has_icc: boolean;
  orientation: number | null;
}

export interface AVStream {
  codec: string;
  codec_long: string;
  width: number | null;
  height: number | null;
  sample_rate: number | null;
  channels: number | null;
  channel_layout: string | null;
  pix_fmt: string | null;
  profile: string | null;
  bit_rate: number | null;
  bits_per_raw_sample: number | null;
  bits_per_sample: number | null;
  sample_fmt: string | null;
}

export interface AVProbe {
  format_id: string;
  mime: string;
  category: "audio" | "video";
  duration_seconds: number;
  size_bytes: number;
  format_name: string;
  has_video: boolean;
  has_audio: boolean;
  video: AVStream[];
  audio: AVStream[];
  subtitle_streams: number;
  chapters: number;
  bit_rate: number | null;
}

export type AssetProbe = ImageProbe | AVProbe;

export interface AssetSummary {
  id: string;
  role: "input" | "output";
  original_filename: string;
  detected_mime: string;
  size_bytes: number;
  sha256: string;
  probe: AssetProbe | null;
  created_at: string;
  expires_at: string | null;
}

export interface SessionInfo {
  csrf_token: string;
  expires_at: string;
  quota_bytes: number;
  used_bytes: number;
  limits: {
    max_upload_bytes: number;
    session_quota_bytes: number;
    chunk_size_bytes: number;
    concurrent_jobs_per_session: number;
    session_jobs_per_day: number;
    uploads_per_hour: number;
  };
}

export interface UploadInit {
  upload_id: string;
  chunk_size: number;
  parts: number;
  expires_at: string;
  limits: { max_bytes: number; chunk_size: number };
}

export interface UploadStatus {
  upload_id: string;
  status: "initiated" | "uploading" | "completed" | "failed" | "expired";
  filename: string;
  chunk_size: number;
  parts_total: number;
  parts_received: number[];
  received_bytes: number;
  expires_at: string;
  asset_id: string | null;
}

export interface UploadComplete {
  asset: AssetSummary;
  detected_format: string;
  mime: string;
}

export interface ConversionPlan {
  category: string;
  source: string;
  target: string;
  preset: string;
  mode: string;
  losslessness: Losslessness;
  warnings: string[];
  save: Record<string, unknown> | null;
  estimated: { duration_ms: number | null; size_bytes: number | null };
}

export interface Job {
  id: string;
  kind: string;
  category: string;
  status: JobStatus;
  progress: number;
  target_format: string | null;
  preset: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  expires_at: string | null;
  error: { code: string; message: string } | null;
  plan: ConversionPlan | null;
  input: AssetSummary | null;
  output: AssetSummary | null;
  result: {
    size_delta_pct: number | null;
    losslessness_achieved: Losslessness | null;
    warnings: string[];
  } | null;
  warnings: string[];
}

export interface JobList {
  items: Job[];
  next_cursor: string | null;
}

export type ReadinessStatus = "ready" | "degraded" | "not_ready";

export interface ReadinessCheck {
  name: string;
  ok: boolean;
  critical: boolean;
  detail: string | null;
  hint: string | null;
}

export interface ReadinessReport {
  status: ReadinessStatus;
  version: string;
  environment: string;
  duration_ms: number;
  checks: ReadinessCheck[];
}
