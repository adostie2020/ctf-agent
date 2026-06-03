// Domain types for the CTF operator console.

export type AgentStatus = "idle" | "running" | "paused" | "error";

/** Known security tool names (used for styling). The agent may also call brain
 *  memory tools (r/s/ss/p/f/a/rr), so a ToolCall's name is a free string. */
export type ToolName =
  | "http_request"
  | "ffuf"
  | "nmap"
  | "sqlmap"
  | "nikto";

export type ToolCallStatus = "pending" | "done" | "error";

export interface ToolCall {
  /** Anthropic tool_use id — pairs a call with its streamed result. */
  id: string;
  name: string;
  /** Short human-readable label for the call. */
  summary: string;
  /** Sanitized request preview (high-level, not a runnable exploit). */
  request?: string;
  /** Tool output, streamed back once the call completes. */
  response?: string;
  status: ToolCallStatus;
  durationMs?: number;
}

export type ActivityKind = "reasoning" | "tool_call" | "system";

export interface ActivityEvent {
  id: string;
  /** ISO-8601 timestamp. */
  ts: string;
  kind: ActivityKind;
  /** Present for "reasoning" and "system" events. */
  text?: string;
  /** Present for "tool_call" events. */
  tool?: ToolCall;
}

export type FindingSeverity = "info" | "low" | "medium" | "high" | "critical";

/** Outcome of checking a reported finding against the target's ground truth. */
export type VerificationStatus =
  | "verified" // matched a known vuln the target reports as solved/exploited
  | "unconfirmed" // matched a known vuln, but not proven solved
  | "unmatched" // no known vuln matched the claim
  | "unverifiable"; // target exposes no ground-truth source

export interface FindingVerification {
  status: VerificationStatus;
  /** Stable identifier of the matched known vulnerability (e.g. Juice Shop challenge key). */
  challengeKey?: string;
  challengeName?: string;
  category?: string;
  difficulty?: number;
  /** ISO-8601 timestamp of when verification ran. */
  checkedAt?: string;
  note?: string;
}

export interface Finding {
  id: string;
  title: string;
  severity: FindingSeverity;
  /** Host or URL the finding relates to. */
  target: string;
  detail: string;
  /** Set when this finding captured the opponent's flag. */
  capturedFlag?: string;
  /** Present when the harness verified the finding against the target's ground truth. */
  verification?: FindingVerification;
  ts: string;
}

export type ScopeStatus = "in-scope" | "out-of-scope";

export interface Target {
  id: string;
  name: string;
  url: string;
  scope: ScopeStatus;
}

export interface AgentState {
  status: AgentStatus;
  /** URL of the target the agent is currently working. */
  target?: string;
  /** ISO-8601 timestamp of the current run's start. */
  startedAt?: string;
  model?: string;
  flagsCaptured: number;
  toolCalls: number;
}
