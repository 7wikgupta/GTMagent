"use client";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui";

type Run = { id: string; status: string; started_at: string; github_run_url: string | null; qualified: number; flagged: number; dropped: number; waiting: number };

export function RunNowButton({ disabledReason }: { disabledReason: string | null }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [started, setStarted] = useState<{ at: number; runsUrl: string; runUrl: string | null } | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (!started) return;
    const poll = async () => {
      const r = await fetch("/api/run-status");
      if (!r.ok) return;
      const { run } = (await r.json()) as { run: Run | null };
      if (run && new Date(run.started_at).getTime() >= started.at - 60_000) {
        setRun(run);
        if (run.status !== "running" && timer.current) {
          clearInterval(timer.current);
          router.refresh();
        }
      }
    };
    timer.current = setInterval(poll, 10_000);
    return () => {
      if (timer.current) clearInterval(timer.current);
    };
  }, [started, router]);

  return (
    <div className="space-y-3">
      <Button
        disabled={!!disabledReason || busy || (!!started && (!run || run.status === "running"))}
        onClick={async () => {
          setBusy(true);
          setError(null);
          const r = await fetch("/api/run-now", { method: "POST" });
          const j = await r.json().catch(() => ({}));
          setBusy(false);
          if (!r.ok) return setError(j.error ?? "Couldn't start the run");
          setStarted({ at: Date.now(), runsUrl: j.runsUrl, runUrl: j.runUrl });
        }}
      >
        {busy ? "Starting…" : "Run now"}
      </Button>
      {disabledReason ? <p className="text-sm text-muted">{disabledReason}</p> : null}
      {error ? <p className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</p> : null}
      {started ? (
        <div className="rounded-lg bg-brand-soft p-3 text-sm">
          <p className="font-medium">Run started.</p>
          <a className="text-brand underline" href={run?.github_run_url ?? started.runUrl ?? started.runsUrl} target="_blank" rel="noreferrer">
            Open the GitHub Actions run
          </a>
          <p className="mt-1 text-muted">
            {!run ? "Waiting for the run to start (GitHub can take a minute)…"
              : run.status === "running" ? "Running… this page updates when it finishes."
              : `Finished: ${run.status.replaceAll("_", " ")} · ${run.qualified} qualified, ${run.flagged} flagged, ${run.dropped} dropped, ${run.waiting} waiting.`}
          </p>
        </div>
      ) : null}
    </div>
  );
}
