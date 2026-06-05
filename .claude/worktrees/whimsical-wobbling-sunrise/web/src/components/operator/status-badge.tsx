import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { AgentStatus } from "@/lib/types";

const STATUS: Record<AgentStatus, { label: string; dot: string }> = {
  idle: { label: "Idle", dot: "bg-zinc-400" },
  running: { label: "Running", dot: "bg-emerald-500" },
  paused: { label: "Paused", dot: "bg-amber-500" },
  error: { label: "Error", dot: "bg-red-500" },
};

export function StatusBadge({
  status,
  className,
}: {
  status: AgentStatus;
  className?: string;
}) {
  const s = STATUS[status];
  return (
    <Badge variant="outline" className={cn("gap-1.5", className)}>
      <span
        className={cn(
          "size-1.5 rounded-full",
          s.dot,
          status === "running" && "animate-pulse",
        )}
      />
      {s.label}
    </Badge>
  );
}
