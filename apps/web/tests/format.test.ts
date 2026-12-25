import { describe, expect, it } from "vitest";

import {
  formatBytes,
  formatDuration,
  losslessnessLabel,
  losslessnessTone,
  summariseCategories,
} from "@/lib/format";
import type { Category, Conversion } from "@/lib/types";

const category = (id: Category["id"], formats: number, available: number): Category => ({
  id,
  label: id,
  default_losslessness: "lossy",
  formats: Array.from({ length: formats }, (_, index) => ({
    id: `f${index}`,
    label: `F${index}`,
    kind: "raster",
    extensions: [".bin"],
    mimes: ["application/octet-stream"],
    alpha: false,
    animation: false,
    available: index < available,
    decode_only: false,
    tool: null,
    notes: null,
  })),
});

describe("formatBytes", () => {
  it("uses binary units and collapses small fractions", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1024)).toBe("1.0 KB");
    expect(formatBytes(8 * 1024 * 1024)).toBe("8.0 MB");
    expect(formatBytes(2 * 1024 ** 3)).toBe("2.0 GB");
    expect(formatBytes(150 * 1024 ** 2)).toBe("150 MB");
  });

  it("is defensive against bad input", () => {
    expect(formatBytes(-1)).toBe("—");
    expect(formatBytes(Number.NaN)).toBe("—");
  });
});

describe("formatDuration", () => {
  it("picks a readable unit", () => {
    expect(formatDuration(30)).toBe("30s");
    expect(formatDuration(600)).toBe("10 min");
    expect(formatDuration(1800)).toBe("30 min");
    expect(formatDuration(7200)).toBe("2 h");
    expect(formatDuration(86_400)).toBe("1 day");
    expect(formatDuration(172_800)).toBe("2 days");
  });
});

describe("summariseCategories", () => {
  it("counts usable formats and available paths per category", () => {
    const conversions: Pick<Conversion, "category" | "available">[] = [
      { category: "image", available: true },
      { category: "image", available: false },
      { category: "image", available: true },
      { category: "video", available: true },
    ];

    const result = summariseCategories(
      [category("image", 4, 3), category("video", 2, 2)],
      conversions,
    );

    expect(result).toEqual([
      {
        id: "image",
        label: "image",
        available: true,
        reason: null,
        formats: 4,
        availableFormats: 3,
        availableConversions: 2,
      },
      {
        id: "video",
        label: "video",
        available: true,
        reason: null,
        formats: 2,
        availableFormats: 2,
        availableConversions: 1,
      },
    ]);
  });
});

describe("losslessness presentation", () => {
  it("maps every class to a label and a tone", () => {
    expect(losslessnessLabel("lossless")).toBe("Lossless");
    expect(losslessnessLabel("copy")).toBe("Stream copy");
    expect(losslessnessLabel("no_additional_loss")).toBe("No extra loss");
    expect(losslessnessTone("lossless")).toBe("success");
    expect(losslessnessTone("lossy")).toBe("warning");
    expect(losslessnessTone("destructive")).toBe("danger");
    expect(losslessnessTone("unsupported")).toBe("muted");
  });
});
