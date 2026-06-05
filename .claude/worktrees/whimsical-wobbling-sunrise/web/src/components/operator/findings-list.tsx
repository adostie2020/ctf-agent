import { Flag } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { Finding, FindingSeverity } from "@/lib/types";

const SEVERITY_VARIANT: Record<
  FindingSeverity,
  "destructive" | "default" | "secondary" | "outline"
> = {
  critical: "destructive",
  high: "destructive",
  medium: "default",
  low: "secondary",
  info: "outline",
};

export function FindingsList({
  findings,
  className,
}: {
  findings: Finding[];
  className?: string;
}) {
  if (findings.length === 0) {
    return (
      <p className={cn("text-sm text-muted-foreground", className)}>
        No findings yet.
      </p>
    );
  }

  return (
    <ul className={cn("space-y-3", className)}>
      {findings.map((f) => (
        <li key={f.id} className="rounded-lg border border-border p-4">
          <div className="flex items-start justify-between gap-3">
            <h3 className="text-sm font-medium text-foreground">{f.title}</h3>
            <Badge variant={SEVERITY_VARIANT[f.severity]} className="uppercase">
              {f.severity}
            </Badge>
          </div>
          <p className="mt-1 font-mono text-xs text-muted-foreground">
            {f.target}
          </p>
          <p className="mt-2 text-sm text-muted-foreground">{f.detail}</p>
          {f.capturedFlag && (
            <p className="mt-3 inline-flex items-center gap-2 rounded-md bg-emerald-500/10 px-2 py-1 font-mono text-xs text-emerald-600 dark:text-emerald-400">
              <Flag className="size-3.5" />
              {f.capturedFlag}
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}
