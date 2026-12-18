import { apiViewer } from "@/lib/auth";
import { creditState, githubConfig, runInProgress, slackAlert } from "@/lib/ops";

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

  const r = await fetch(`https://api.github.com/repos/${gh.repo}/actions/workflows/${gh.workflow}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${gh.token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: gh.ref, inputs: { trigger: "manual", requested_by: a.viewer.email } }),
  });
  const runsUrl = `https://github.com/${gh.repo}/actions/workflows/${gh.workflow}`;
  if (r.status === 401 || r.status === 403) {
    const msg = "Run now is unavailable: GitHub token expired. Generate a new one and update it in Vercel.";
    await slackAlert("Run now failed: GitHub token rejected", [
      `GitHub returned ${r.status} for the workflow dispatch requested by ${a.viewer.email}.`,
      "Generate a new fine-grained token (this repo only, Actions: read and write) and update GITHUB_DISPATCH_TOKEN in Vercel.",
    ]);
    return Response.json({ error: msg }, { status: 502 });
  }
  if (!r.ok) {
    const t = await r.text();
    return Response.json({ error: `GitHub rejected the request (${r.status}): ${t.slice(0, 200)}` }, { status: 502 });
  }
  let runUrl: string | null = null;
  try {
    const j = await r.json(); // newer API versions may return run details; 204 has no body
    runUrl = j?.html_url ?? null;
  } catch {}
  return Response.json({ ok: true, runsUrl, runUrl });
}
