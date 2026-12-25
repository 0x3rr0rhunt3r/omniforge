import { ArrowRight, FileText, Film, Image as ImageIcon, Music } from "lucide-react";
import Link from "next/link";
import type { ComponentType } from "react";

import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { CategorySummary } from "@/lib/format";
import { cn } from "@/lib/utils";

const ICONS: Record<string, ComponentType<{ className?: string }>> = {
  image: ImageIcon,
  video: Film,
  audio: Music,
  document: FileText,
};

export function QuickActions({ summaries }: { summaries: CategorySummary[] }) {
  return (
    <section aria-labelledby="tools-heading" className="space-y-4">
      <div>
        <h2 id="tools-heading" className="text-lg font-semibold tracking-tight">
          Tools
        </h2>
        <p className="text-sm text-muted-foreground">
          Each tool reads its formats and presets from the capability document.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {summaries.map((summary) => {
          const Icon = ICONS[summary.id] ?? FileText;
          const linkable =
            summary.available && ["image", "audio", "video"].includes(summary.id);

          return (
            <Card key={summary.id} className="flex flex-col justify-between">
              <CardHeader className="gap-2">
                <div className="flex items-center justify-between">
                  <span className="grid size-9 place-items-center rounded-lg bg-muted text-foreground">
                    <Icon className="size-4" />
                  </span>
                  <Badge tone={summary.available ? "success" : "muted"}>
                    {summary.available ? "Available · Phase 3" : "Later phase"}
                  </Badge>
                </div>
                <CardTitle>{summary.label}</CardTitle>
                <CardDescription>
                  {summary.availableFormats} of {summary.formats} formats usable ·{" "}
                  {summary.availableConversions} conversion paths
                </CardDescription>
              </CardHeader>
              <CardContent>
                {linkable ? (
                  <Link
                    href={`/convert/${summary.id}`}
                    className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "w-full")}
                  >
                    Open {summary.id} converter
                    <ArrowRight className="size-3.5" aria-hidden="true" />
                  </Link>
                ) : (
                  <p className="text-xs text-muted-foreground">
                    {summary.reason ?? "No interface yet. Shown so the roadmap is visible."}
                  </p>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </section>
  );
}
