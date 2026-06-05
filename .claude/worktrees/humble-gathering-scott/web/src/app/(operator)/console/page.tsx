"use client";

import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ActivityFeed } from "@/components/operator/activity-feed";
import { FindingsList } from "@/components/operator/findings-list";
import { StatusBadge } from "@/components/operator/status-badge";
import { useTask } from "@/lib/task-context";
import { mockFindings } from "@/lib/mock-data";
import { cn } from "@/lib/utils";

function StatCard({
  label,
  value,
  mono,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <Card size="sm">
      <CardContent>
        <p className="text-xs text-muted-foreground">{label}</p>
        <p className={cn("mt-1 truncate text-sm font-medium", mono && "font-mono")}>
          {value}
        </p>
      </CardContent>
    </Card>
  );
}

export default function ConsolePage() {
  const { status, target, toolCallCount, events, findings: liveFindings } =
    useTask();
  const recent = [...events].reverse().slice(0, 5);
  const findings = liveFindings.length > 0 ? liveFindings : mockFindings;

  return (
    <div className="space-y-6">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold">Console</h1>
          <p className="text-sm text-muted-foreground">
            Overview of the current red-team run.
          </p>
        </div>
        <StatusBadge status={status} />
      </header>

      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard label="Target" value={target || "—"} mono />
        <StatCard label="Tool calls" value={String(toolCallCount)} />
        <StatCard label="Flags captured" value="0" />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Recent activity</CardTitle>
            <CardDescription>Latest reasoning and tool calls.</CardDescription>
          </CardHeader>
          <CardContent>
            <ActivityFeed events={recent} />
            <Link
              href="/activity"
              className={cn(buttonVariants({ variant: "link" }), "mt-2 px-0")}
            >
              View full activity →
            </Link>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Findings</CardTitle>
            <CardDescription>Issues and captured flags.</CardDescription>
          </CardHeader>
          <CardContent>
            <FindingsList findings={findings} />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
