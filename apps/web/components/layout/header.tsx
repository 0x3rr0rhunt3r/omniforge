import { Boxes, CircleDot } from "lucide-react";
import Link from "next/link";

import { DesktopNav, MobileNav } from "@/components/layout/nav-links";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { Badge } from "@/components/ui/badge";

export function Header({ apiOnline }: { apiOnline: boolean }) {
  const devDashboard =
    process.env.NODE_ENV !== "production" && process.env.NEXT_PUBLIC_OMNIFORGE_DEV_DASHBOARD === "1";

  return (
    <header className="sticky top-0 z-20 border-b border-border bg-background/90 backdrop-blur">
      <div className="mx-auto flex h-14 w-full max-w-6xl items-center justify-between gap-2 px-3 sm:h-16 sm:gap-4 sm:px-4">
        <div className="flex min-w-0 items-center gap-4 sm:gap-5">
          <Link href="/" className="flex min-w-0 items-center gap-2.5 sm:gap-3">
            <span
              aria-hidden="true"
              className="grid size-8 shrink-0 place-items-center rounded-lg bg-primary text-primary-foreground sm:size-9"
            >
              <Boxes className="size-4 sm:size-5" />
            </span>
            <span className="min-w-0 leading-tight">
              <span className="block truncate text-sm font-semibold tracking-tight">OmniForge</span>
              <span className="hidden text-xs text-muted-foreground sm:block">
                Online media converter
              </span>
            </span>
          </Link>

          <DesktopNav devDashboard={devDashboard} />
        </div>

        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          <Badge tone={apiOnline ? "success" : "danger"} className="shrink-0">
            <CircleDot className="size-3" aria-hidden="true" />
            <span className="sm:hidden">{apiOnline ? "Online" : "Offline"}</span>
            <span className="hidden sm:inline">{apiOnline ? "API online" : "API offline"}</span>
          </Badge>
          <ThemeToggle />
        </div>
      </div>

      <MobileNav devDashboard={devDashboard} />
    </header>
  );
}
