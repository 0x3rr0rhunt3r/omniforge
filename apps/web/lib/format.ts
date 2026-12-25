import type { Category, Losslessness } from "./types";

const UNITS = ["B", "KB", "MB", "GB", "TB"] as const;

/** Human-readable byte size using binary units, e.g. `1.5 GB`. */
export function formatBytes(bytes: number, fractionDigits = 1): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes === 0) return "0 B";

  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < UNITS.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }

  const decimals = value >= 100 || unitIndex === 0 ? 0 : fractionDigits;
  return `${value.toFixed(decimals)} ${UNITS[unitIndex]}`;
}

/** `86400` -> `1 day`; used in the limits strip. */
export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  if (seconds < 86_400) return `${Math.round(seconds / 3600)} h`;
  const days = Math.round(seconds / 86_400);
  return `${days} ${days === 1 ? "day" : "days"}`;
}

export interface CategorySummary {
  id: Category["id"];
  label: string;
  available: boolean;
  reason: string | null;
  formats: number;
  availableFormats: number;
  availableConversions: number;
}

/**
 * Summarise categories for the dashboard.
 *
 * `conversions` is the flat pair list from the API; passing it in keeps the
 * count honest rather than assuming formats × formats.
 */
export function summariseCategories(
  categories: Category[],
  conversions: { category: Category["id"]; available: boolean }[],
): CategorySummary[] {
  return categories.map((category) => {
    const available = category.formats.filter(
      (format) => format.available && !format.decode_only,
    );
    return {
      id: category.id,
      label: category.label,
      available: category.available ?? true,
      reason: category.reason ?? null,
      formats: category.formats.length,
      availableFormats: available.length,
      availableConversions: conversions.filter(
        (conversion) => conversion.category === category.id && conversion.available,
      ).length,
    };
  });
}

const LOSSLESSNESS_LABEL: Record<Losslessness, string> = {
  lossless: "Lossless",
  copy: "Stream copy",
  no_additional_loss: "No extra loss",
  lossy: "Re-encoded",
  destructive: "Destructive",
  unsupported: "Not supported",
};

export function losslessnessLabel(value: Losslessness): string {
  return LOSSLESSNESS_LABEL[value];
}

export function losslessnessTone(
  value: Losslessness,
): "success" | "info" | "warning" | "danger" | "muted" {
  switch (value) {
    case "lossless":
    case "copy":
      return "success";
    case "no_additional_loss":
      return "info";
    case "lossy":
      return "warning";
    case "destructive":
      return "danger";
    default:
      return "muted";
  }
}
