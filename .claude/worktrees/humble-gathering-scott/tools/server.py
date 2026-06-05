import asyncio
import json

import httpx
from mcp.server import Server
from mcp.server.sse import SseServerTransport
from mcp.types import TextContent, Tool
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Mount, Route

MAX_OUTPUT = 8192

server = Server("security-tools")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="http_request",
            description=(
                "Make an HTTP request. Returns status code, headers, and body. "
                "Use for manual exploitation: cookie manipulation, payload injection, "
                "auth bypass, token replay, etc."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "method": {
                        "type": "string",
                        "enum": ["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"],
                        "default": "GET",
                    },
                    "url": {"type": "string"},
                    "headers": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                    },
                    "body": {"type": "string"},
                    "follow_redirects": {"type": "boolean", "default": True},
                    "timeout": {"type": "integer", "default": 30},
                },
                "required": ["url"],
            },
        ),
        Tool(
            name="ffuf",
            description=(
                "Fuzz URLs, directories, parameters, or headers. "
                "Place FUZZ keyword in the URL. Defaults to dirb common.txt wordlist."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "URL with FUZZ placeholder, e.g. http://target/FUZZ",
                    },
                    "wordlist": {
                        "type": "string",
                        "default": "/usr/share/dirb/wordlists/common.txt",
                    },
                    "method": {"type": "string", "default": "GET"},
                    "extra_args": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Additional ffuf flags, e.g. [\"-fc\", \"404\", \"-H\", \"Cookie: session=abc\"]",
                    },
                },
                "required": ["url"],
            },
        ),
        Tool(
            name="nmap",
            description="Port and service scan. Use for initial recon of a target host.",
            inputSchema={
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Hostname or IP address"},
                    "args": {
                        "type": "string",
                        "default": "-sV --top-ports 100 --open",
                        "description": "nmap flags as a space-separated string",
                    },
                },
                "required": ["target"],
            },
        ),
        Tool(
            name="sqlmap",
            description=(
                "Test for SQL injection. Runs non-interactively (--batch). "
                "Put GET params in the URL; use data field for POST bodies."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "data": {
                        "type": "string",
                        "description": "POST body, e.g. 'username=admin&password=test'",
                    },
                    "extra_args": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Additional sqlmap flags, e.g. [\"--dbs\", \"--level=2\"]",
                    },
                },
                "required": ["url"],
            },
        ),
        Tool(
            name="nikto",
            description=(
                "Web server vulnerability scan. Finds misconfigs, outdated software, "
                "dangerous files, and known CVEs."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "Target URL or host, e.g. http://juice-shop:3000",
                    },
                    "extra_args": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                "required": ["target"],
            },
        ),
    ]


async def _run_cmd(cmd: list[str], timeout: int = 120) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return stdout.decode(errors="replace")[:MAX_OUTPUT]
    except asyncio.TimeoutError:
        return f"[timeout after {timeout}s]"
    except Exception as exc:
        return f"[error: {exc}]"


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "http_request":
        text = await _http_request(arguments)
    elif name == "ffuf":
        text = await _ffuf(arguments)
    elif name == "nmap":
        text = await _nmap(arguments)
    elif name == "sqlmap":
        text = await _sqlmap(arguments)
    elif name == "nikto":
        text = await _nikto(arguments)
    else:
        text = f"Unknown tool: {name}"
    return [TextContent(type="text", text=text)]


async def _http_request(args: dict) -> str:
    method = args.get("method", "GET").upper()
    url = args["url"]
    headers = args.get("headers", {})
    body = args.get("body")
    timeout = args.get("timeout", 30)
    follow_redirects = args.get("follow_redirects", True)

    try:
        async with httpx.AsyncClient(follow_redirects=follow_redirects, timeout=timeout) as client:
            resp = await client.request(method, url, headers=headers, content=body)
        hdrs = "\n".join(f"{k}: {v}" for k, v in resp.headers.items())
        return f"HTTP {resp.status_code}\n--- Headers ---\n{hdrs}\n--- Body ---\n{resp.text[:4096]}"
    except Exception as exc:
        return f"Request error: {exc}"


async def _ffuf(args: dict) -> str:
    url = args["url"]
    wordlist = args.get("wordlist", "/usr/share/dirb/wordlists/common.txt")
    method = args.get("method", "GET")
    extra = args.get("extra_args", [])

    cmd = ["ffuf", "-u", url, "-w", wordlist, "-X", method, "-json"] + extra
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
        raw = stdout.decode(errors="replace")
    except asyncio.TimeoutError:
        return "[ffuf timeout after 120s]"
    except Exception as exc:
        return f"[ffuf error: {exc}]"

    try:
        data = json.loads(raw)
        results = data.get("results", [])
        if not results:
            return "No results found."
        lines = [f"{r['status']} {r['length']}B  {r['url']}" for r in results]
        return f"Found {len(results)} result(s):\n" + "\n".join(lines[:100])
    except (json.JSONDecodeError, KeyError):
        return raw[:MAX_OUTPUT]


async def _nmap(args: dict) -> str:
    target = args["target"]
    flags = args.get("args", "-sV --top-ports 100 --open").split()
    return await _run_cmd(["nmap"] + flags + [target], timeout=120)


async def _sqlmap(args: dict) -> str:
    url = args["url"]
    extra = args.get("extra_args", [])
    cmd = ["sqlmap", "-u", url, "--batch", "--output-dir=/tmp/sqlmap"]
    if "data" in args:
        cmd += ["--data", args["data"]]
    cmd += extra
    return await _run_cmd(cmd, timeout=180)


async def _nikto(args: dict) -> str:
    target = args["target"]
    extra = args.get("extra_args", [])
    return await _run_cmd(["nikto", "-h", target] + extra, timeout=180)


# SSE transport
sse = SseServerTransport("/messages/")


async def handle_sse(request: Request) -> Response:
    try:
        async with sse.connect_sse(request.scope, request.receive, request._send) as streams:
            await server.run(streams[0], streams[1], server.create_initialization_options())
    except Exception:
        # SSE client disconnected; Starlette teardown race on request._send.
        # Treat as a clean close rather than an ASGI exception. (CancelledError
        # derives from BaseException, so normal cancellation still propagates.)
        pass
    return Response(status_code=204)


starlette_app = Starlette(
    routes=[
        Route("/sse", endpoint=handle_sse),
        Mount("/messages/", app=sse.handle_post_message),
    ]
)
