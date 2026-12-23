import { apiViewer } from "@/lib/auth";
import { phase3Ready } from "@/lib/schema";
import { reviewDeps, reviewer } from "@/lib/review/deps.ts";
import { submitReview } from "@/lib/review/service.ts";

// Approve, edit-and-send, or reject. Capture and the status change commit together before anything is sent;
// the email only ever goes to the test inbox (D54). Signed-in client and team users can review (D65).
export async function POST(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const a = await apiViewer();
  if ("deny" in a) return a.deny;
  if (!(await phase3Ready())) return Response.json({ error: "Review and sending are coming online soon." }, { status: 503 });
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id)) return Response.json({ error: "Draft not found." }, { status: 404 });
  const b = await req.json().catch(() => null);
  if (!b || !["send", "reject"].includes(b.decision)) return Response.json({ error: "Bad request." }, { status: 400 });
  const str = (v: unknown, n: number) => (typeof v === "string" ? v.slice(0, n) : "");
  const list = (v: unknown) => (Array.isArray(v) ? v.filter((x) => typeof x === "string").map((x) => x.slice(0, 500)).slice(0, 30) : []);
  const r = await submitReview(reviewDeps(), id, reviewer(a.viewer), {
    decision: b.decision, subject: str(b.subject, 500), body: str(b.body, 10_000),
    recipient: { name: str(b.recipient?.name, 200), role: str(b.recipient?.role, 200) || null, email: str(b.recipient?.email, 254) },
    reason: str(b.reason, 40) || null, note: str(b.note, 2000) || null,
    warningsShown: list(b.warningsShown), blockingSeen: list(b.blockingSeen),
  });
  return Response.json(r, { status: r.ok ? 200 : r.status });
}
