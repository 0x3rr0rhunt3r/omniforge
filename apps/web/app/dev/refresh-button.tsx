"use client";

import { RefreshCw } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { Button } from "@/components/ui/button";

export function RefreshStatusButton() {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();

  return (
    <Button
      variant="outline"
      size="sm"
      onClick={() => startTransition(() => router.refresh())}
      disabled={isPending}
      aria-live="polite"
    >
      <RefreshCw className={isPending ? "size-3.5 animate-spin" : "size-3.5"} aria-hidden="true" />
      {isPending ? "Refreshing…" : "Refresh status"}
    </Button>
  );
}
