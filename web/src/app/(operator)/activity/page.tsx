"use client";

import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import { ActivityFeed } from "@/components/operator/activity-feed";
import { useTask } from "@/lib/task-context";

export default function ActivityPage() {
  const { events } = useTask();
  const feed = [...events].reverse();

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold">Activity</h1>
        <p className="text-sm text-muted-foreground">
          Full reasoning and tool-call timeline (UTC).
        </p>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>Timeline</CardTitle>
          <CardDescription>{events.length} events</CardDescription>
        </CardHeader>
        <CardContent>
          <ScrollArea className="h-[60vh] pr-4">
            <ActivityFeed events={feed} />
          </ScrollArea>
        </CardContent>
      </Card>
    </div>
  );
}
