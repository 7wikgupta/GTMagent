import { apiViewer } from "@/lib/auth";
import { sql } from "@/lib/db";

// Team only: latest run, polled by the Run now page to update when the run finishes.
export async function GET() {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  const [run] = await sql`select id, status, trigger, started_at, finished_at, github_run_url,
                                 qualified, flagged, dropped, waiting
                          from runs order by started_at desc limit 1`;
  return Response.json({ run: run ?? null });
}
