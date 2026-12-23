import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { reviewDeps, reviewer } from "@/lib/review/deps.ts";
import { changeTestInbox } from "@/lib/review/service.ts";

// Team only (D60): change the test inbox, within TEST_INBOX_ALLOWLIST. Logged and announced.
export async function POST(req: Request) {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const b = await req.json().catch(() => null);
  if (typeof b?.address !== "string") return Response.json({ error: "Bad request." }, { status: 400 });
  const r = await changeTestInbox(reviewDeps(), reviewer(a.viewer), b.address.slice(0, 254));
  return Response.json(r, { status: r.ok ? 200 : r.status });
}
