import { readFile } from "node:fs/promises";
import path from "node:path";

import { CircleAlert, CircleDashed, ExternalLink, ShieldAlert } from "lucide-react";
import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import { notFound } from "next/navigation";

import { RefreshStatusButton } from "@/app/dev/refresh-button";
import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { apiBaseUrl, apiDocsUrl, fetchCapabilities, fetchReadiness } from "@/lib/api";
import {
  FEATURES,
  LIMITATIONS,
  type DevFeature,
  type FeatureState,
} from "@/lib/dev-inventory";
import type { ReadinessCheck } from "@/lib/types";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Development status",
  robots: { index: false, follow: false },
};

type CheckStatus = "passed" | "failed" | "warning" | "not-run" | "blocked";

interface VerificationCheck {
  id: string;
  label: string;
  status: CheckStatus;
  command: string;
  result: string;
  ran_at: string | null;
}

interface VerificationSnapshot {
  recorded_at: string;
  scope: string;
  note: string;
  checks: VerificationCheck[];
}

const FEATURE_META: Record<FeatureState, { label: string; tone: "success" | "warning" | "danger" | "muted" | "info" }> = {
  implemented: { label: "Implemented", tone: "success" },
  partial: { label: "Partial", tone: "warning" },
  blocked: { label: "Blocked", tone: "danger" },
  "not-implemented": { label: "Not implemented", tone: "muted" },
  unverified: { label: "Unverified", tone: "info" },
};

const CHECK_META: Record<CheckStatus, { label: string; tone: "success" | "warning" | "danger" | "muted" }> = {
  passed: { label: "Passed", tone: "success" },
  warning: { label: "Warning", tone: "warning" },
  failed: { label: "Failed", tone: "danger" },
  blocked: { label: "Blocked", tone: "danger" },
  "not-run": { label: "Not run", tone: "muted" },
};

const CHECK_LABELS: Record<string, string> = {
  database: "PostgreSQL",
  storage: "Storage",
  disk_space: "Disk space",
  broker: "Queue broker",
  capabilities: "Capabilities",
  ffmpeg: "FFmpeg / ffprobe",
};

async function readVerification(): Promise<VerificationSnapshot | null> {
  try {
    const raw = await readFile(path.join(process.cwd(), "data", "dev-verification.json"), "utf8");
    return JSON.parse(raw) as VerificationSnapshot;
  } catch {
    return null;
  }
}

function serviceStatus(check: ReadinessCheck): "ok" | "warn" | "fail" {
  if (check.ok) return "ok";
  return check.critical ? "fail" : "warn";
}

