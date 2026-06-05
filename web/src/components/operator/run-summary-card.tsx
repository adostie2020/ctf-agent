import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { AgentStatus } from "@/lib/types";

/**
 * The agent's final wrap-up of the last run. Renders only once a run has
 * finished (status === "idle") and a non-empty summary is available.
 */
export function RunSummaryCard({
  status,
  result,
}: {
  status: AgentStatus;
  result: string | null;
}) {
  if (status !== "idle" || !result || !result.trim()) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Run summary</CardTitle>
        <CardDescription>The agent&apos;s wrap-up of the last run.</CardDescription>
      </CardHeader>
      <CardContent>
        <p className="whitespace-pre-wrap text-sm text-muted-foreground">
          {result}
        </p>
      </CardContent>
    </Card>
  );
}
