"use client";

import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileWarning,
  Image as ImageIcon,
  Loader2,
  RotateCcw,
  ShieldCheck,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  ApiError,
  cancelJob,
  completeUpload,
  createJob,
  createUpload,
  deleteJob,
  downloadJobOutput,
  fetchCapabilities,
  fetchJob,
  fetchJobs,
  fetchSession,
  fetchUploadStatus,
  putUploadPart,
  retryJob,
} from "@/lib/api-client";
import { formatBytes, losslessnessLabel } from "@/lib/format";
import type { CapabilitiesResponse, Job, JobStatus, UploadStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const ACTIVE: ReadonlySet<JobStatus> = new Set([
  "queued",
  "validating",
  "running",
  "verifying",
]);

const STATUS_LABEL: Record<JobStatus, string> = {
  queued: "Queued",
  validating: "Validating",
  running: "Converting",
  verifying: "Verifying",
  succeeded: "Done",
  failed: "Failed",
  canceled: "Canceled",
  expired: "Expired",
};

const STATUS_TONE: Record<
  JobStatus,
  "success" | "info" | "warning" | "danger" | "muted"
> = {
  queued: "muted",
  validating: "info",
  running: "info",
  verifying: "info",
  succeeded: "success",
  failed: "danger",
  canceled: "warning",
  expired: "muted",
};

interface PendingUpload {
  file: File;
  uploadId: string;
  chunkSize: number;
  parts: number;
  received: number[];
}

export default function ImageConverterPage() {
  const [capabilities, setCapabilities] = useState<CapabilitiesResponse | null>(null);
  const [capabilityError, setCapabilityError] = useState<string | null>(null);

  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState("webp");
  const [preset, setPreset] = useState("balanced");
  const [preserveMetadata, setPreserveMetadata] = useState(false);

  const [pending, setPending] = useState<PendingUpload | null>(null);
  const [uploadPct, setUploadPct] = useState(0);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [trackedId, setTrackedId] = useState<string | null>(null);
  const [activeJob, setActiveJob] = useState<Job | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);

  const csrfRef = useRef<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const refreshJobs = useCallback(async () => {
    try {
      const list = await fetchJobs();
      setJobs(list.items);
      return list.items;
    } catch {
      return [];
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const document = await fetchCapabilities();
        if (cancelled) return;
        setCapabilities(document);
        const formats = document.categories
          .find((category) => category.id === "image")
          ?.formats.filter((format) => format.available && !format.decode_only);
        setTarget((current) => {
          if (!formats || formats.length === 0) return current;
          if (formats.some((format) => format.id === current)) return current;
          return formats.some((format) => format.id === "webp") ? "webp" : formats[0]!.id;
        });
        setPreset((current) =>
          document.presets.length === 0 || document.presets.some((item) => item.id === current)
            ? current
            : document.presets[0]!.id,
        );
      } catch (error) {
        if (!cancelled) {
          setCapabilityError(
            error instanceof ApiError ? error.message : "The capability document could not be loaded.",
          );
        }
      }

      const list = await refreshJobs();
      if (cancelled) return;
      const running = list.find((job) => ACTIVE.has(job.status));
      if (running) {
        setTrackedId(running.id);
        setActiveJob(running);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshJobs]);

  useEffect(() => {
    if (!trackedId) return;
    let cancelled = false;

    const poll = async () => {
      try {
        const job = await fetchJob(trackedId);
        if (cancelled) return;
        setActiveJob(job);
        setJobs((current) => {
          const next = current.filter((item) => item.id !== job.id);
          return [job, ...next].sort((a, b) => b.created_at.localeCompare(a.created_at));
        });
        if (!ACTIVE.has(job.status)) {
          setTrackedId(null);
          void refreshJobs();
        }
      } catch {
        // A transient poll failure is not fatal; the next tick retries.
      }
    };

    void poll();
    const handle = window.setInterval(() => {
      void poll();
    }, 1500);
    return () => {
      cancelled = true;
      window.clearInterval(handle);
    };
  }, [trackedId, refreshJobs]);

  const imageFormats = useMemo(
    () =>
      capabilities?.categories
        .find((category) => category.id === "image")
        ?.formats.filter((format) => format.available && !format.decode_only) ?? [],
    [capabilities],
  );

  const maxUploadBytes = capabilities?.limits.max_upload_bytes.image ?? null;

  const ensureCsrf = useCallback(async (): Promise<string> => {
    if (csrfRef.current) return csrfRef.current;
    const session = await fetchSession();
    csrfRef.current = session.csrf_token;
    return session.csrf_token;
  }, []);

  const runUpload = useCallback(
    async (selected: File, existing: PendingUpload | null) => {
      setBusy(true);
      setFormError(null);
      setUploadPct(existing ? 5 : 0);

      try {
        const token = await ensureCsrf();
        let upload = existing;

        if (!upload) {
          const initial = await createUpload(selected, token);
          upload = {
            file: selected,
            uploadId: initial.upload_id,
            chunkSize: initial.chunk_size,
            parts: initial.parts,
            received: [],
          };
          setPending(upload);
        }

        const uploaded = new Set(upload.received);
        for (let index = 0; index < upload.parts; index += 1) {
          if (uploaded.has(index)) continue;
          const start = index * upload.chunkSize;
          const end = Math.min(selected.size, start + upload.chunkSize);
          const part = await putUploadPart(
            upload.uploadId,
            index,
            selected.slice(start, end),
            token,
          );
          uploaded.add(index);
          setPending({ ...upload, received: part.parts_received });
          setUploadPct(Math.round(((index + 1) / upload.parts) * 55));
        }

        setUploadPct(55);
        const completed = await completeUpload(upload.uploadId, token);
        setPending(null);
        setUploadPct(60);

        const job = await createJob(
          completed.asset.id,
          { targetFormat: target, preset, preserveMetadata },
          token,
        );
        setActiveJob(job);
        setTrackedId(job.id);
        setJobs((current) => [job, ...current.filter((item) => item.id !== job.id)]);
      } catch (error) {
        const message =
          error instanceof ApiError
            ? `${error.message}${error.traceId ? ` (trace ${error.traceId.slice(0, 8)})` : ""}`
            : "The upload failed unexpectedly.";
        setFormError(message);
      } finally {
        setBusy(false);
      }
    },
    [ensureCsrf, preserveMetadata, preset, target],
  );

  const resume = useCallback(async () => {
    if (!pending) return;
    setBusy(true);
    setFormError(null);
    try {
      const status: UploadStatus = await fetchUploadStatus(pending.uploadId);
      if (status.status === "completed" && status.asset_id) {
        const token = await ensureCsrf();
        const job = await createJob(
          status.asset_id,
          { targetFormat: target, preset, preserveMetadata },
          token,
        );
        setPending(null);
        setActiveJob(job);
        setTrackedId(job.id);
        setJobs((current) => [job, ...current.filter((item) => item.id !== job.id)]);
        return;
      }
      if (status.status === "expired" || status.status === "failed") {
        setPending(null);
        setFormError("That upload expired. Choose the file again to start over.");
        return;
      }
      const next = { ...pending, received: status.parts_received };
      setPending(next);
      setBusy(false);
      await runUpload(pending.file, next);
    } catch (error) {
      setFormError(error instanceof ApiError ? error.message : "The upload could not be resumed.");
    } finally {
      setBusy(false);
    }
  }, [ensureCsrf, pending, preserveMetadata, preset, runUpload, target]);

  const discardPending = () => {
    setPending(null);
    setUploadPct(0);
    setFormError(null);
  };

  const onChooseFile = (chosen: File | null) => {
    setFormError(null);
    setPending(null);
    setUploadPct(0);
    if (!chosen) {
      setFile(null);
      return;
    }
    if (maxUploadBytes !== null && chosen.size > maxUploadBytes) {
      setFile(null);
      setFormError(`This instance accepts images up to ${formatBytes(maxUploadBytes, 0)}.`);
      return;
    }
    setFile(chosen);
  };

  const onDelete = async (job: Job) => {
    if (!window.confirm(`Delete this job and its files?`)) return;
    try {
      const token = await ensureCsrf();
      await deleteJob(job.id, token);
      setJobs((current) => current.filter((item) => item.id !== job.id));
      if (activeJob?.id === job.id) setActiveJob(null);
    } catch (error) {
      setFormError(error instanceof ApiError ? error.message : "The job could not be deleted.");
    }
  };

  const onCancel = async (job: Job) => {
    if (!window.confirm("Cancel this job? The upload stays available for a new attempt.")) return;
    try {
      const token = await ensureCsrf();
      const updated = await cancelJob(job.id, token);
      setActiveJob(updated);
      setTrackedId(null);
      setJobs((current) =>
        current.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (error) {
      setFormError(error instanceof ApiError ? error.message : "The job could not be canceled.");
    }
  };

  const onRetry = async (job: Job) => {
    setFormError(null);
    try {
      const token = await ensureCsrf();
      const updated = await retryJob(job.id, token);
      setActiveJob(updated);
      setTrackedId(updated.id);
      setJobs((current) => {
        const next = current.filter((item) => item.id !== updated.id);
        return [updated, ...next].sort((a, b) => b.created_at.localeCompare(a.created_at));
      });
    } catch (error) {
      setFormError(error instanceof ApiError ? error.message : "The job could not be retried.");
    }
  };

  const onDownload = async (job: Job) => {
    try {
      await downloadJobOutput(job);
    } catch (error) {
      setFormError(error instanceof ApiError ? error.message : "The download failed.");
    }
  };

  const uploadProgress = Math.min(55, Math.max(0, uploadPct));
  const jobProgress =
    activeJob && activeJob.status !== "queued" ? Math.max(0, activeJob.progress) : 0;
  const pendingProgress = pending
    ? 5 + Math.round((pending.received.length / Math.max(1, pending.parts)) * 50)
    : 0;
  const overallProgress = busy
    ? uploadProgress
    : pending
      ? pendingProgress
      : activeJob && ACTIVE.has(activeJob.status)
        ? Math.max(60, jobProgress)
        : activeJob?.status === "succeeded"
          ? 100
          : 0;

  return (
    <div className="flex min-h-dvh flex-col">
      <Header apiOnline={capabilities !== null && capabilityError === null} />

      <main className="mx-auto w-full max-w-6xl flex-1 space-y-6 px-3 py-6 sm:space-y-8 sm:px-4 sm:py-10">
        <div className="space-y-2.5 sm:space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <Badge tone="info">Image converter</Badge>
            <Link
              href="/"
              className="text-xs text-muted-foreground underline-offset-4 hover:underline"
            >
              Back to dashboard
            </Link>
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-balance sm:text-4xl">
            Image converter
          </h1>
          <p className="max-w-2xl text-sm text-muted-foreground sm:text-base">
            Files are uploaded in chunks, validated from their bytes — not their names — and
            converted in an isolated worker process. Every job is planned first, so the
            losslessness class and its caveats are visible before processing starts.
          </p>
        </div>

        {capabilityError ? (
          <Card className="border-danger/30">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-danger">
                <FileWarning className="size-4" aria-hidden="true" />
                The API is not reachable
              </CardTitle>
              <CardDescription>{capabilityError}</CardDescription>
            </CardHeader>
          </Card>
        ) : null}

        <div className="grid items-start gap-6 lg:grid-cols-[1.05fr_0.95fr]">
          <Card>
            <CardHeader>
              <CardTitle>Choose an image</CardTitle>
              <CardDescription>
                {maxUploadBytes
                  ? `PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP, ICO and HEIC up to ${formatBytes(maxUploadBytes, 0)}.`
                  : "Formats and limits are read from the capability document."}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*,.heic,.heif"
                className="sr-only"
                aria-label="Image file"
                onChange={(event) => onChooseFile(event.target.files?.[0] ?? null)}
              />

              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  onChooseFile(event.dataTransfer.files?.[0] ?? null);
                }}
                className={cn(
                  "flex w-full flex-col items-center justify-center gap-3 rounded-card border border-dashed px-4 py-7 text-center transition-colors sm:px-6 sm:py-9",
                  file
                    ? "border-primary/40 bg-primary/5"
                    : "border-border bg-muted/40 hover:bg-muted active:bg-muted",
                )}
              >
                <span className="grid size-11 place-items-center rounded-full bg-card text-muted-foreground">
                  {file ? (
                    <ImageIcon className="size-5" aria-hidden="true" />
                  ) : (
                    <UploadCloud className="size-5" aria-hidden="true" />
                  )}
                </span>
                {file ? (
                  <span className="space-y-1">
                    <span className="block text-sm font-medium break-all">{file.name}</span>
                    <span className="block text-xs text-muted-foreground">
                      {formatBytes(file.size, 1)} · click or drop to replace
                    </span>
                  </span>
                ) : (
                  <span className="space-y-1">
                    <span className="block text-sm font-medium">Drag &amp; drop or choose a file</span>
                    <span className="block text-xs text-muted-foreground">
                      Chunked upload with resume for large files
                    </span>
                  </span>
                )}
              </button>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="space-y-1.5 text-sm">
                  <span className="text-xs font-medium text-muted-foreground">Convert to</span>
                  <select
                    value={target}
                    onChange={(event) => setTarget(event.target.value)}
                    className="h-11 w-full rounded-lg border border-border bg-card px-3 text-base sm:h-10 sm:text-sm"
                  >
                    {imageFormats.map((format) => (
                      <option key={format.id} value={format.id}>
                        {format.label}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1.5 text-sm">
                  <span className="text-xs font-medium text-muted-foreground">Preset</span>
                  <select
                    value={preset}
                    onChange={(event) => setPreset(event.target.value)}
                    className="h-11 w-full rounded-lg border border-border bg-card px-3 text-base sm:h-10 sm:text-sm"
                  >
                    {(capabilities?.presets ?? []).map((item) => (
                      <option key={item.id} value={item.id} title={item.description}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg bg-muted px-3 py-3 text-sm">
                <input
                  type="checkbox"
                  checked={preserveMetadata}
                  onChange={(event) => setPreserveMetadata(event.target.checked)}
                  className="mt-0.5 size-5 shrink-0 accent-[var(--primary)] sm:size-4"
                />
                <span>
                  <span className="font-medium">Keep EXIF/GPS metadata</span>
                  <span className="mt-0.5 block text-xs text-muted-foreground">
                    Off by default: metadata can identify you. ICC colour profiles are always kept.
                  </span>
                </span>
              </label>

              {formError ? (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-lg border border-danger/30 bg-danger/8 px-3 py-2.5 text-sm"
                >
                  <AlertTriangle className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden="true" />
                  <span>{formError}</span>
                </div>
              ) : null}

              {busy || pending ? (
                <div className="space-y-2">
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>
                      {busy ? (uploadPct < 55 ? "Uploading chunks" : "Starting conversion") : "Upload paused"}
                    </span>
                    <span className="tabular-nums">{Math.round(overallProgress)}%</span>
                  </div>
                  <div
                    role="progressbar"
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={Math.round(overallProgress)}
                    className="h-2 overflow-hidden rounded-full bg-muted"
                  >
                    <div
                      className="h-full rounded-full bg-primary transition-[width]"
                      style={{ width: `${overallProgress}%` }}
                    />
                  </div>
                </div>
              ) : null}

              <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
                <Button
                  className="w-full sm:w-auto"
                  onClick={() => file && void runUpload(file, null)}
                  disabled={!file || busy || capabilities === null}
                >
                  {busy ? (
                    <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                  ) : (
                    <UploadCloud className="size-4" aria-hidden="true" />
                  )}
                  {busy ? "Working…" : "Upload & convert"}
                </Button>

                {pending && !busy ? (
                  <>
                    <Button variant="outline" onClick={() => void resume()}>
                      <RotateCcw className="size-4" aria-hidden="true" />
                      Resume upload
                    </Button>
                    <Button variant="ghost" onClick={discardPending}>
                      <X className="size-4" aria-hidden="true" />
                      Start over
                    </Button>
                  </>
                ) : null}
              </div>

              {pending && !busy ? (
                <p className="text-xs text-muted-foreground">
                  {pending.received.length} of {pending.parts} chunks are already stored. Resuming
                  never re-sends them.
                </p>
              ) : null}
            </CardContent>
          </Card>

          <div className="space-y-6">
            {activeJob ? (
              <CurrentJob
                job={activeJob}
                onDownload={() => void onDownload(activeJob)}
                onDelete={() => void onDelete(activeJob)}
                onCancel={() => void onCancel(activeJob)}
                onRetry={() => void onRetry(activeJob)}
              />
            ) : (
              <Card>
                <CardHeader>
                  <CardTitle>Nothing running</CardTitle>
                  <CardDescription>
                    Pick a file and a target format. The plan, progress and result appear here.
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <div className="flex items-start gap-2 rounded-lg bg-muted px-3 py-2.5 text-xs text-muted-foreground">
                    <ShieldCheck className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                    <p>
                      The worker re-derives the plan from the capability document. A stale or
                      tampered stored plan cannot loosen the policy.
                    </p>
                  </div>
                </CardContent>
              </Card>
            )}

            <Card>
              <CardHeader>
                <CardTitle>This session</CardTitle>
                <CardDescription>
                  Recent jobs. Downloads and deletion are scoped to this anonymous session.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {jobs.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No jobs yet.</p>
                ) : (
                  jobs.map((job) => (
                    <JobRow
                      key={job.id}
                      job={job}
                      current={job.id === activeJob?.id}
                      onSelect={() => {
                        setActiveJob(job);
                        if (ACTIVE.has(job.status)) setTrackedId(job.id);
                      }}
                      onDownload={() => void onDownload(job)}
                      onDelete={() => void onDelete(job)}
                      onRetry={() => void onRetry(job)}
                    />
                  ))
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      </main>

      <Footer />
    </div>
  );
}

function CurrentJob({
  job,
  onDownload,
  onDelete,
  onCancel,
  onRetry,
}: {
  job: Job;
  onDownload: () => void;
  onDelete: () => void;
  onCancel: () => void;
  onRetry: () => void;
}) {
  const plan = job.plan;
  const terminal = !ACTIVE.has(job.status);

  return (
    <Card>
      <CardHeader className="gap-2">
        <div className="flex items-center justify-between gap-3">
          <CardTitle className="truncate">
            {job.input?.original_filename ?? "Conversion"}
          </CardTitle>
          <Badge tone={STATUS_TONE[job.status]}>{STATUS_LABEL[job.status]}</Badge>
        </div>
        <CardDescription>
          {job.plan
            ? `${job.plan.source.toUpperCase()} → ${job.plan.target.toUpperCase()} · ${losslessnessLabel(job.plan.losslessness)}`
            : "Planned by the worker."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {ACTIVE.has(job.status) ? (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>{STATUS_LABEL[job.status]}</span>
              <span className="tabular-nums">{job.progress}%</span>
            </div>
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={job.progress}
              className="h-2 overflow-hidden rounded-full bg-muted"
            >
              <div
                className="h-full rounded-full bg-primary transition-[width]"
                style={{ width: `${job.progress}%` }}
              />
            </div>
            {job.status === "queued" ? (
              <p className="text-xs text-muted-foreground">
                Waiting for a worker. If the broker is offline, this job stays queued until it is
                reachable; progress is never invented.
              </p>
            ) : null}
            <div className="flex justify-end">
              <Button size="sm" variant="outline" onClick={onCancel}>
                <X className="size-4" aria-hidden="true" />
                Cancel job
              </Button>
            </div>
          </div>
        ) : null}

        {job.warnings.length > 0 ? (
          <ul className="space-y-1 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2.5 text-xs text-warning">
            {job.warnings.map((warning) => (
              <li key={warning} className="flex gap-2">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                <span>{warning}</span>
              </li>
            ))}
          </ul>
        ) : null}

        {job.error ? (
          <div className="rounded-lg border border-danger/30 bg-danger/8 px-3 py-2.5 text-sm">
            <p className="font-medium text-danger">{job.error.code}</p>
            <p className="text-muted-foreground">{job.error.message}</p>
          </div>
        ) : null}

        {plan && plan.warnings.length > 0 ? (
          <ul className="space-y-1 rounded-lg bg-warning/10 px-3 py-2.5 text-xs text-warning">
            {plan.warnings.map((warning) => (
              <li key={warning} className="flex gap-2">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                <span>{warning}</span>
              </li>
            ))}
          </ul>
        ) : null}

        {job.result ? (
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div>
              <dt className="text-xs text-muted-foreground">Size change</dt>
              <dd className="font-semibold tabular-nums">
                {job.result.size_delta_pct === null
                  ? "—"
                  : `${job.result.size_delta_pct > 0 ? "+" : ""}${job.result.size_delta_pct.toFixed(1)}%`}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Losslessness</dt>
              <dd className="font-semibold">
                {job.result.losslessness_achieved
                  ? losslessnessLabel(job.result.losslessness_achieved)
                  : "—"}
              </dd>
            </div>
          </dl>
        ) : null}

        {job.output ? (
          <p className="flex items-center gap-2 text-xs text-muted-foreground">
            <CheckCircle2 className="size-3.5 text-success" aria-hidden="true" />
            {job.output.original_filename} · {formatBytes(job.output.size_bytes)}
          </p>
        ) : null}

        {terminal ? (
          <div className="flex flex-wrap gap-2">
            {job.status === "succeeded" ? (
              <Button size="sm" className="flex-1 sm:flex-none" onClick={onDownload}>
                <Download className="size-4" aria-hidden="true" />
                Download
              </Button>
            ) : null}
            {job.status === "failed" ? (
              <Button size="sm" variant="outline" className="flex-1 sm:flex-none" onClick={onRetry}>
                <RotateCcw className="size-4" aria-hidden="true" />
                Retry job
              </Button>
            ) : null}
            <Button size="sm" variant="outline" className="flex-1 sm:flex-none" onClick={onDelete}>
              <Trash2 className="size-4" aria-hidden="true" />
              Delete job
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function JobRow({
  job,
  current,
  onSelect,
  onDownload,
  onDelete,
  onRetry,
}: {
  job: Job;
  current: boolean;
  onSelect: () => void;
  onDownload: () => void;
  onDelete: () => void;
  onRetry: () => void;
}) {
  const active = ACTIVE.has(job.status);
  const plan = job.plan;

  return (
    <div
      className={cn(
        "rounded-lg border px-3 py-2.5 text-sm",
        current ? "border-primary/40 bg-primary/5" : "border-border",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <button type="button" onClick={onSelect} className="min-w-0 flex-1 text-left">
          <span className="block truncate font-medium">
            {job.input?.original_filename ?? job.id.slice(0, 8)}
          </span>
          <span className="mt-0.5 block truncate text-xs text-muted-foreground">
            {plan ? `${plan.source.toUpperCase()} → ${plan.target.toUpperCase()}` : "convert"}
            {plan ? ` · ${losslessnessLabel(plan.losslessness)}` : ""}
          </span>
        </button>
        <Badge tone={STATUS_TONE[job.status]}>{STATUS_LABEL[job.status]}</Badge>
      </div>

      {active ? (
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted">
          <div
            className="h-full rounded-full bg-primary transition-[width]"
            style={{ width: `${job.progress}%` }}
          />
        </div>
      ) : (
        <div className="mt-2 flex items-center gap-2">
          {job.status === "succeeded" ? (
            <Button size="sm" variant="ghost" onClick={onDownload}>
              <Download className="size-3.5" aria-hidden="true" />
              Download
            </Button>
          ) : null}
          {job.status === "failed" ? (
            <Button size="sm" variant="ghost" onClick={onRetry}>
              <RotateCcw className="size-3.5" aria-hidden="true" />
              Retry
            </Button>
          ) : null}
          <Button size="sm" variant="ghost" onClick={onDelete}>
            <Trash2 className="size-3.5" aria-hidden="true" />
            Delete
          </Button>
        </div>
      )}
    </div>
  );
}
