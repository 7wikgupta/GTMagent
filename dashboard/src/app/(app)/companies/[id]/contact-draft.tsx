"use client";
import { useEffect, useState } from "react";
import type { DraftJobView } from "@/lib/drafts";
import { DRAFT_STATUS, PERSONALISATION, words } from "@/lib/draft-labels";
import { Badge, Button, LinkButton } from "@/components/ui";

const ACTIVE = ["queued", "researching", "drafting"];

export function ContactDraft({ contactId, companyId, initial, notReady, allowed }: {
  contactId: string; companyId: string; initial: DraftJobView | null; notReady: string | null; allowed: boolean;
}) {
  const [job, setJob] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const activeId = job && ACTIVE.includes(job.state) ? job.id : null;

  useEffect(() => {
    if (!activeId) return;
    const t = setInterval(async () => {
      const r = await fetch(`/api/draft-jobs/${activeId}`).catch(() => null);
      if (r?.ok) setJob(await r.json());
    }, 3000);
    return () => clearInterval(t);
  }, [activeId]);

  const start = async (replaces?: string) => {
    setBusy(true);
    setError(null);
    const r = await fetch(`/api/contacts/${contactId}/draft`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(replaces ? { replaces } : {}) }).catch(() => null);
    const j = await r?.json().catch(() => null);
    if (r?.ok) {
      const s = await fetch(`/api/draft-jobs/${j.jobId}`).catch(() => null);
      if (s?.ok) setJob(await s.json());
    } else setError(j?.error ?? "Couldn't start drafting. Try again.");
    setBusy(false);
  };

  const box = "w-full max-w-md space-y-2 rounded-lg border p-4 text-sm";
  if (job?.draft) {
    const st = DRAFT_STATUS[job.draft.status] ?? DRAFT_STATUS.pending;
    return (
      <div className={`${box} ${st.tone === "red" ? "border-red-200" : "border-emerald-200"}`}>
        <div className="flex flex-wrap gap-2">
          {job.draft.status === "pending" ? <Badge tone="green">Draft ready</Badge> : null}
          <Badge tone={st.tone}>{st.label}</Badge>
          {job.draft.personalisation === "evidence_only" ? <Badge>Evidence only</Badge> : null}
        </div>
        <p className="font-semibold">“{job.draft.subject}”</p>
        <p className="text-muted">
          {job.draft.words} words · {job.draft.personalisation === "evidence_only"
            ? "nothing usable from the last 30 days, so it opens with this company's evidence"
            : PERSONALISATION[job.draft.personalisation]}
        </p>
        <div className="flex flex-wrap gap-2">
          <LinkButton href={`/companies/${companyId}/drafts/${job.draft.id}`}>{job.draft.status === "pending" ? "Review draft →" : "Open draft →"}</LinkButton>
          {job.canRedraft ? (
            <Button disabled={busy || !!notReady} onClick={() => start(job.draft!.id)}>{busy ? "Starting…" : "Draft again"}</Button>
          ) : null}
        </div>
        {error ? <p className="text-red-800">{error}</p> : null}
      </div>
    );
  }
  if (activeId && job) {
    const sources = job.progress.sources ?? [];
    return (
      <div className={`${box} border-line`} role="status" aria-live="polite">
        {job.state === "drafting" ? (
          <>
            <p className="font-semibold motion-safe:animate-pulse">Writing the draft…</p>
            <p>Found {job.progress.facts_kept ?? 0} usable facts. Angle chosen: <b>{words(job.progress.angle)}</b>.</p>
            <p className="text-muted">{job.progress.why}. Every line is checked against its source before saving.</p>
          </>
        ) : (
          <>
            <p className="font-semibold motion-safe:animate-pulse">{job.state === "queued" ? "Starting…" : "Researching the last 30 days…"}</p>
            {sources.length ? (
              <p>{[...new Set(sources.filter((s) => s.state !== "skipped").map((s) => s.source))].map((s) => `${words(s)} ✓`).join(" · ")}</p>
            ) : null}
            <p className="text-muted">Usually takes a few minutes. You can leave this page.</p>
          </>
        )}
      </div>
    );
  }
  const failed = job?.state === "draft_failed";
  if (!allowed && !failed) return <p className="max-w-xs text-sm text-muted">Drafts are available once the company is qualified.</p>;
  return (
    <div className={failed ? `${box} border-red-200` : "max-w-md space-y-2 text-sm"}>
      {failed ? (
        <>
          <Badge tone="red">Draft failed</Badge>
          <p>{job.error}</p>
          {job.detail ? <p className="break-words text-xs text-muted">Team only: {job.detail}</p> : null}
        </>
      ) : null}
      <Button variant={failed ? "outline" : "primary"} disabled={busy || !!notReady || !allowed} onClick={() => start()}>
        {busy ? "Starting…" : failed ? "Try again" : "Draft email"}
      </Button>
      {notReady ? <p className="text-muted">{notReady}</p> : null}
      {error ? <p className="text-red-800">{error}</p> : null}
    </div>
  );
}
