import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-xl flex-col items-center justify-center gap-4 px-4 text-center">
      <p className="font-mono text-sm text-muted-foreground">404</p>
      <h1 className="text-2xl font-semibold tracking-tight">This page does not exist</h1>
      <p className="text-sm text-muted-foreground">
        Use the dashboard for capabilities and limits, or open the image converter to upload a file.
      </p>
      <div className="flex flex-wrap justify-center gap-2">
        <Link href="/" className={buttonVariants({ variant: "outline", size: "sm" })}>
          Back to the dashboard
        </Link>
        <Link href="/convert/image" className={buttonVariants({ variant: "primary", size: "sm" })}>
          Open image converter
        </Link>
      </div>
    </main>
  );
}
