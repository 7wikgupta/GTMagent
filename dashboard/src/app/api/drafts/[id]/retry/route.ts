import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { reviewDeps, reviewer } from "@/lib/review/deps.ts";
import { retrySend } from "@/lib/review/service.ts";

// Retry a failed send: same text, same Message-ID, still only to the test inbox.
export async function POST(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const a = await apiViewer();
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id)) return Response.json({ error: "Draft not found." }, { status: 404 });
  const r = await retrySend(reviewDeps(), id, reviewer(a.viewer));
  return Response.json(r, { status: r.ok ? 200 : r.status });
}
