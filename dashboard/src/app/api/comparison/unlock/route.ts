import { apiViewer } from "@/lib/auth";
import { grant, passwordMatches } from "@/lib/comparison-gate";

export async function POST(req: Request) {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  if (!process.env.COMPARISON_PASSWORD) return Response.json({ error: "COMPARISON_PASSWORD is not set" }, { status: 500 });
  const body = await req.json().catch(() => ({}));
  if (typeof body.password !== "string" || !passwordMatches(body.password)) {
    return Response.json({ error: "Wrong password" }, { status: 401 });
  }
  await grant(a.viewer.id);
  return Response.json({ ok: true });
}
