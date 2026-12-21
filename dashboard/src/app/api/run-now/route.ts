import { apiViewer } from "@/lib/auth";
import { creditState, dispatchWorkflow, githubConfig, runInProgress } from "@/lib/ops";

// D18: team-only "Run now" → GitHub workflow_dispatch with a fine-grained token
// (this repo only, Actions read/write). The workflow's concurrency group makes a
// second trigger wait; we also refuse here when a run is in progress or credits are 0.
export async function POST() {
  const a = await apiViewer(true);
  if ("deny" in a) return a.deny;
  const gh = githubConfig();
  if (!gh.token || !gh.repo) {
    return Response.json({ error: "Run now is not configured (GITHUB_DISPATCH_TOKEN / GITHUB_REPO missing in Vercel)." }, { status: 500 });
  }
  const [credits, busy] = await Promise.all([creditState(), runInProgress()]);
  if (credits.state === "out") return Response.json({ error: "Page-fetch credits are 0. Top up first." }, { status: 409 });
  if (busy) return Response.json({ error: "A run is already in progress." }, { status: 409 });

  const r = await dispatchWorkflow(gh.workflow, { trigger: "manual", requested_by: a.viewer.email }, "Run now");
  if (!r.ok) {
    const error = r.reason === "token"
      ? "Run now is unavailable: GitHub token expired. Generate a new one and update it in Vercel."
      : `GitHub rejected the request ${r.detail}`;
    return Response.json({ error }, { status: 502 });
  }
  return Response.json({ ok: true, runsUrl: r.runsUrl, runUrl: r.runUrl });
}
