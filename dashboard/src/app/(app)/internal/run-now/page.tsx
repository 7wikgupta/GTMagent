import { requireTeam } from "@/lib/auth";
import { creditState, githubConfig, runInProgress } from "@/lib/ops";
import { Card, CardHeader } from "@/components/ui";
import { RunNowButton } from "./run-now-button";

export default async function RunNowPage() {
  await requireTeam();
  const [c, busy] = await Promise.all([creditState(), runInProgress()]);
  const gh = githubConfig();
  const reason = !gh.token || !gh.repo
    ? "Run now isn't configured: set GITHUB_DISPATCH_TOKEN and GITHUB_REPO in Vercel."
    : c.state === "out"
      ? "Disabled: the page-fetch credit balance is 0."
      : busy
        ? "Disabled: a run is already in progress."
        : null;
  return (
    <Card>
      <CardHeader title="Run now" sub="Starts the pipeline on GitHub Actions right away. Two runs never overlap." />
      <div className="p-5">
        <RunNowButton disabledReason={reason} />
      </div>
    </Card>
  );
}
