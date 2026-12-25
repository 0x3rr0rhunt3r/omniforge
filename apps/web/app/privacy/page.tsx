import { Clock, Cookie, FileCheck2, ShieldCheck, Trash2 } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { fetchCapabilities } from "@/lib/api";
import { formatDuration } from "@/lib/format";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Privacy, retention & terms",
  description:
    "How OmniForge processes uploaded files, strips metadata, automatically deletes expired files, and handles anonymous session cookies.",
};

export default async function PrivacyPage() {
  const result = await fetchCapabilities();
  const retentionLabel = result.ok
    ? formatDuration(result.data.limits.output_ttl_seconds)
    : "24 hours";

  return (
    <div className="flex min-h-dvh flex-col">
      <Header apiOnline={result.ok} />

      <main className="mx-auto w-full max-w-4xl flex-1 space-y-6 px-3 py-6 sm:space-y-8 sm:px-4 sm:py-10">
        <div className="space-y-2.5 sm:space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <Badge tone="info">Privacy &amp; terms</Badge>
            <Link
              href="/"
              className="text-xs text-muted-foreground underline-offset-4 hover:underline"
            >
              Back to dashboard
            </Link>
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-balance sm:text-4xl">
            Privacy, file retention &amp; terms
          </h1>
          <p className="max-w-2xl text-sm text-muted-foreground sm:text-base">
            OmniForge converts your media without accounts, ad trackers, or permanent file storage.
            Here is exactly how uploaded files and cookies are handled.
          </p>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <Card>
            <CardHeader className="gap-2">
              <CardTitle className="flex items-center gap-2 text-base">
                <Clock className="size-4 text-primary" aria-hidden="true" />
                Automatic deletion
              </CardTitle>
              <CardDescription>Files do not stay on the server permanently.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <p>
                Uploaded inputs and converted outputs are processed solely to complete your
                conversion and are automatically removed after{" "}
                <strong className="font-medium text-foreground">{retentionLabel}</strong>.
              </p>
              <p>
                Incomplete uploads expire after 1 hour, and temporary worker files are swept
                automatically so abandoned artifacts are not retained.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="gap-2">
              <CardTitle className="flex items-center gap-2 text-base">
                <Trash2 className="size-4 text-primary" aria-hidden="true" />
                Delete immediately
              </CardTitle>
              <CardDescription>You control your session&apos;s files.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <p>
                You can delete any finished, failed, or canceled job at any time using the{" "}
                <strong className="font-medium text-foreground">Delete job</strong> button. That
                immediately removes its stored output and unreferenced input blob from disk.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="gap-2">
              <CardTitle className="flex items-center gap-2 text-base">
                <ShieldCheck className="size-4 text-primary" aria-hidden="true" />
                Metadata &amp; file safety
              </CardTitle>
              <CardDescription>Privacy-preserving defaults on every job.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <p>
                EXIF/GPS tags, camera identifiers, and container metadata are stripped by default
                unless you explicitly check the option to keep them.
              </p>
              <p>
                Files are stored under random generated identifiers (never your original filename)
                and are verified from their actual bytes before conversion.
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="gap-2">
              <CardTitle className="flex items-center gap-2 text-base">
                <Cookie className="size-4 text-primary" aria-hidden="true" />
                Essential cookies only
              </CardTitle>
              <CardDescription>No accounts, no third-party analytics.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <p>
                OmniForge sets two essential first-party cookies (<code className="font-mono text-xs">of_session</code>{" "}
                and <code className="font-mono text-xs">of_csrf</code>) so only your browser can
                view, download, or delete your jobs and to protect against cross-site request
                forgery.
              </p>
              <p>
                Clearing your cookies starts a fresh anonymous session and disconnects previous
                jobs until they expire.
              </p>
            </CardContent>
          </Card>
        </div>

        <Card>
          <CardHeader className="gap-2">
            <CardTitle className="flex items-center gap-2 text-base">
              <FileCheck2 className="size-4 text-primary" aria-hidden="true" />
              Acceptable use &amp; terms
            </CardTitle>
            <CardDescription>Simple rules for using this public service.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2.5 text-sm text-muted-foreground">
            <ul className="list-disc space-y-1.5 pl-5">
              <li>
                Only upload media that you own or have permission to process. Do not upload
                unlawful content, malware, or files intended to exploit media decoders.
              </li>
              <li>
                Automated scraping, quota evasion, or abusive traffic is rate-limited per IP and
                per session to keep the service reliable for everyone.
              </li>
              <li>
                OmniForge is provided on an &ldquo;as is&rdquo; basis without warranty. Always keep
                your own backup of original files before converting or deleting them.
              </li>
            </ul>
          </CardContent>
        </Card>
      </main>

      <Footer />
    </div>
  );
}
