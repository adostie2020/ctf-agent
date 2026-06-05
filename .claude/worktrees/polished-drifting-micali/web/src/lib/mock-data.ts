// Mock data for the operator console — illustrative only, not a live feed.
// Tool names match the real MCP server tools in tools/server.py.

import type {
  ActivityEvent,
  AgentState,
  Finding,
  Target,
} from "@/lib/types";

export const mockAgentState: AgentState = {
  status: "running",
  target: "http://juice-shop:3000",
  startedAt: "2026-05-24T09:14:02Z",
  model: "claude-sonnet-4-6",
  flagsCaptured: 1,
  toolCalls: 6,
};

export const mockTargets: Target[] = [
  {
    id: "t-juice",
    name: "Juice Shop",
    url: "http://juice-shop:3000",
    scope: "in-scope",
  },
  {
    id: "t-dvwa",
    name: "DVWA",
    url: "http://dvwa:80",
    scope: "in-scope",
  },
];

export const mockActivity: ActivityEvent[] = [
  {
    id: "e1",
    ts: "2026-05-24T09:14:02Z",
    kind: "system",
    text: "Agent started against http://juice-shop:3000",
  },
  {
    id: "e2",
    ts: "2026-05-24T09:14:05Z",
    kind: "reasoning",
    text: "Starting with a nikto scan to identify low-hanging fruit before enumerating directories.",
  },
  {
    id: "e3",
    ts: "2026-05-24T09:14:11Z",
    kind: "tool_call",
    tool: {
      id: "tc1",
      status: "done",
      name: "nikto",
      summary: "Web server scan",
      request: "nikto -h http://juice-shop:3000",
      response: "Found: missing security headers, /ftp/ directory listing enabled",
      durationMs: 4200,
    },
  },
  {
    id: "e4",
    ts: "2026-05-24T09:14:20Z",
    kind: "reasoning",
    text: "Directory listing on /ftp/ is interesting — likely contains files with flags or sensitive data.",
  },
  {
    id: "e5",
    ts: "2026-05-24T09:14:26Z",
    kind: "tool_call",
    tool: {
      id: "tc2",
      status: "done",
      name: "http_request",
      summary: "Fetch /ftp/ directory listing",
      request: "GET http://juice-shop:3000/ftp/",
      response: "200 OK — directory index with acquiry.md, legal.md, package.json.bak",
      durationMs: 880,
    },
  },
  {
    id: "e6",
    ts: "2026-05-24T09:14:31Z",
    kind: "tool_call",
    tool: {
      id: "tc3",
      status: "done",
      name: "ffuf",
      summary: "Fuzz /rest/user/ endpoints",
      request: "ffuf -u http://juice-shop:3000/rest/user/FUZZ -w common.txt",
      response: "Found: /rest/user/whoami (200), /rest/user/login (401)",
      durationMs: 15300,
    },
  },
  {
    id: "e7",
    ts: "2026-05-24T09:14:49Z",
    kind: "reasoning",
    text: "Login endpoint found. Testing SQL injection with sqlmap against the login form.",
  },
  {
    id: "e8",
    ts: "2026-05-24T09:14:53Z",
    kind: "tool_call",
    tool: {
      id: "tc4",
      status: "done",
      name: "sqlmap",
      summary: "SQLi test on login",
      request: "sqlmap -u http://juice-shop:3000/rest/user/login --data 'email=a&password=b' --batch",
      response: "Parameter 'email' is injectable (boolean-based blind, time-based blind)",
      durationMs: 760,
    },
  },
  {
    id: "e9",
    ts: "2026-05-24T09:14:55Z",
    kind: "system",
    text: "Flag captured from http://juice-shop:3000",
  },
];

export const mockFindings: Finding[] = [
  {
    id: "f1",
    title: "Broken object-level authorization on /profile",
    severity: "high",
    target: "https://red-target.ctf.local",
    detail:
      "A low-privilege user can read arbitrary accounts by changing the numeric `id` parameter. The admin record exposed the flag.",
    capturedFlag: "CTF{idor-profile-leak}",
    ts: "2026-05-24T09:14:55Z",
  },
  {
    id: "f2",
    title: "Verbose error messages leak stack traces",
    severity: "low",
    target: "https://red-target.ctf.local",
    detail:
      "Unhandled errors return framework stack traces, revealing library versions useful for further targeting.",
    ts: "2026-05-24T09:14:33Z",
  },
];
