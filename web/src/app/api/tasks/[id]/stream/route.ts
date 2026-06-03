export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const AGENT_URL = process.env.AGENT_URL || "http://localhost:8000";

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;

  const upstream = await fetch(`${AGENT_URL}/tasks/${id}/stream`, {
    headers: { Accept: "text/event-stream" },
    cache: "no-store",
  });

  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "Connection": "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
}
