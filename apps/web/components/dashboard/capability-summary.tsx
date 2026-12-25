import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { losslessnessLabel, losslessnessTone } from "@/lib/format";
import type { CapabilitiesResponse, Losslessness } from "@/lib/types";

const LEGEND: Losslessness[] = [
  "lossless",
  "copy",
  "no_additional_loss",
  "lossy",
  "destructive",
];

export function CapabilitySummary({ capabilities }: { capabilities: CapabilitiesResponse }) {
  const rows = capabilities.categories.map((category) => {
    const availableFormats = category.formats.filter(
      (format) => format.available && !format.decode_only,
    ).length;
    const conversions = capabilities.conversions.filter(
      (conversion) => conversion.category === category.id,
    );
    const losslessPaths = conversions.filter(
      (conversion) =>
        conversion.available &&
        (conversion.losslessness === "lossless" || conversion.losslessness === "copy"),
    ).length;

    return {
      id: category.id,
      label: category.label,
      total: category.formats.length,
      availableFormats,
      paths: conversions.filter((conversion) => conversion.available).length,
      losslessPaths,
    };
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>What this build can actually do</CardTitle>
        <CardDescription>
          Generated from <code className="font-mono text-xs">capabilities.yaml</code> — the same
          document the API validates against.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3 sm:hidden">
          {rows.map((row) => (
            <div key={row.id} className="rounded-lg border border-border/70 p-3 text-sm">
              <p className="font-medium">{row.label}</p>
              <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
                <div className="flex justify-between gap-2">
                  <dt className="text-muted-foreground">Usable</dt>
                  <dd className="font-medium tabular-nums">
                    {row.availableFormats}/{row.total}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-muted-foreground">Paths</dt>
                  <dd className="font-medium tabular-nums">{row.paths}</dd>
                </div>
                <div className="col-span-2 flex justify-between gap-2">
                  <dt className="text-muted-foreground">Lossless / copy paths</dt>
                  <dd className="font-medium tabular-nums">{row.losslessPaths}</dd>
                </div>
              </dl>
            </div>
          ))}
        </div>

        <div className="hidden overflow-x-auto sm:block">
          <table className="w-full text-sm">
            <caption className="sr-only">
              Formats and conversion paths per category
            </caption>
            <thead>
              <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                <th scope="col" className="py-2 pr-4 font-medium">
                  Category
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Formats
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Usable now
                </th>
                <th scope="col" className="py-2 pr-4 font-medium">
                  Paths
                </th>
                <th scope="col" className="py-2 font-medium">
                  Lossless paths
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-border/60 last:border-0">
                  <th scope="row" className="py-2.5 pr-4 text-left font-medium">
                    {row.label}
                  </th>
                  <td className="py-2.5 pr-4 tabular-nums">{row.total}</td>
                  <td className="py-2.5 pr-4 tabular-nums">{row.availableFormats}</td>
                  <td className="py-2.5 pr-4 tabular-nums">{row.paths}</td>
                  <td className="py-2.5 tabular-nums">{row.losslessPaths}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4">
          <span className="text-xs text-muted-foreground">Quality labels:</span>
          {LEGEND.map((value) => (
            <Badge key={value} tone={losslessnessTone(value)}>
              {losslessnessLabel(value)}
            </Badge>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
