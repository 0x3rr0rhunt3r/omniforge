import {
  CloudOff,
  FileStack,
  Film,
  Gauge,
  HardDrive,
  Music,
  ShieldCheck,
  UploadCloud,
} from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { CapabilitySummary } from "@/components/dashboard/capability-summary";
import { QuickActions } from "@/components/dashboard/quick-actions";
import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { fetchCapabilities } from "@/lib/api";
import { formatBytes, formatDuration, summariseCategories } from "@/lib/format";
import { cn } from "@/lib/utils";

// The dashboard reflects live API state; never prerender it at build time.
export const dynamic = "force-dynamic";

export default async function DashboardPage() {
  const result = await fetchCapabilities();

  const summaries = result.ok
    ? summariseCategories(result.data.categories, result.data.conversions)
    : [];

  const stats = result.ok ? result.data.stats : null;
  const limits = result.ok ? result.data.limits : null;

  return (
    <div className="flex min-h-dvh flex-col">
      <Header apiOnline={result.ok} />

      <main className="mx-auto w-full max-w-6xl flex-1 space-y-8 px-3 py-6 sm:space-y-10 sm:px-4 sm:py-10">
        {!result.ok ? <ApiOfflinePanel reason={result.reason} /> : null}

        <section className="grid items-start gap-5 sm:gap-6 lg:grid-cols-[1.1fr_0.9fr]">
          <div className="space-y-4">
            <Badge tone="info">Free online converter · No account needed</Badge>
            <h1 className="text-2xl font-semibold tracking-tight text-balance sm:text-4xl">
              Convert without the guesswork.
            </h1>
            <p className="max-w-xl text-sm text-muted-foreground sm:text-base">
              Every job is planned before it runs — with its losslessness class and what happens to
              metadata visible up front. Images, audio and video are live: chunked uploads with
              resume, validated from the bytes, and processed by isolated Pillow and FFmpeg workers.
            </p>

            <Link
              href="/convert/image"
              className={cn(
                "mt-2 flex flex-col items-center justify-center gap-3 rounded-card border border-dashed border-primary/30 bg-card/60 px-4 py-7 text-center transition-colors hover:bg-muted/60 active:bg-muted sm:px-6 sm:py-10",
              )}
            >
              <span className="grid size-11 place-items-center rounded-full bg-primary/10 text-primary">
                <UploadCloud className="size-5" aria-hidden="true" />
              </span>
              <span className="space-y-1">
                <span className="block text-sm font-medium">Open the image converter</span>
                <span className="block text-xs text-muted-foreground">
                  PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP, ICO and HEIC · metadata stripped by default
                </span>
              </span>
              <span className={buttonVariants({ variant: "outline", size: "sm" })}>
                Choose files
              </span>
            </Link>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Runtime contract</CardTitle>
              <CardDescription>
                Read from the API at request time. If the API is unreachable this panel reports it
                instead of inventing numbers.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <dl className="grid grid-cols-2 gap-3 text-sm">
                <Metric label="Formats known" value={stats ? `${stats.formats_total}` : "—"} />
                <Metric
                  label="Formats usable"
                  value={stats ? `${stats.formats_available}` : "—"}
                />
                <Metric
                  label="Conversion paths"
                  value={stats ? `${stats.conversions_available}` : "—"}
                />
                <Metric
                  label="Capability version"
                  value={result.ok ? result.data.version : "—"}
                />
              </dl>

              <div className="rounded-lg bg-muted px-3 py-2.5 text-xs text-muted-foreground">
                <p className="flex items-center gap-2 font-medium text-foreground">
                  <ShieldCheck className="size-3.5" aria-hidden="true" />
                  Honest reporting is a hard rule
                </p>
                <p className="mt-1">
                  An already-lossy source is never called lossless. That includes MP3 → FLAC, which
                  is stored losslessly but cannot recover what the encoder discarded.
                </p>
              </div>
            </CardContent>
          </Card>
        </section>

        {result.ok ? <QuickActions summaries={summaries} /> : null}

        {result.ok ? <CapabilitySummary capabilities={result.data} /> : null}

        {limits ? (
          <section aria-labelledby="limits-heading" className="space-y-4">
            <div>
              <h2 id="limits-heading" className="text-lg font-semibold tracking-tight">
                Limits on this instance
              </h2>
              <p className="text-sm text-muted-foreground">
                Enforced by the API from the capability document, not hard-coded in the browser.
              </p>
            </div>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <LimitCard
                icon={<FileStack className="size-4" aria-hidden="true" />}
                label="Largest image"
                value={formatBytes(limits.max_upload_bytes.image ?? 0)}
              />
              <LimitCard
                icon={<Music className="size-4" aria-hidden="true" />}
                label="Largest audio"
                value={formatBytes(limits.max_upload_bytes.audio ?? 0)}
              />
              <LimitCard
                icon={<Film className="size-4" aria-hidden="true" />}
                label="Largest video"
                value={formatBytes(limits.max_upload_bytes.video ?? 0)}
              />
              <LimitCard
                icon={<Gauge className="size-4" aria-hidden="true" />}
                label="Session quota"
                value={formatBytes(limits.session_quota_bytes)}
              />
              <LimitCard
                icon={<HardDrive className="size-4" aria-hidden="true" />}
                label="Output retention"
                value={formatDuration(limits.output_ttl_seconds)}
              />
              <LimitCard
                icon={<ShieldCheck className="size-4" aria-hidden="true" />}
                label="Chunk size"
                value={formatBytes(limits.chunk_size_bytes, 0)}
              />
            </div>
          </section>
        ) : null}

        <section aria-labelledby="jobs-heading" className="space-y-4">
          <div>
            <h2 id="jobs-heading" className="text-lg font-semibold tracking-tight">
              Job queue
            </h2>
            <p className="text-sm text-muted-foreground">
              Progress comes from measured worker events — never a timer.
            </p>
          </div>
          <Card>
            <CardContent className="flex flex-col items-start gap-3 p-5 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-sm text-muted-foreground">
                Jobs are scoped to your anonymous session. Open the converter to upload a file and
                follow its progress, plan warnings and result.
              </p>
              <div className="flex flex-wrap gap-2">
                <Link
                  href="/convert/image"
                  className={buttonVariants({ variant: "outline", size: "sm" })}
                >
                  Image
                </Link>
                <Link
                  href="/convert/audio"
                  className={buttonVariants({ variant: "outline", size: "sm" })}
                >
                  Audio
                </Link>
                <Link
                  href="/convert/video"
                  className={buttonVariants({ variant: "primary", size: "sm" })}
                >
                  Video
                </Link>
              </div>
            </CardContent>
          </Card>
        </section>
      </main>

      <Footer />
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-lg font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function LimitCard({
  icon,
  label,
  value,
}: {
  icon: ReactNode;
  label: string;
  value: string;
}) {
  return (
    <Card>
      <CardContent className="flex items-center gap-3 p-4">
        <span className="grid size-9 place-items-center rounded-lg bg-muted text-muted-foreground">
          {icon}
        </span>
        <div>
          <p className="text-xs text-muted-foreground">{label}</p>
          <p className="text-sm font-semibold tabular-nums">{value}</p>
        </div>
      </CardContent>
    </Card>
  );
}

function ApiOfflinePanel({ reason }: { reason: string }) {
  const isProd = process.env.NODE_ENV === "production";
  return (
    <div
      role="status"
      className="flex flex-col gap-2 rounded-card border border-danger/30 bg-danger/8 px-4 py-3 text-sm"
    >
      <p className="flex items-center gap-2 font-medium">
        <CloudOff className="size-4 text-danger" aria-hidden="true" />
        The conversion service is temporarily unavailable
      </p>
      <p className="text-muted-foreground">
        {isProd ? "Please refresh the page or try again in a moment." : reason}
      </p>
      {!isProd ? (
        <p className="overflow-x-auto font-mono text-xs text-muted-foreground">
          cd apps/api &amp;&amp; uvicorn app.main:app --reload --port 8000
        </p>
      ) : null}
    </div>
  );
}
