import { ToolCallItem } from "@/components/operator/tool-call-item";
import { cn } from "@/lib/utils";
import type { ActivityEvent, ActivityKind } from "@/lib/types";

// Slice HH:MM:SS straight from the ISO string so server and client render the
// same value (avoids hydration mismatch from locale/timezone formatting).
function timeOf(ts: string) {
  return ts.slice(11, 19);
}

const KIND_LABEL: Record<ActivityKind, string> = {
  reasoning: "Reasoning",
  system: "System",
  tool_call: "Tool call",
};

export function ActivityFeed({
  events,
  className,
}: {
  events: ActivityEvent[];
  className?: string;
}) {
  if (events.length === 0) {
    return (
      <p className={cn("text-sm text-muted-foreground", className)}>
        No activity yet.
      </p>
    );
  }

  return (
    <ol className={cn("space-y-4", className)}>
      {events.map((e) => (
        <li key={e.id} className="flex gap-3">
          <span className="mt-0.5 w-16 shrink-0 font-mono text-xs tabular-nums text-muted-foreground">
            {timeOf(e.ts)}
          </span>
          <div className="min-w-0 flex-1">
            {e.kind === "tool_call" && e.tool ? (
              <ToolCallItem tool={e.tool} />
            ) : (
              <div>
                <span
                  className={cn(
                    "text-[11px] font-medium uppercase tracking-wide",
                    e.kind === "system"
                      ? "text-muted-foreground"
                      : "text-primary",
                  )}
                >
                  {KIND_LABEL[e.kind]}
                </span>
                <p className="text-sm whitespace-pre-wrap break-words text-foreground">
                  {e.text}
                </p>
              </div>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}
