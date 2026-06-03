"use client";

import * as React from "react";
import { ChevronRight, Loader2 } from "lucide-react";

import { cn } from "@/lib/utils";
import type { ToolCall, ToolCallStatus } from "@/lib/types";

function formatMs(ms: number) {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`;
}

// Accent color per known security tool; brain/other tools fall back to neutral.
const TOOL_ACCENT: Record<string, string> = {
  http_request: "text-sky-400",
  ffuf: "text-violet-400",
  nmap: "text-emerald-400",
  sqlmap: "text-rose-400",
  nikto: "text-amber-400",
};

// Brain persistent-memory tools (r/s/ss/p/f/a/rr). Shown with a friendly label
// and a "brain" badge so an operator can see memory ops happening — and their
// returned response — distinct from the security scans.
const BRAIN_TOOLS: Record<string, string> = {
  r: "recall",
  s: "store",
  ss: "session",
  p: "profile",
  f: "feedback",
  a: "admin",
  rr: "research",
};

const STATUS_DOT: Record<ToolCallStatus, string> = {
  pending: "bg-amber-500 animate-pulse",
  done: "bg-emerald-500",
  error: "bg-red-500",
};

export function ToolCallItem({ tool }: { tool: ToolCall }) {
  // Auto-expand while pending or on error; collapse once a result lands clean.
  const [open, setOpen] = React.useState(tool.status !== "done");
  const isBrain = tool.name in BRAIN_TOOLS;
  const label = isBrain ? BRAIN_TOOLS[tool.name] : tool.name;
  const accent = isBrain
    ? "text-fuchsia-400"
    : TOOL_ACCENT[tool.name] ?? "text-foreground";

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-muted/30">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left transition-colors hover:bg-muted/50"
      >
        <ChevronRight
          className={cn(
            "size-3.5 shrink-0 text-muted-foreground transition-transform",
            open && "rotate-90",
          )}
        />
        <span
          className={cn("size-1.5 shrink-0 rounded-full", STATUS_DOT[tool.status])}
        />
        <span className={cn("font-mono text-xs font-semibold", accent)}>
          {label}
        </span>
        {isBrain && (
          <span className="rounded bg-fuchsia-500/15 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-fuchsia-300">
            brain
          </span>
        )}
        {tool.status === "pending" && (
          <Loader2 className="size-3 shrink-0 animate-spin text-muted-foreground" />
        )}
        <span className="ml-auto shrink-0 font-mono text-[10px] text-muted-foreground">
          {tool.durationMs != null ? formatMs(tool.durationMs) : ""}
        </span>
      </button>

      {open && (
        <div className="space-y-2 border-t border-border px-3 py-2">
          {tool.request && (
            <div>
              <p className="mb-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
                Request
              </p>
              <pre className="max-h-40 overflow-auto rounded bg-background/60 p-2 font-mono text-xs whitespace-pre-wrap break-words text-foreground/90">
                {tool.request}
              </pre>
            </div>
          )}
          <div>
            <p className="mb-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
              {tool.status === "error" ? "Error" : "Result"}
            </p>
            {tool.response != null ? (
              <pre
                className={cn(
                  "max-h-72 overflow-auto rounded bg-background/60 p-2 font-mono text-xs whitespace-pre-wrap break-words",
                  tool.status === "error"
                    ? "text-red-400"
                    : "text-foreground/90",
                )}
              >
                {tool.response || "(empty)"}
              </pre>
            ) : (
              <p className="font-mono text-xs text-muted-foreground">
                Awaiting result…
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
