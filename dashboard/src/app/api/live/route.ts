import { liveSnapshot } from "@/lib/live/snapshot";

// Public and read-only (no login): the /live page polls this every 3 seconds. GET only; nothing here writes.
export const dynamic = "force-dynamic";

export async function GET() {
  try {
    return Response.json(await liveSnapshot(), { headers: { "Cache-Control": "no-store" } });
  } catch (e) {
    console.error("live_failed", (e as Error).name);
    return Response.json({ error: "Live data is unavailable right now." }, { status: 503, headers: { "Cache-Control": "no-store" } });
  }
}
