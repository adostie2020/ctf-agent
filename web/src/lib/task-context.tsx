"use client";

import * as React from "react";
import type {
  ActivityEvent,
  AgentStatus,
  Finding,
  FindingVerification,
  ToolCall,
} from "@/lib/types";

interface TaskState {
  taskId: string | null;
  status: AgentStatus;
  target: string;
  goal: string;
  events: ActivityEvent[];
  /** Findings reported by the agent during the current run, verified by the harness. */
  findings: Finding[];
  toolCallCount: number;
  /** ISO-8601 timestamp of the current run's start, or null when idle. */
  startedAt: string | null;
  /** Error message when status === "error". */
  error: string | null;
  /** Final run summary from the agent, or null when none yet. */
  result: string | null;
  startTask: (target: string, goal: string) => Promise<void>;
  stopTask: () => void;
}

const TaskContext = React.createContext<TaskState>({
  taskId: null,
  status: "idle",
  target: "",
  goal: "",
  events: [],
  findings: [],
  toolCallCount: 0,
  startedAt: null,
  error: null,
  result: null,
  startTask: async () => {},
  stopTask: () => {},
});

export function useTask() {
  return React.useContext(TaskContext);
}

function makeEvent(partial: Omit<ActivityEvent, "id" | "ts">): ActivityEvent {
  return { id: crypto.randomUUID(), ts: new Date().toISOString(), ...partial };
}

/** Map a raw snake_case finding dict (SSE payload or persisted JSON) to a Finding. */
function mapFinding(parsed: Record<string, unknown>): Finding {
  const rawVerification = parsed.verification as
    | Record<string, unknown>
    | undefined;
  const verification: FindingVerification | undefined = rawVerification
    ? {
        status:
          (rawVerification.status as FindingVerification["status"]) ??
          "unverifiable",
        challengeKey: rawVerification.challenge_key as string | undefined,
        challengeName: rawVerification.challenge_name as string | undefined,
        category: rawVerification.category as string | undefined,
        difficulty: rawVerification.difficulty as number | undefined,
        checkedAt: rawVerification.checked_at as string | undefined,
        note: rawVerification.note as string | undefined,
      }
    : undefined;
  return {
    id: (parsed.id as string) ?? crypto.randomUUID(),
    title: (parsed.title as string) ?? "Untitled finding",
    severity: (parsed.severity as Finding["severity"]) ?? "info",
    target: (parsed.target as string) ?? "",
    detail: (parsed.detail as string) ?? "",
    capturedFlag: (parsed.captured_flag as string) || undefined,
    verification,
    ts: (parsed.ts as string) ?? new Date().toISOString(),
  };
}

/** Merge findings by `id`, overlaying `incoming` onto `prev` (insertion order preserved). */
function mergeFindings(prev: Finding[], incoming: Finding[]): Finding[] {
  const byId = new Map<string, Finding>();
  for (const f of prev) byId.set(f.id, f);
  for (const f of incoming) byId.set(f.id, f);
  return Array.from(byId.values());
}

