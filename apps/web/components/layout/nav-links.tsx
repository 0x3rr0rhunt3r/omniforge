"use client";

import { Film, Home, Image as ImageIcon, Music, Wrench } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

const BASE_ITEMS = [
  { href: "/", label: "Home", desktopLabel: "Dashboard", icon: Home },
  { href: "/convert/image", label: "Image", desktopLabel: "Image", icon: ImageIcon },
  { href: "/convert/audio", label: "Audio", desktopLabel: "Audio", icon: Music },
  { href: "/convert/video", label: "Video", desktopLabel: "Video", icon: Film },
] as const;

export function DesktopNav({ devDashboard }: { devDashboard: boolean }) {
  const pathname = usePathname();
  const items = devDashboard
    ? [...BASE_ITEMS, { href: "/dev", label: "Dev", desktopLabel: "Dev status", icon: Wrench }]
    : [...BASE_ITEMS];

  return (
    <nav aria-label="Primary" className="hidden items-center gap-1 text-xs sm:flex">
      {items.map((item) => {
        const active = pathname === item.href;
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "rounded-md px-2.5 py-1.5 transition-colors",
              active
                ? "bg-primary/12 font-medium text-primary"
                : "text-muted-foreground hover:bg-muted hover:text-foreground",
            )}
          >
            {item.desktopLabel}
          </Link>
        );
      })}
    </nav>
  );
}

export function MobileNav({ devDashboard }: { devDashboard: boolean }) {
  const pathname = usePathname();
  const items = devDashboard
    ? [...BASE_ITEMS, { href: "/dev", label: "Dev", desktopLabel: "Dev status", icon: Wrench }]
    : [...BASE_ITEMS];

  return (
    <nav
      aria-label="Mobile navigation"
      className="border-t border-border/70 bg-background/95 sm:hidden"
    >
      <div
        className={cn(
          "mx-auto grid w-full max-w-6xl gap-1 px-2 py-1.5",
          devDashboard ? "grid-cols-5" : "grid-cols-4",
        )}
      >
        {items.map((item) => {
          const Icon = item.icon;
          const active = pathname === item.href;
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "flex min-h-11 flex-col items-center justify-center gap-1 rounded-lg px-1 py-1.5 text-[11px] font-medium transition-colors",
                active
                  ? "bg-primary/12 text-primary"
                  : "text-muted-foreground active:bg-muted hover:text-foreground",
              )}
            >
              <Icon className="size-4" aria-hidden="true" />
              <span className="truncate">{item.label}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
