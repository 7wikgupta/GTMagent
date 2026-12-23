import { apiViewer } from "@/lib/auth";
import { sql } from "@/lib/db";
import { createDraftJob, draftReadiness } from "@/lib/drafts";
import { dispatchWorkflow, githubConfig } from "@/lib/ops";

// "Draft email": queues a job and starts the draft workflow. Research takes longer than a
// web request may, so the page polls /api/draft-jobs/[id]. Nothing here sends email.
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

  // The workflow's logs are public, so it only gets the job id.
  const r = await dispatchWorkflow(githubConfig().draftWorkflow, { job_id: job.jobId }, "Draft email");
  if (!r.ok) {
    await sql`update draft_jobs set state = 'draft_failed', error = 'Drafting couldn''t be started. Please try again later.',
              error_detail = ${`${r.reason}: ${r.detail}`}, finished_at = now() where id = ${job.jobId} and state = 'queued'`;
  }
  return Response.json({ jobId: job.jobId });
}
