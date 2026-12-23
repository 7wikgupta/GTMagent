import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { dispatchRetrieval } from "@/lib/review/deps.ts";

// Team only: re-run retrieval for one draft (debug view). The GitHub job logs only ids and counts.
export async function POST(req: Request) {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const b = await req.json().catch(() => null);
  if (!/^[0-9a-f-]{36}$/.test(b?.draftId ?? "")) return Response.json({ error: "Bad request." }, { status: 400 });
  const r = await dispatchRetrieval(b.draftId);
  return Response.json(r.ok ? { ok: true } : { error: "Couldn't start the retrieval job." }, { status: r.ok ? 200 : 502 });
}
