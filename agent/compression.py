"""Cap + compress large MCP tool output before it enters the agent transcript.

Phase 1 ITPM fix: big `ffuf`/`nmap`/`sqlmap`/`nikto` blobs were appended to the
Claude `messages` list verbatim and re-transmitted on every subsequent turn, so
per-minute input volume grew until it blew past the tier-1 input-tokens-per-minute
limit. This module bounds a single tool result before it's pinned into the
transcript: under-cap output passes through untouched, over-cap output is persisted
in full to disk and replaced in the transcript with a short, Haiku-distilled summary
plus an on-disk pointer.

Self-contained and dependency-light so the wiring in `main.py` stays minimal and
this can be tested in isolation.
"""

import os

# Bound a single tool result before it enters `messages`: ~6K characters
# (~1.5K tokens; ~6 KB for the ASCII-dominant output these tools emit). Matches
# the handoff's "~6 KB" guidance. Compared against len(raw) (characters), so for
# multibyte output the byte size differs — the on-disk-size message below reports
# true bytes. Output at or below this passes through unchanged; larger output is
# persisted to disk and compressed.
TOOL_OUTPUT_CAP = 6144

# Cheap "second model" used only to distill over-cap blobs. Kept separate from the
# main loop's claude-sonnet-4-6 (handoff-chosen; do not "upgrade").
COMPRESSION_MODEL = "claude-haiku-4-5"

_COMPRESSION_SYSTEM = (
    "You compress raw security-tool output into a terse summary for another "
    "security agent. Keep ONLY salient signal: open ports + services, discovered "
    "paths + their status codes, injectable or interesting parameters, error "
    "signatures, and auth/credential findings. Drop banners, progress bars, and "
    "repetition. Be terse — bullet points, no preamble. If nothing salient is "
    "present, say so in one line."
)


def _persist_full_output(results_dir: str, task_id: str, tool_id: str, raw: str) -> None:
    """Write the full tool output to results/<task_id>/tool-<id>.txt. Best-effort,
    guarded like main._persist_finding — persistence must never break a run."""
    try:
        task_dir = os.path.join(results_dir, task_id)
        os.makedirs(task_dir, exist_ok=True)
        with open(os.path.join(task_dir, f"tool-{tool_id}.txt"), "w") as fh:
            fh.write(raw)
    except Exception:
        pass


def _truncated(raw: str, pointer: str) -> str:
    """Hard-truncation fallback when compression is unavailable. Never raises."""
    return raw[:TOOL_OUTPUT_CAP] + f"\n\n[truncated; full output saved to {pointer}]"


async def _compress_output(client, tool_name: str, raw: str) -> str:
    """Distill an over-cap blob to salient findings via one Haiku call.

    Raises on API failure (e.g. a 429) — the caller decides the fallback.
    """
    resp = await client.messages.create(
        model=COMPRESSION_MODEL,
        max_tokens=512,
        system=_COMPRESSION_SYSTEM,
        messages=[
            {
                "role": "user",
                "content": (
                    f"Tool: {tool_name}\n"
                    f"Raw output ({len(raw)} chars):\n\n{raw}"
                ),
            }
        ],
    )
    return "".join(b.text for b in resp.content if b.type == "text").strip()


async def ingest_tool_output(
    client,
    task_id: str,
    tool_id: str,
    tool_name: str,
    raw: str,
    *,
    results_dir: str,
) -> str:
    """Return a transcript-safe version of one MCP tool result.

    - At or below TOOL_OUTPUT_CAP: returned unchanged (under-cap passes through).
    - Over cap: the full blob is persisted to results/<task_id>/tool-<id>.txt, then
      Haiku distills the salient findings and we return that summary plus an on-disk
      pointer. If the Haiku call itself fails (e.g. a 429), we fall back to a hard
      truncation of `raw` so compression can never kill a run.

    The returned string is what both gets appended to `messages` (holding ITPM flat)
    and streamed to the operator console; the full blob lives on disk + in events.jsonl.
    """
    if len(raw) <= TOOL_OUTPUT_CAP:
        return raw

    _persist_full_output(results_dir, task_id, tool_id, raw)
    # Repo-relative pointer: RESULTS_DIR (/app/results) is bind-mounted to the
    # repo-root results/, so this is the path an operator opens on the host — keep
    # it relative rather than echoing the container-absolute results_dir.
    pointer = f"results/{task_id}/tool-{tool_id}.txt"
    n_bytes = len(raw.encode("utf-8"))

    try:
        summary = await _compress_output(client, tool_name, raw)
    except Exception:
        # Any failure (a 429, a teardown race, anything) degrades to truncation —
        # compression must never kill a run.
        return _truncated(raw, pointer)

    if not summary:
        return _truncated(raw, pointer)

    return f"{summary}\n\n[Full output ({n_bytes} bytes) saved to {pointer}]"
