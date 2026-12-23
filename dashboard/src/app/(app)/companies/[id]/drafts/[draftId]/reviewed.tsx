"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import type { Run } from "@/lib/review/diff.ts";
import { DRAFT_STATUS, words } from "@/lib/draft-labels";
import { Badge, Button, Card, cx, fmtDate } from "@/components/ui";

export type ReviewedInfo = {
  status: string; action: string; reason: string | null; note: string | null; score: number; reviewer: string; reviewerRole: string;
  submittedAt: string; recipientChange: string; finalRecipient: { name: string; role: string | null; email: string };
  finalSubject: string | null; finalBody: string | null; diff: { subject?: Run[]; body?: Run[] };
  send: { state: string; error: string | null; sentAt: string | null; attempts: number } | null;
  lesson: string | null; lessonStatus: string; team: boolean; canRedraft: boolean; contactId: string; companyHref: string;
};

function Diff({ runs }: { runs: Run[] }) {
  return (
    <>
      {runs.map((r, i) => {
        const parts = r.text.split(/ ?¶ ?/);
        return parts.map((t, j) => (
          <span key={`${i}-${j}`}>
            {j ? <><br /><br /></> : null}
            {t ? <span className={cx(r.op === "insert" && "rounded bg-emerald-100 text-emerald-900", r.op === "delete" && "text-red-700 line-through decoration-red-500")}>{t}</span> : null}{" "}
          </span>
        ));
      })}
    </>
  );
}

export function Reviewed({ draftId, i, openWhy }: { draftId: string; i: ReviewedInfo; openWhy: () => void }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const st = DRAFT_STATUS[i.status] ?? { label: words(i.status), tone: "grey" as const };
  const post = async (url: string, body?: object) => {
    setBusy(true);
    setError(null);
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) }).catch(() => null);
    const j = await r?.json().catch(() => null);
    setBusy(false);
    if (r?.ok) router.refresh();
    else setError(j?.error ?? "Something went wrong. Try again.");
    return !!r?.ok;
  };

  return (
    <Card className="max-w-3xl space-y-4 p-7">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={st.tone}>{st.label}</Badge>
        <span className="text-muted">by {i.reviewer} ({i.reviewerRole}) · {fmtDate(i.submittedAt, true)}</span>
        {i.action !== "rejected" ? <span className="ml-auto text-muted">Changed: <b>{i.score}%</b> of the AI&apos;s words</span> : null}
      </div>
      {i.reason ? (
        <div className="rounded-lg bg-canvas p-3 text-sm">
          <p><span className="text-muted">Reason:</span> <b>{words(i.reason)}</b></p>
          <p><span className="text-muted">Note:</span> {i.note}</p>
          {i.team && i.lesson ? <p><span className="text-muted">Lesson (team):</span> {i.lesson}</p> : null}
          {i.team && !i.lesson && i.lessonStatus === "pending" ? <p className="text-muted">The lesson is being written.</p> : null}
        </div>
      ) : null}
      {i.action !== "rejected" ? (
        <div className="space-y-3 border-t border-line pt-4">
          <div className="text-sm text-muted">
            To: {i.finalRecipient.name}{i.finalRecipient.role ? `, ${i.finalRecipient.role}` : ""} &lt;{i.finalRecipient.email}&gt;
            {i.recipientChange !== "none" ? <> · <Badge tone="amber">{i.recipientChange === "address_only" ? "New address" : "Different person"}</Badge></> : null}
          </div>
          <div className="text-lg font-semibold">{i.diff.subject ? <Diff runs={i.diff.subject} /> : i.finalSubject}</div>
          <p className="leading-relaxed">{i.diff.body ? <Diff runs={i.diff.body} /> : i.finalBody}</p>
          {i.action === "edited" ? <p className="text-xs text-muted">Struck-through words were removed; highlighted words were added.</p> : null}
        </div>
      ) : null}
      {i.send ? (
        <div className="border-t border-line pt-4 text-sm">
          {i.send.state === "sent" ? <p><Badge tone="blue">Test mode</Badge> Delivered to the test inbox, not to {i.finalRecipient.name}{i.send.sentAt ? `, ${fmtDate(i.send.sentAt, true)}` : ""}.</p> : null}
          {i.send.state === "failed" ? (
            <div className="space-y-2">
              <p className="text-red-800">{i.send.error ?? "The email couldn't be sent."}</p>
              <Button disabled={busy} onClick={() => post(`/api/drafts/${draftId}/retry`)}>{busy ? "Retrying…" : "Retry sending"}</Button>
            </div>
          ) : null}
          {i.send.state === "sending" ? <p className="text-muted">Sending… If this doesn&apos;t change in a few minutes, our team can retry it.</p> : null}
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
        {i.canRedraft ? (
          <Button disabled={busy} onClick={async () => { if (await post(`/api/contacts/${i.contactId}/draft`, { replaces: draftId })) router.push(i.companyHref); }}>
            Draft again with this feedback
          </Button>
        ) : null}
        <button className="ml-auto text-sm font-medium text-brand" onClick={openWhy}>Why this email? →</button>
      </div>
      {error ? <p className="text-sm text-red-800" role="alert">{error}</p> : null}
    </Card>
  );
}
