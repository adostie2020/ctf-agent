"use client";

import * as React from "react";
import { ArrowDown } from "lucide-react";

import { ActivityFeed } from "@/components/operator/activity-feed";
import { cn } from "@/lib/utils";
import type { ActivityEvent, AgentStatus } from "@/lib/types";

/**
 * Scrollable, auto-following feed of the agent's live reasoning and tool calls.
 * Sticks to the bottom as new events arrive unless the operator has scrolled up
 * to read history, in which case a "jump to latest" affordance appears.
 */
export function LiveStream({
  events,
  status,
  className,
}: {
  events: ActivityEvent[];
  status: AgentStatus;
  className?: string;
}) {
  const viewportRef = React.useRef<HTMLDivElement>(null);
  const [stuckToBottom, setStuckToBottom] = React.useState(true);

  const onScroll = React.useCallback(() => {
    const el = viewportRef.current;
    if (!el) return;
    const distanceFromBottom =
      el.scrollHeight - el.scrollTop - el.clientHeight;
    setStuckToBottom(distanceFromBottom < 48);
  }, []);

  React.useEffect(() => {
    if (!stuckToBottom) return;
    const el = viewportRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [events, stuckToBottom]);

  const scrollToBottom = () => {
    const el = viewportRef.current;
    if (el) el.scrollTop = el.scrollHeight;
    setStuckToBottom(true);
  };

  return (
    <div className={cn("relative", className)}>
      <div
        ref={viewportRef}
        onScroll={onScroll}
        className="h-full overflow-y-auto pr-3"
      >
        <ActivityFeed events={events} />
        {status === "running" && (
          <div className="mt-4 flex items-center gap-2 pl-[4.75rem] text-xs text-muted-foreground">
            <span className="flex gap-1">
              <span className="size-1.5 animate-bounce rounded-full bg-primary [animation-delay:-0.3s]" />
              <span className="size-1.5 animate-bounce rounded-full bg-primary [animation-delay:-0.15s]" />
              <span className="size-1.5 animate-bounce rounded-full bg-primary" />
            </span>
            agent is working…
          </div>
        )}
      </div>

      {!stuckToBottom && (
        <button
          type="button"
          onClick={scrollToBottom}
          className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-border bg-background/90 px-3 py-1 text-xs font-medium shadow-sm backdrop-blur transition-colors hover:bg-muted"
        >
          <ArrowDown className="size-3.5" />
          Jump to latest
        </button>
      )}
    </div>
  );
}
