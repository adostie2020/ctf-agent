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

export default function FindingsPage() {
  const { findings } = useTask();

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
            {findings.length} total
          </CardDescription>
        </CardHeader>
        <CardContent>
          <FindingsList findings={findings} />
        </CardContent>
      </Card>
    </div>
  );
}
