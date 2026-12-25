import type { CapabilitiesResponse, ReadinessReport } from "./types";

export type CapabilitiesResult =
  | { ok: true; data: CapabilitiesResponse }
  | { ok: false; reason: string };

export type ReadinessResult =
  | { ok: true; data: ReadinessReport; httpStatus: number }
  | { ok: false; reason: string };

const API_BASE_URL = process.env.API_BASE_URL ?? "http://localhost:8000";

/**
 * Fetch the capability document on the server.
 *
 * Failure is a first-class state: the dashboard renders an actionable offline
 * panel instead of throwing. The request is time-boxed so a hung API cannot
 * hold a page render open.
 */
export async function fetchCapabilities(fresh = false): Promise<CapabilitiesResult> {
  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/capabilities`, {
      headers: { accept: "application/json" },
      ...(fresh ? { cache: "no-store" as const } : { next: { revalidate: 60 } }),
      signal: AbortSignal.timeout(4_000),
    });

    if (!response.ok) {
      return { ok: false, reason: `API responded with HTTP ${response.status}` };
    }

    return { ok: true, data: (await response.json()) as CapabilitiesResponse };
  } catch {
    return { ok: false, reason: `Could not reach the API at ${API_BASE_URL}` };
  }
}

/**
 * Fetch dependency readiness on the server.
 *
 * A 503 is still a useful readiness report, so its JSON body is parsed rather
 * than treated as an unreachable API. Only a transport failure is "offline".
 */
export async function fetchReadiness(): Promise<ReadinessResult> {
  try {
    const response = await fetch(`${API_BASE_URL}/health/ready`, {
      headers: { accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(6_000),
    });
    const data = (await response.json()) as ReadinessReport;
    return { ok: true, data, httpStatus: response.status };
  } catch {
    return { ok: false, reason: `Could not reach the API at ${API_BASE_URL}` };
  }
}

export function apiDocsUrl(): string {
  return `${API_BASE_URL.replace(/\/$/, "")}/docs`;
}

export function apiBaseUrl(): string {
  return API_BASE_URL.replace(/\/$/, "");
}
