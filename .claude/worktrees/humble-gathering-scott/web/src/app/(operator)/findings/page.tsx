"use client";

import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FindingsList } from "@/components/operator/findings-list";
import { useTask } from "@/lib/task-context";
import { mockFindings } from "@/lib/mock-data";

export default function FindingsPage() {
  const { findings: liveFindings } = useTask();
  // Show findings reported by the running agent; fall back to the static demo
  // set when no task has produced any yet.
  const findings = liveFindings.length > 0 ? liveFindings : mockFindings;
  const isLive = liveFindings.length > 0;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold">Findings</h1>
        <p className="text-sm text-muted-foreground">
          Vulnerabilities found and flags captured.
        </p>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>All findings</CardTitle>
          <CardDescription>
            {findings.length} total{isLive ? "" : " (sample data)"}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <FindingsList findings={findings} />
        </CardContent>
      </Card>
    </div>
  );
}
