"use client";

import * as React from "react";

import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { AgentControlPanel } from "@/components/operator/agent-control-panel";
import { LiveStream } from "@/components/operator/live-stream";
import { RunSummaryCard } from "@/components/operator/run-summary-card";
import { StatusBadge } from "@/components/operator/status-badge";
import { useTask } from "@/lib/task-context";
import { cn } from "@/lib/utils";

function useElapsed(startedAt: string | null, running: boolean) {
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [running]);
  if (!startedAt) return "—";
  const secs = Math.max(0, Math.floor((now - new Date(startedAt).getTime()) / 1000));
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-border bg-muted/30 px-3 py-2">
      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
        {label}
      </p>
      <p className="truncate font-mono text-sm">{value}</p>
    </div>
  );
}

export default function AgentPage() {
  const { status, target, events, toolCallCount, startedAt, result } = useTask();
  const running = status === "running";
  const elapsed = useElapsed(startedAt, running);

  return (
    <div className="space-y-6">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold">Agent</h1>
          <p className="text-sm text-muted-foreground">
            Launch a run and watch the agent reason and call tools in real time.
          </p>
        </div>
        <StatusBadge status={status} />
      </header>

      <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Control</CardTitle>
              <CardDescription>Configure and launch a run.</CardDescription>
            </CardHeader>
            <CardContent>
              <AgentControlPanel />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Run stats</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-2 gap-2">
              <Stat label="Target" value={target || "—"} />
              <Stat label="Elapsed" value={elapsed} />
              <Stat label="Tool calls" value={String(toolCallCount)} />
              <Stat label="Events" value={String(events.length)} />
            </CardContent>
          </Card>

          <RunSummaryCard status={status} result={result} />
        </div>

        <Card className="flex flex-col">
          <CardHeader>
            <CardTitle>Live stream</CardTitle>
            <CardDescription>
              Reasoning loop, MCP tool calls, and their results.
            </CardDescription>
            <CardAction>
              <span
                className={cn(
                  "flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wide",
                  running ? "text-emerald-400" : "text-muted-foreground",
                )}
              >
                <span
                  className={cn(
                    "size-1.5 rounded-full",
                    running ? "bg-emerald-500 animate-pulse" : "bg-zinc-500",
                  )}
                />
                {running ? "live" : "idle"}
              </span>
            </CardAction>
          </CardHeader>
          <CardContent className="flex-1">
            <LiveStream events={events} status={status} className="h-[68vh]" />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
