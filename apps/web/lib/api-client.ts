/**
 * Browser-side API client.
 *
 * Cookies are the credential (anonymous session), so every request uses
 * `credentials: "include"`. State-changing requests also send the CSRF token
 * mirrored in the readable `of_csrf` cookie. The token is returned by
 * `GET /api/v1/session` so the first request does not have to guess it.
 */

import type {
  CapabilitiesResponse,
  Job,
  JobList,
  SessionInfo,
  UploadComplete,
  UploadInit,
  UploadStatus,
} from "./types";

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000"
).replace(/\/$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly field: string | null;
  readonly traceId: string | null;

  constructor(
    message: string,
    options: {
      status: number;
      code: string;
      field?: string | null;
      traceId?: string | null;
    },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
    this.field = options.field ?? null;
    this.traceId = options.traceId ?? null;
  }
}

interface ErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    field?: string | null;
    trace_id?: string | null;
  };
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  csrfToken?: string,
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("accept", "application/json");
  if (init.body !== undefined && !(init.body instanceof Blob)) {
    headers.set("content-type", "application/json");
  }
  if (csrfToken) {
    headers.set("x-csrf-token", csrfToken);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers,
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(`Could not reach the API at ${API_BASE_URL || "this server"}.`, {
      status: 0,
      code: "NETWORK_ERROR",
    });
  }

  if (!response.ok) {
    let envelope: ErrorEnvelope = {};
    try {
      envelope = (await response.json()) as ErrorEnvelope;
    } catch {
      // Non-JSON error bodies (proxy pages) still surface the status code.
    }
    throw new ApiError(envelope.error?.message ?? `Request failed with HTTP ${response.status}.`, {
      status: response.status,
      code: envelope.error?.code ?? "HTTP_ERROR",
      field: envelope.error?.field,
      traceId: envelope.error?.trace_id,
    });
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function fetchCapabilities(): Promise<CapabilitiesResponse> {
  return request<CapabilitiesResponse>("/api/v1/capabilities");
}

export function fetchSession(): Promise<SessionInfo> {
  return request<SessionInfo>("/api/v1/session");
}

export function createUpload(
  file: File,
  csrfToken: string,
): Promise<UploadInit> {
  return request<UploadInit>(
    "/api/v1/uploads/init",
    {
      method: "POST",
      body: JSON.stringify({
        filename: file.name,
        size_bytes: file.size,
        declared_mime: file.type || null,
      }),
    },
    csrfToken,
  );
}

export function putUploadPart(
  uploadId: string,
  index: number,
  chunk: Blob,
  csrfToken: string,
): Promise<{ received_bytes: number; parts_received: number[] }> {
  return request(
    `/api/v1/uploads/${encodeURIComponent(uploadId)}/parts/${index}`,
    { method: "PUT", body: chunk },
    csrfToken,
  );
}

export function fetchUploadStatus(uploadId: string): Promise<UploadStatus> {
  return request<UploadStatus>(
    `/api/v1/uploads/${encodeURIComponent(uploadId)}`,
  );
}

export function completeUpload(
  uploadId: string,
  csrfToken: string,
): Promise<UploadComplete> {
  return request<UploadComplete>(
    `/api/v1/uploads/${encodeURIComponent(uploadId)}/complete`,
    { method: "POST" },
    csrfToken,
  );
}

export function createJob(
  inputAssetId: string,
  options: {
    targetFormat: string;
    preset: string;
    preserveMetadata: boolean;
  },
  csrfToken: string,
): Promise<Job> {
  return request<Job>(
    "/api/v1/jobs",
    {
      method: "POST",
      body: JSON.stringify({
        input_asset_id: inputAssetId,
        target_format: options.targetFormat,
        preset: options.preset,
        options: { preserve_metadata: options.preserveMetadata },
      }),
    },
    csrfToken,
  );
}

export function fetchJob(jobId: string): Promise<Job> {
  return request<Job>(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
}

export function fetchJobs(limit = 12): Promise<JobList> {
  return request<JobList>(`/api/v1/jobs?limit=${limit}`);
}

export function cancelJob(jobId: string, csrfToken: string): Promise<Job> {
  return request<Job>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`,
    { method: "POST" },
    csrfToken,
  );
}

export function retryJob(jobId: string, csrfToken: string): Promise<Job> {
  return request<Job>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/retry`,
    { method: "POST" },
    csrfToken,
  );
}

export function deleteJob(jobId: string, csrfToken: string): Promise<void> {
  return request<void>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}`,
    { method: "DELETE" },
    csrfToken,
  );
}

/** Download through the API so the cookie and the filename are both honoured. */
export async function downloadJobOutput(job: Job): Promise<void> {
  const filename = job.output?.original_filename ?? "output";
  const response = await fetch(
    `${API_BASE_URL}/api/v1/jobs/${encodeURIComponent(job.id)}/download`,
    { credentials: "include", cache: "no-store" },
  );
  if (!response.ok) {
    let envelope: ErrorEnvelope = {};
    try {
      envelope = (await response.json()) as ErrorEnvelope;
    } catch {
      // ignore
    }
    throw new ApiError(envelope.error?.message ?? "The download failed.", {
      status: response.status,
      code: envelope.error?.code ?? "HTTP_ERROR",
    });
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}
