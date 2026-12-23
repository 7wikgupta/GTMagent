import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { reviewDeps, reviewer } from "@/lib/review/deps.ts";
import { sendTestEmail } from "@/lib/review/service.ts";

// Team only: a one-line delivery check to the current test inbox, through the same guard as every send.
export async function POST() {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const r = await sendTestEmail(reviewDeps(), reviewer(a.viewer));
  return Response.json(r, { status: r.ok ? 200 : r.status });
}
