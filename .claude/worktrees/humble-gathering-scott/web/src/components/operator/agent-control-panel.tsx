"use client";

import * as React from "react";
import { Play, Square } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { StatusBadge } from "@/components/operator/status-badge";
import { useTask } from "@/lib/task-context";

export function AgentControlPanel() {
  const { status, error, startTask, stopTask } = useTask();
  const [target, setTarget] = React.useState("http://juice-shop:3000");
  const [goal, setGoal] = React.useState(
    "Find and capture the flag. Look for SQL injection, authentication bypasses, and exposed sensitive data.",
  );

  const running = status === "running";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <span className="text-sm text-muted-foreground">Status</span>
        <StatusBadge status={status} />
      </div>

      <div className="space-y-1.5">
        <label htmlFor="target-url" className="text-sm text-muted-foreground">
          Target URL
        </label>
        <Input
          id="target-url"
          placeholder="http://juice-shop:3000"
          value={target}
          onChange={(e) => setTarget(e.target.value)}
          disabled={running}
        />
      </div>

      <div className="space-y-1.5">
        <label htmlFor="goal" className="text-sm text-muted-foreground">
          Goal
        </label>
        <Textarea
          id="goal"
          rows={4}
          placeholder="Find and capture the flag…"
          value={goal}
          onChange={(e) => setGoal(e.target.value)}
          disabled={running}
        />
      </div>

      <div className="flex flex-wrap gap-2">
        <Button
          onClick={() => void startTask(target, goal)}
          disabled={running || !target.trim() || !goal.trim()}
        >
          <Play />
          {running ? "Running…" : "Start run"}
        </Button>
        <Button variant="destructive" onClick={stopTask} disabled={!running}>
          <Square />
          Stop
        </Button>
      </div>

      {error && (
        <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
