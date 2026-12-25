import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { EmptyState } from "@/components/dashboard/empty-state";
import { QuickActions } from "@/components/dashboard/quick-actions";
import { Footer } from "@/components/layout/footer";
import { MobileNav } from "@/components/layout/nav-links";
import { Badge } from "@/components/ui/badge";

vi.mock("next/navigation", () => ({
  usePathname: () => "/convert/image",
}));

describe("EmptyState", () => {
  it("renders the title and description as text", () => {
    render(<EmptyState title="No jobs yet" description="Nothing has been processed." />);

    expect(screen.getByText("No jobs yet")).toBeInTheDocument();
    expect(screen.getByText("Nothing has been processed.")).toBeInTheDocument();
  });

  it("renders the optional action", () => {
    render(
      <EmptyState
        title="Nothing here"
        description="Waiting."
        action={<button type="button">Retry</button>}
      />,
    );

    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

describe("Badge", () => {
  it("exposes its text to assistive technology", () => {
    render(<Badge tone="success">API online</Badge>);

    expect(screen.getByText("API online")).toBeInTheDocument();
  });
});

describe("QuickActions", () => {
  it("links audio and video categories to their converters", () => {
    render(
      <QuickActions
        summaries={[
          {
            id: "audio",
            label: "Audio",
            available: true,
            reason: null,
            formats: 7,
            availableFormats: 7,
            availableConversions: 20,
          },
          {
            id: "video",
            label: "Video",
            available: true,
            reason: null,
            formats: 5,
            availableFormats: 5,
            availableConversions: 12,
          },
        ]}
      />,
    );

    expect(screen.getByRole("link", { name: /Open audio converter/i })).toHaveAttribute(
      "href",
      "/convert/audio",
    );
    expect(screen.getByRole("link", { name: /Open video converter/i })).toHaveAttribute(
      "href",
      "/convert/video",
    );
  });

  it("does not link a disabled category", () => {
    render(
      <QuickActions
        summaries={[
          {
            id: "video",
            label: "Video",
            available: false,
            reason: "FFmpeg is not installed.",
            formats: 5,
            availableFormats: 5,
            availableConversions: 0,
          },
        ]}
      />,
    );

    expect(screen.queryByRole("link", { name: /Open video converter/i })).toBeNull();
    expect(screen.getByText("FFmpeg is not installed.")).toBeInTheDocument();
  });
});

describe("MobileNav", () => {
  it("exposes all public converter links and marks the active route", () => {
    render(<MobileNav devDashboard={false} />);

    const nav = screen.getByRole("navigation", { name: "Mobile navigation" });
    expect(nav).toBeInTheDocument();

    const imageLink = screen.getByRole("link", { name: "Image" });
    expect(imageLink).toHaveAttribute("href", "/convert/image");
    expect(imageLink).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Audio" })).toHaveAttribute("href", "/convert/audio");
    expect(screen.getByRole("link", { name: "Video" })).toHaveAttribute("href", "/convert/video");
    expect(screen.queryByRole("link", { name: "Dev" })).toBeNull();
  });
});

describe("Footer", () => {
  it("links to the privacy & terms page", () => {
    render(<Footer />);

    expect(screen.getByRole("link", { name: /Privacy & terms/i })).toHaveAttribute(
      "href",
      "/privacy",
    );
  });
});
