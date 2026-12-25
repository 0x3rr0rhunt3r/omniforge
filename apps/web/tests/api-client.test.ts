import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  cancelJob,
  createJob,
  createUpload,
  deleteJob,
  fetchJobs,
  putUploadPart,
  retryJob,
} from "@/lib/api-client";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function firstCall(mock: ReturnType<typeof vi.fn>): [string, RequestInit] {
  const call = mock.mock.calls[0];
  if (!call) throw new Error("fetch was not called");
  return [String(call[0]), call[1] as RequestInit];
}

describe("browser API client", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("sends cookies and the CSRF token when initialising an upload", async () => {
    const mock = vi.mocked(fetch);
    mock.mockResolvedValueOnce(
      jsonResponse({
        upload_id: "u1",
        chunk_size: 1024,
        parts: 2,
        expires_at: "2026-01-01T00:00:00Z",
        limits: { max_bytes: 1000, chunk_size: 1024 },
      }, 201),
    );
    const file = new File([new Uint8Array([1, 2, 3])], "photo.png", { type: "image/png" });

    const result = await createUpload(file, "csrf-token");

    expect(result.upload_id).toBe("u1");
    const [url, init] = firstCall(mock);
    expect(url).toBe("http://localhost:8000/api/v1/uploads/init");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(init.cache).toBe("no-store");
    expect((init.headers as Headers).get("x-csrf-token")).toBe("csrf-token");
    expect(JSON.parse(String(init.body))).toEqual({
      filename: "photo.png",
      size_bytes: 3,
      declared_mime: "image/png",
    });
  });

  it("uploads a chunk as an opaque blob without inventing a content type", async () => {
    const mock = vi.mocked(fetch);
    mock.mockResolvedValueOnce(jsonResponse({ received_bytes: 1, parts_received: [0] }));

    await putUploadPart("upload-1", 0, new Blob([new Uint8Array([7])]), "csrf-token");

    const [url, init] = firstCall(mock);
    expect(url).toBe("http://localhost:8000/api/v1/uploads/upload-1/parts/0");
    expect(init.method).toBe("PUT");
    expect((init.headers as Headers).get("content-type")).toBeNull();
    expect(init.body).toBeInstanceOf(Blob);
  });

  it("maps the API error envelope to a typed error", async () => {
    const mock = vi.mocked(fetch);
    mock.mockResolvedValueOnce(
      jsonResponse(
        {
          error: {
            code: "FILE_TYPE_REJECTED",
            message: "The file content is not a supported image format.",
            field: "file",
            trace_id: "0123456789abcdef",
          },
        },
        415,
      ),
    );

    await expect(
      createJob("asset-1", { targetFormat: "webp", preset: "balanced", preserveMetadata: false }, "t"),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 415,
      code: "FILE_TYPE_REJECTED",
      field: "file",
      traceId: "0123456789abcdef",
    });
  });

  it("reports a network failure as a distinct code", async () => {
    const mock = vi.mocked(fetch);
    mock.mockRejectedValueOnce(new TypeError("connection refused"));

    const failure = fetchJobs();
    await expect(failure).rejects.toBeInstanceOf(ApiError);
    await expect(failure).rejects.toMatchObject({ code: "NETWORK_ERROR", status: 0 });
  });

  it("passes the conversion options through unchanged", async () => {
    const mock = vi.mocked(fetch);
    mock.mockResolvedValueOnce(jsonResponse({ id: "job-1" }, 202));

    await createJob(
      "asset-9",
      { targetFormat: "avif", preset: "small", preserveMetadata: true },
      "csrf",
    );

    const [, init] = firstCall(mock);
    expect(JSON.parse(String(init.body))).toEqual({
      input_asset_id: "asset-9",
      target_format: "avif",
      preset: "small",
      options: { preserve_metadata: true },
    });
  });

  it("posts a cancellation with the CSRF token", async () => {
    const mock = vi.mocked(fetch);
    mock.mockResolvedValueOnce(jsonResponse({ id: "job-1", status: "canceled" }));

    await cancelJob("job-1", "csrf");

    const [url, init] = firstCall(mock);
    expect(url).toBe("http://localhost:8000/api/v1/jobs/job-1/cancel");
    expect(init.method).toBe("POST");
    expect((init.headers as Headers).get("x-csrf-token")).toBe("csrf");
  });

  it("posts a retry with the CSRF token", async () => {
    const mock = vi.mocked(fetch);
    mock.mockResolvedValueOnce(jsonResponse({ id: "job-1", status: "queued" }));

    await retryJob("job-1", "csrf");

    const [url, init] = firstCall(mock);
    expect(url).toBe("http://localhost:8000/api/v1/jobs/job-1/retry");
    expect(init.method).toBe("POST");
    expect((init.headers as Headers).get("x-csrf-token")).toBe("csrf");
  });

  it("treats 204 No Content as success", async () => {
    const mock = vi.mocked(fetch);
    mock.mockResolvedValueOnce(new Response(null, { status: 204 }));

    await expect(deleteJob("job-1", "csrf")).resolves.toBeUndefined();

    const [url, init] = firstCall(mock);
    expect(url).toBe("http://localhost:8000/api/v1/jobs/job-1");
    expect(init.method).toBe("DELETE");
    expect((init.headers as Headers).get("x-csrf-token")).toBe("csrf");
  });
});