export default async function DevStatusPage() {
  const requestHeaders = await headers();
  const host = (requestHeaders.get("host") ?? "").toLowerCase();
  const loopback = /^(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/.test(host);
  const enabled =
    process.env.NODE_ENV !== "production" &&
    process.env.NEXT_PUBLIC_OMNIFORGE_DEV_DASHBOARD === "1" &&
    loopback;

  // This page intentionally shows repository-relative source paths. Refuse to
  // render it for a non-loopback host, even in development.
  if (!enabled) notFound();

  const [readiness, capabilities, verification] = await Promise.all([
    fetchReadiness(),
    fetchCapabilities(true),
    readVerification(),
  ]);

  const apiOnline = readiness.ok;
  const checks = readiness.ok ? readiness.data.checks : [];
  const broker = checks.find((check) => check.name === "broker");
  const readinessStatus = readiness.ok ? readiness.data.status : "not_ready";

  const services: {
    name: string;
    status: "ok" | "warn" | "fail" | "unknown";
    detail: string;
    hint?: string | null;
    required?: boolean;
  }[] = [
    {
      name: "Web (Next.js)",
      status: "ok",
      detail: "This page rendered from the local Next.js development server.",
      required: true,
    },
    {
      name: "API",
      status: apiOnline ? "ok" : "fail",
      detail: readiness.ok
        ? `${readiness.data.status} · v${readiness.data.version} · ${readiness.data.environment} · ${readiness.data.duration_ms} ms`
        : readiness.reason,
      hint: apiOnline ? null : "Start the API on 127.0.0.1:8000.",
      required: true,
    },
    ...checks.map((check) => ({
      name: CHECK_LABELS[check.name] ?? check.name,
      status: serviceStatus(check),
      detail: check.detail ?? (check.ok ? "OK" : "Unavailable"),
      hint: check.hint,
      required: check.critical,
    })),
    {
      name: "Worker",
      status: broker?.ok ? "unknown" : "fail",
      detail: broker?.ok
        ? "The broker is reachable, but no worker heartbeat endpoint exists. Check the arq process and job rows."
        : "Not observable and cannot run without a queue broker.",
      hint: broker?.ok ? null : "Start Valkey/Redis, then run the arq worker.",
      required: false,
    },
  ];

  const counts = {
    implemented: FEATURES.filter((feature) => feature.state === "implemented").length,
    partial: FEATURES.filter((feature) => feature.state === "partial").length,
    blocked: FEATURES.filter((feature) => feature.state === "blocked").length,
    notImplemented: FEATURES.filter((feature) => feature.state === "not-implemented").length,
    unverified: FEATURES.filter((feature) => feature.state === "unverified").length,
  };

  return (
    <div className="flex min-h-dvh flex-col">
      <Header apiOnline={apiOnline} />

      <main className="mx-auto w-full max-w-6xl flex-1 space-y-10 px-4 py-10">
        <section className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="warning">Local development only</Badge>
              <Badge tone={readinessStatus === "ready" ? "success" : readinessStatus === "degraded" ? "warning" : "danger"}>
                Readiness: {readinessStatus.replace("_", " ")}
              </Badge>
            </div>
            <h1 className="text-3xl font-semibold tracking-tight">Build status</h1>
            <p className="max-w-3xl text-sm text-muted-foreground">
              Live dependency checks, the feature inventory, recorded verification evidence and the
              files to edit for each area. This page is for loopback development only and exposes no
              write endpoint, credentials or absolute paths.
            </p>
          </div>
          <RefreshStatusButton />
        </section>

        <Card className="border-primary/25 bg-primary/5">
          <CardContent className="flex flex-col gap-2 p-4 text-sm sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-1">
              <p>
                <span className="font-medium">Live snapshot:</span>{" "}
                <time dateTime={new Date().toISOString()}>{new Date().toLocaleString()}</time>
              </p>
              <p className="text-xs text-muted-foreground">
                Contract:{" "}
                {capabilities.ok
                  ? `v${capabilities.data.version} · ${capabilities.data.stats.formats_available}/${capabilities.data.stats.formats_total} formats usable · ${capabilities.data.stats.conversions_available} conversion paths`
                  : capabilities.reason}
              </p>
            </div>
            <p className="text-xs text-muted-foreground">
              Refresh re-runs the readiness probe and re-reads the verification file. It does not
              run tests.
            </p>
          </CardContent>
        </Card>

        <section aria-labelledby="services-heading" className="space-y-4">
          <div>
            <h2 id="services-heading" className="text-lg font-semibold tracking-tight">
              Services
            </h2>
            <p className="text-sm text-muted-foreground">
              Required checks fail closed. Optional checks show a degraded API, not a false “ready”.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {services.map((service) => (
              <ServiceCard key={service.name} {...service} />
            ))}
          </div>
        </section>

        <section aria-labelledby="navigate-heading" className="space-y-4">
          <div>
            <h2 id="navigate-heading" className="text-lg font-semibold tracking-tight">
              Open and inspect
            </h2>
            <p className="text-sm text-muted-foreground">
              These are the real application screens and API documents, not mock previews.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <NavCard title="Dashboard" href="/" description="Capabilities, limits and tool entry points." />
            <NavCard
              title="Image converter"
              href="/convert/image"
              description="Upload, plan, queue and download an image job."
            />
            <NavCard
              title="Audio converter"
              href="/convert/audio"
              description="Upload, plan, queue and download an audio job."
            />
            <NavCard
              title="Video converter"
              href="/convert/video"
              description="Remux or transcode an uploaded video."
            />
            <NavCard
              title="API docs"
              href={apiDocsUrl()}
              description="Interactive OpenAPI documentation on the API process."
              external
            />
            <NavCard
              title="Readiness JSON"
              href={`${apiBaseUrl()}/health/ready`}
              description="The raw dependency report used above."
              external
            />
          </div>
        </section>

        <section aria-labelledby="features-heading" className="space-y-4">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h2 id="features-heading" className="text-lg font-semibold tracking-tight">
                Feature inventory
              </h2>
              <p className="text-sm text-muted-foreground">
                Status is based on implementation and evidence, not on the presence of a file.
              </p>
            </div>
            <p className="text-xs text-muted-foreground">
              {counts.implemented} implemented · {counts.partial} partial · {counts.blocked} blocked ·{" "}
              {counts.unverified} unverified · {counts.notImplemented} not implemented
            </p>
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            {FEATURES.map((feature) => (
              <FeatureCard key={feature.id} feature={feature} />
            ))}
          </div>
        </section>

        <section aria-labelledby="verification-heading" className="space-y-4">
          <div>
            <h2 id="verification-heading" className="text-lg font-semibold tracking-tight">
              Verification evidence
            </h2>
            <p className="text-sm text-muted-foreground">
              A recorded snapshot, not a claim that every check was rerun most recently. The scope
              and timestamp are shown with every entry.
            </p>
          </div>

          {verification ? (
            <Card>
              <CardHeader className="gap-2">
                <CardTitle className="text-sm">Last recorded run</CardTitle>
                <CardDescription>
                  <time dateTime={verification.recorded_at}>{verification.recorded_at}</time> ·{" "}
                  {verification.scope}
                </CardDescription>
                <p className="text-xs text-muted-foreground">{verification.note}</p>
              </CardHeader>
              <CardContent>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <caption className="sr-only">Recorded verification checks</caption>
                    <thead>
                      <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                        <th scope="col" className="py-2 pr-4 font-medium">Check</th>
                        <th scope="col" className="py-2 pr-4 font-medium">Status</th>
                        <th scope="col" className="py-2 pr-4 font-medium">Command</th>
                        <th scope="col" className="py-2 font-medium">Result</th>
                      </tr>
                    </thead>
                    <tbody>
                      {verification.checks.map((check) => {
                        const meta = CHECK_META[check.status];
                        return (
                          <tr key={check.id} className="border-b border-border/60 align-top last:border-0">
                            <th scope="row" className="py-3 pr-4 text-left font-medium">
                              {check.label}
                              {check.ran_at ? (
                                <span className="mt-1 block font-normal text-xs text-muted-foreground">
                                  {check.ran_at}
                                </span>
                              ) : null}
                            </th>
                            <td className="py-3 pr-4">
                              <Badge tone={meta.tone}>{meta.label}</Badge>
                            </td>
                            <td className="max-w-56 py-3 pr-4 font-mono text-xs text-muted-foreground">
                              {check.command}
                            </td>
                            <td className="py-3 text-muted-foreground">{check.result}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>
          ) : (
            <Card className="border-warning/30 bg-warning/5">
              <CardContent className="flex items-start gap-2 p-4 text-sm">
                <CircleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
                <p>
                  No verification snapshot could be read from{" "}
                  <code className="font-mono text-xs">apps/web/data/dev-verification.json</code>. The
                  live service status above still works; test evidence is unavailable.
                </p>
              </CardContent>
            </Card>
          )}
        </section>

        <section aria-labelledby="limitations-heading" className="space-y-4">
          <div>
            <h2 id="limitations-heading" className="text-lg font-semibold tracking-tight">
              Known limitations
            </h2>
            <p className="text-sm text-muted-foreground">
              Scope and security limits that matter when reviewing this preview.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {LIMITATIONS.map((limitation) => (
              <Card key={limitation.id}>
                <CardHeader className="gap-2">
                  <div className="flex items-center justify-between gap-3">
                    <CardTitle className="text-sm">{limitation.title}</CardTitle>
                    <Badge tone={limitation.kind === "security" ? "danger" : "muted"}>
                      {limitation.kind}
                    </Badge>
                  </div>
                  <CardDescription>{limitation.detail}</CardDescription>
                </CardHeader>
              </Card>
            ))}
          </div>
        </section>

        <section aria-labelledby="editing-heading" className="space-y-4">
          <div>
            <h2 id="editing-heading" className="text-lg font-semibold tracking-tight">
              Editing guide
            </h2>
            <p className="text-sm text-muted-foreground">
              Edit these files in your normal editor and let Next.js hot-reload them. There is no
              browser source editor or arbitrary file-write endpoint.
            </p>
          </div>
          <Card>
            <CardContent className="grid gap-4 p-5 text-sm sm:grid-cols-2">
              <EditRow
                label="Dashboard page"
                file="apps/web/app/page.tsx"
                note="Hero, runtime contract, limits and quick actions."
              />
              <EditRow
                label="Image converter"
                file="apps/web/app/convert/image/page.tsx"
                note="Upload flow, job states, downloads and deletes."
              />
              <EditRow
                label="Browser API client"
                file="apps/web/lib/api-client.ts"
                note="Fetch calls, CSRF header and typed errors."
              />
              <EditRow
                label="Capability policy"
                file="apps/api/capabilities.yaml"
                note="Formats, presets, limits and availability."
              />
              <EditRow
                label="Upload API"
                file="apps/api/app/api/uploads.py"
                note="Chunk validation, assembly, quota and cleanup."
              />
              <EditRow
                label="Jobs API"
                file="apps/api/app/api/jobs.py"
                note="Create, list, cancel, retry, SSE, download, delete."
              />
              <EditRow
                label="Worker"
                file="apps/api/app/worker/main.py"
                note="Execution, retries, expiry sweep and reconcile loop."
              />
              <EditRow
                label="This dashboard"
                file="apps/web/app/dev/page.tsx"
                note="Add or correct feature and evidence entries."
              />
            </CardContent>
          </Card>
        </section>
      </main>

      <Footer />
    </div>
  );
}

function ServiceCard({
  name,
  status,
  detail,
  hint,
  required,
}: {
  name: string;
  status: "ok" | "warn" | "fail" | "unknown";
  detail: string;
  hint?: string | null;
  required?: boolean;
}) {
  const meta = {
    ok: { tone: "success" as const, label: "Online" },
    warn: { tone: "warning" as const, label: "Degraded" },
    fail: { tone: "danger" as const, label: "Offline" },
    unknown: { tone: "muted" as const, label: "Unknown" },
  }[status];

  return (
    <Card>
      <CardHeader className="gap-2">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="text-sm">{name}</CardTitle>
          <Badge tone={meta.tone}>{meta.label}</Badge>
        </div>
        <CardDescription>{detail}</CardDescription>
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          {required ? (
            <span className="inline-flex items-center gap-1">
              <ShieldAlert className="size-3" aria-hidden="true" />
              Required
            </span>
          ) : (
            <span className="inline-flex items-center gap-1">
              <CircleDashed className="size-3" aria-hidden="true" />
              Optional / unprobed
            </span>
          )}
        </div>
        {hint ? <p className="text-xs text-warning">{hint}</p> : null}
      </CardHeader>
    </Card>
  );
}

function NavCard({
  title,
  href,
  description,
  external = false,
}: {
  title: string;
  href: string;
  description: string;
  external?: boolean;
}) {
  const content = (
    <>
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">{title}</span>
        {external ? <ExternalLink className="size-3.5 text-muted-foreground" aria-hidden="true" /> : null}
      </div>
      <span className="mt-1 block text-xs text-muted-foreground">{description}</span>
    </>
  );

  return (
    <Card className="transition-colors hover:bg-muted/40">
      <CardContent className="p-4 text-sm">
        {external ? (
          <a href={href} className="block">
            {content}
          </a>
        ) : (
          <Link href={href} className="block">
            {content}
          </Link>
        )}
      </CardContent>
    </Card>
  );
}

function FeatureCard({ feature }: { feature: DevFeature }) {
  const meta = FEATURE_META[feature.state];
  return (
    <Card>
      <CardHeader className="gap-2">
        <div className="flex items-start justify-between gap-3">
          <CardTitle className="text-sm">{feature.name}</CardTitle>
          <Badge tone={meta.tone}>{meta.label}</Badge>
        </div>
        <CardDescription>{feature.summary}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        {feature.route ? (
          <p>
            <span className="text-muted-foreground">Screen: </span>
            <Link href={feature.route} className="font-mono underline underline-offset-4">
              {feature.route}
            </Link>
          </p>
        ) : null}
        {feature.endpoints?.length ? (
          <DetailList label="Endpoints" items={feature.endpoints} mono />
        ) : null}
        <DetailList label="Files" items={feature.files} mono />
        {feature.evidence?.length ? <DetailList label="Evidence" items={feature.evidence} /> : null}
      </CardContent>
    </Card>
  );
}

function DetailList({
  label,
  items,
  mono = false,
}: {
  label: string;
  items: string[];
  mono?: boolean;
}) {
  return (
    <div>
      <p className="text-muted-foreground">{label}</p>
      <ul className="mt-1 space-y-0.5">
        {items.map((item) => (
          <li key={item} className={mono ? "font-mono break-all text-muted-foreground" : "text-muted-foreground"}>
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

function EditRow({ label, file, note }: { label: string; file: string; note: string }) {
  return (
    <div>
      <p className="font-medium">{label}</p>
      <p className="font-mono text-xs break-all text-muted-foreground">{file}</p>
      <p className="mt-1 text-xs text-muted-foreground">{note}</p>
    </div>
  );
}
