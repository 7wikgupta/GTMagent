"use client";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import type { Check, ClaimWarning } from "@/lib/review/checks.ts";
import { textChanged } from "@/lib/review/capture.ts";
import { NOTE_HINT, REASONS, noteProblem, type Reason } from "@/lib/review/reasons.ts";
import { classify, type Recipient } from "@/lib/review/recipient.ts";
import { Badge, Button, Card, cx } from "@/components/ui";

const CLAIM = "This line isn't from the research or evidence. Make sure it's true.";
type Mode = "same" | "address" | "person";

export function ReviewPanel({ draftId, original, subject: rawSubject, body: rawBody, companyName, companyHref, blocked, openWhy }: {
  draftId: string; original: Recipient; subject: string; body: string; companyName: string; companyHref: string;
  blocked: string | null; openWhy: () => void;
}) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [subject, setSubject] = useState(rawSubject);
  const [body, setBody] = useState(rawBody);
  const [mode, setMode] = useState<Mode>("same");
  const [to, setTo] = useState<Recipient>(original);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState<Reason | null>(null);
  const [note, setNote] = useState("");
  const [checks, setChecks] = useState<{ checks: Check[]; warnings: ClaimWarning[]; recipientWarning: string | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seen = useRef({ warnings: new Set<string>(), blocking: new Set<string>() });

  const recipient = mode === "same" ? original : mode === "address" ? { ...original, email: to.email } : to;
  const changed = textChanged({ subject: rawSubject, body: rawBody }, { subject, body });
  const recipientChange = classify(original, recipient);
  const needsWhy = rejecting || changed || recipientChange !== "none";
  const noteIssue = noteProblem(note);
  const failing = checks?.checks.filter((c) => !c.ok) ?? [];
  const whyOk = !needsWhy || (!!reason && !noteIssue);
  const canSend = !blocked && !busy && whyOk && !rejecting && failing.length === 0 && !!checks;

  const key = JSON.stringify({ subject, body, recipient });
  useEffect(() => {
    const t = setTimeout(async () => {
      const r = await fetch(`/api/drafts/${draftId}/check`, { method: "POST", headers: { "Content-Type": "application/json" }, body: key }).catch(() => null);
      if (!r?.ok) return;
      const j = await r.json();
      j.warnings.forEach((w: ClaimWarning) => seen.current.warnings.add(w.line));
      j.checks.filter((c: Check) => !c.ok).forEach((c: Check) => seen.current.blocking.add(c.id));
      setChecks(j);
    }, 350);
    return () => clearTimeout(t);
  }, [key, draftId]);

  const submit = async (decision: "send" | "reject") => {
    setBusy(true);
    setError(null);
    const r = await fetch(`/api/drafts/${draftId}/review`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision, subject, body, recipient, reason, note, warningsShown: [...seen.current.warnings], blockingSeen: [...seen.current.blocking] }),
    }).catch(() => null);
    const j = await r?.json().catch(() => null);
    setBusy(false);
    if (r?.ok) return router.refresh();
    if (j?.checks) setChecks((c) => (c ? { ...c, checks: j.checks } : c));
    setError(j?.error ?? "Couldn't submit. Try again.");
  };

  const discard = () => { setSubject(rawSubject); setBody(rawBody); setMode("same"); setTo(original); setEditing(false); };
  const field = "w-full rounded-lg border border-line bg-white px-3 py-2 text-sm focus:border-brand focus:outline-none";

  return (
    <Card className="max-w-3xl space-y-4 p-7">
      <div className="space-y-2 border-b border-line pb-4 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-muted">To:</span>
          <span className="font-medium">{recipient.name}</span>
          <span className="text-muted">{recipient.role ? `${recipient.role}, ` : ""}<a href={companyHref} className="text-brand underline">{companyName}</a></span>
          <span className="text-muted">&lt;{recipient.email}&gt;</span>
          {editing ? null : <button className="ml-auto text-sm font-medium text-brand" onClick={() => setEditing(true)}>Change recipient</button>}
        </div>
        {editing ? (
          <div className="space-y-2 rounded-lg bg-canvas p-3">
            <div className="flex flex-wrap gap-3" role="radiogroup" aria-label="Recipient">
              {([["same", "Same person and address"], ["address", "Same person, different address"], ["person", "A different person"]] as const).map(([m, label]) => (
                <label key={m} className="flex items-center gap-1.5">
                  <input type="radio" name="recipient" checked={mode === m} onChange={() => { setMode(m); setTo(m === "person" ? { name: "", role: "", email: "" } : original); }} />
                  {label}
                </label>
              ))}
            </div>
            {mode === "address" ? (
              <input className={field} aria-label="Email address" value={to.email} onChange={(e) => setTo({ ...to, email: e.target.value })} />
            ) : mode === "person" ? (
              <div className="grid gap-2 sm:grid-cols-3">
                <input className={field} placeholder="Full name" aria-label="Name" value={to.name} onChange={(e) => setTo({ ...to, name: e.target.value })} />
                <input className={field} placeholder="Role" aria-label="Role" value={to.role ?? ""} onChange={(e) => setTo({ ...to, role: e.target.value })} />
                <input className={field} placeholder="Email" aria-label="Email" value={to.email} onChange={(e) => setTo({ ...to, email: e.target.value })} />
              </div>
            ) : null}
            {checks?.recipientWarning ? <p className="text-amber-800">{checks.recipientWarning}</p> : null}
            {mode === "person" ? <p className="text-muted">Update the greeting to the new name before sending.</p> : null}
          </div>
        ) : null}
        {editing ? (
          <input className={cx(field, "text-base font-semibold")} aria-label="Subject" value={subject} onChange={(e) => setSubject(e.target.value)} />
        ) : (
          <div className="text-lg font-semibold">{subject}</div>
        )}
      </div>

      {editing ? (
        <textarea className={cx(field, "min-h-[22rem] font-[inherit] leading-relaxed")} aria-label="Email body" value={body} onChange={(e) => setBody(e.target.value)} />
      ) : (
        body.split("\n\n").map((p, i) => <p key={i} className="whitespace-pre-line leading-relaxed">{p}</p>)
      )}

      {failing.length || checks?.warnings.length ? (
        <div className="space-y-2 text-sm" aria-live="polite">
          {failing.map((c) => <p key={c.id} className="rounded-lg bg-red-50 px-3 py-2 text-red-800">{c.problem}</p>)}
          {checks?.warnings.map((w) => (
            <p key={w.line} className="rounded-lg bg-amber-50 px-3 py-2 text-amber-900">
              <b>{w.terms.join(", ")}</b> in “{(w.line.length > 90 ? w.line.slice(0, 90) + "…" : w.line).replace(/[.!?]$/, "")}”. {CLAIM}
            </p>
          ))}
        </div>
      ) : null}

      {needsWhy ? (
        <fieldset className="space-y-2 border-t border-line pt-4 text-sm">
          <legend className="font-semibold">{rejecting ? "Why reject it?" : "Why the change?"} <span className="font-normal text-muted">(required)</span></legend>
          <div className="flex flex-wrap gap-2">
            {REASONS.filter((r) => !(rejecting && r.id === "typo_formatting")).map((r) => (
              <button key={r.id} type="button" aria-pressed={reason === r.id} onClick={() => setReason(r.id)}
                className={cx("rounded-full border px-3 py-1", reason === r.id ? "border-brand bg-brand-soft font-medium" : "border-line bg-white hover:bg-canvas")}>
                {r.label}
              </button>
            ))}
          </div>
          <textarea className={cx(field, "min-h-20")} aria-label="Note" placeholder="What was wrong, and why your version is better (at least 5 words)"
            value={note} onChange={(e) => setNote(e.target.value)} />
          {note && noteIssue ? <p className="text-amber-800">{NOTE_HINT}</p> : null}
        </fieldset>
      ) : null}

      <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
        {rejecting ? (
          <>
            <Button variant="danger" disabled={busy || !whyOk} onClick={() => submit("reject")}>{busy ? "Saving…" : "Reject draft"}</Button>
            <Button variant="outline" onClick={() => { setRejecting(false); setReason(null); }}>Cancel</Button>
          </>
        ) : (
          <>
            <Button disabled={!canSend} onClick={() => submit("send")}>
              {busy ? "Sending…" : changed ? "Save edits & send" : "Approve & send"}
            </Button>
            {editing ? (changed || recipientChange !== "none" ? <Button variant="outline" onClick={discard}>Discard edits</Button> : null)
              : <Button variant="outline" onClick={() => setEditing(true)}>Edit</Button>}
            <Button variant="outline" onClick={() => setRejecting(true)}>Reject</Button>
          </>
        )}
        <button className="ml-auto text-sm font-medium text-brand" onClick={openWhy}>Why this email? →</button>
      </div>
      <p className="text-sm text-muted">
        <Badge tone="blue">Test mode</Badge> This email goes to the test inbox, not to {recipient.name || "the contact"}.
      </p>
      {blocked ? <p className="text-sm text-red-800">{blocked}</p> : null}
      {error ? <p className="text-sm text-red-800" role="alert">{error}</p> : null}
    </Card>
  );
}
