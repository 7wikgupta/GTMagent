import { apiViewer } from "@/lib/auth";
import { checkBetterFetchBalance } from "@/lib/ops";

// Team only: calls BetterFetch's account endpoint on the server (key never sent to the browser).
export async function POST() {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  try {
    const r = await checkBetterFetchBalance();
    return Response.json(r);
  } catch (e) {
    return Response.json({ error: (e as Error).message }, { status: 502 });
  }
}
