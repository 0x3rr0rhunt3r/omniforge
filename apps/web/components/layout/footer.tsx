import Link from "next/link";

import { apiDocsUrl } from "@/lib/api";

export function Footer() {
  const isProd = process.env.NODE_ENV === "production";
  const devDashboard =
    !isProd && process.env.NEXT_PUBLIC_OMNIFORGE_DEV_DASHBOARD === "1";

  return (
    <footer className="border-t border-border pb-[env(safe-area-inset-bottom)]">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-4 px-3 py-6 text-xs text-muted-foreground sm:flex-row sm:items-center sm:justify-between sm:px-4">
        <p className="leading-relaxed">
          OmniForge — online image, audio and video converter with honest quality reporting.
          Metadata is stripped by default and files expire automatically.
        </p>
        <nav aria-label="Footer" className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Link href="/" className="py-1 underline-offset-4 hover:text-foreground hover:underline">
            Dashboard
          </Link>
          <Link
            href="/convert/image"
            className="py-1 underline-offset-4 hover:text-foreground hover:underline"
          >
            Image converter
          </Link>
          <Link
            href="/convert/audio"
            className="py-1 underline-offset-4 hover:text-foreground hover:underline"
          >
            Audio converter
          </Link>
          <Link
            href="/convert/video"
            className="py-1 underline-offset-4 hover:text-foreground hover:underline"
          >
            Video converter
          </Link>
          <Link
            href="/privacy"
            className="py-1 underline-offset-4 hover:text-foreground hover:underline"
          >
            Privacy &amp; terms
          </Link>
          {devDashboard ? (
            <Link
              href="/dev"
              className="py-1 underline-offset-4 hover:text-foreground hover:underline"
            >
              Dev status
            </Link>
          ) : null}
          {!isProd ? (
            <a
              className="py-1 underline underline-offset-4 hover:text-foreground"
              href={apiDocsUrl()}
            >
              API documentation
            </a>
          ) : null}
        </nav>
      </div>
    </footer>
  );
}