export function TaskProvider({ children }: { children: React.ReactNode }) {
  const [taskId, setTaskId] = React.useState<string | null>(null);
  const [status, setStatus] = React.useState<AgentStatus>("idle");
  const [target, setTarget] = React.useState("");
  const [goal, setGoal] = React.useState("");
  const [events, setEvents] = React.useState<ActivityEvent[]>([]);
  const [findings, setFindings] = React.useState<Finding[]>([]);
  const [toolCallCount, setToolCallCount] = React.useState(0);
  const [startedAt, setStartedAt] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<string | null>(null);
  const esRef = React.useRef<EventSource | null>(null);

  const stopTask = React.useCallback(() => {
    esRef.current?.close();
    esRef.current = null;
    setStatus((s) => (s === "running" ? "idle" : s));
    setEvents((prev) => [
      ...prev,
      makeEvent({ kind: "system", text: "Stream closed by operator." }),
    ]);
  }, []);

  const startTask = React.useCallback(
    async (targetUrl: string, taskGoal: string) => {
      esRef.current?.close();
      esRef.current = null;
      setError(null);
      setResult(null);
      setToolCallCount(0);
      setFindings([]);
      setTarget(targetUrl);
      setGoal(taskGoal);
      setStartedAt(new Date().toISOString());
      setStatus("running");
      setEvents([
        makeEvent({ kind: "system", text: `Agent started against ${targetUrl}` }),
      ]);

      let id: string;
      try {
        const res = await fetch("/api/tasks", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ target_url: targetUrl, goal: taskGoal }),
        });
        if (!res.ok) throw new Error(`POST /api/tasks returned ${res.status}`);
        const data = (await res.json()) as { task_id: string };
        id = data.task_id;
      } catch (e) {
        setStatus("error");
        setError(e instanceof Error ? e.message : "Failed to start task");
        return;
      }

      setTaskId(id);

      const es = new EventSource(`/api/tasks/${id}/stream`);
      esRef.current = es;

      es.onmessage = (e: MessageEvent) => {
        let parsed: Record<string, unknown>;
        try {
          parsed = JSON.parse(e.data as string) as Record<string, unknown>;
        } catch {
          return;
        }

        const type = parsed.type as string;

        if (type === "done") {
          const doneStatus = (parsed.status as string) ?? "done";
          const summary = (parsed.result as string) ?? null;
          if (doneStatus === "error") {
            setStatus("error");
            setError(summary ?? "Agent run failed");
          } else {
            setStatus("idle");
            setResult(summary);
          }
          // Best-effort hydrate from the durable findings store, merging by id so
          // we don't duplicate findings already streamed live.
          void (async () => {
            try {
              const res = await fetch(`/api/tasks/${id}/findings`);
              if (!res.ok) return;
              const raw = (await res.json()) as Record<string, unknown>[];
              const mapped = raw.map(mapFinding);
              setFindings((prev) => mergeFindings(prev, mapped));
            } catch {
              // best-effort
            }
          })();
          setEvents((prev) => [
            ...prev,
            makeEvent({
              kind: "system",
              text:
                doneStatus === "error"
                  ? `Run ended with error: ${parsed.result ?? "unknown"}`
                  : summary && summary.trim()
                    ? summary
                    : "Run complete.",
            }),
          ]);
          es.close();
          esRef.current = null;
          return;
        }

        if (type === "reasoning") {
          setEvents((prev) => [
            ...prev,
            makeEvent({ kind: "reasoning", text: parsed.content as string }),
          ]);
          return;
        }

        if (type === "tool_call") {
          const tool: ToolCall = {
            id: (parsed.id as string) ?? crypto.randomUUID(),
            name: parsed.name as string,
            summary: parsed.name as string,
            request: JSON.stringify(parsed.input ?? {}, null, 2),
            status: "pending",
          };
          setEvents((prev) => [...prev, makeEvent({ kind: "tool_call", tool })]);
          setToolCallCount((n) => n + 1);
          return;
        }

        if (type === "finding") {
          const finding = mapFinding(parsed);
          setFindings((prev) => [...prev, finding]);
          return;
        }

        if (type === "tool_result") {
          const resultId = parsed.id as string;
          const isError = Boolean(parsed.is_error);
          const content = (parsed.content as string) ?? "";
          // Attach the result to the matching tool_call event by id.
          setEvents((prev) =>
            prev.map((ev) =>
              ev.kind === "tool_call" && ev.tool?.id === resultId
                ? {
                    ...ev,
                    tool: {
                      ...ev.tool,
                      response: content,
                      status: isError ? "error" : "done",
                    },
                  }
                : ev,
            ),
          );
          return;
        }
      };

      es.onerror = () => {
        // EventSource fires onerror on normal stream close too; only surface a
        // real error while we still believe the run is in progress.
        setStatus((s) => {
          if (s === "running") {
            setError("Lost connection to the agent stream.");
            return "error";
          }
          return s;
        });
        es.close();
        esRef.current = null;
      };
    },
    [],
  );

  React.useEffect(() => () => esRef.current?.close(), []);

  return (
    <TaskContext.Provider
      value={{
        taskId,
        status,
        target,
        goal,
        events,
        findings,
        toolCallCount,
        startedAt,
        error,
        result,
        startTask,
        stopTask,
      }}
    >
      {children}
    </TaskContext.Provider>
  );
}
