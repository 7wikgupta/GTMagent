import { apiViewer } from "@/lib/auth";
import { createDraftJob, draftReadiness, startDraftJob } from "@/lib/drafts";

// "Draft email": queues a job for the worker, or starts the draft workflow when the worker is offline
// (D104). The page polls /api/draft-jobs/[id]. Nothing here sends email.
export async function POST(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const a = await apiViewer();
  if ("deny" in a) return a.deny;
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id)) return Response.json({ error: "Contact not found." }, { status: 404 });
  const notReady = draftReadiness(a.viewer.role);
  if (notReady) return Response.json({ error: notReady }, { status: 409 });
  const body = await req.json().catch(() => ({}));
  const replaces = typeof body?.replaces === "string" && /^[0-9a-f-]{36}$/.test(body.replaces) ? body.replaces : null;
  const job = await createDraftJob(id, a.viewer.email, replaces);
  if ("error" in job) return Response.json({ error: job.error }, { status: job.status });

  await startDraftJob(job.jobId);
  return Response.json({ jobId: job.jobId });
}
