"use client";
import { useState, type ReactNode } from "react";
import { sourceKind, webUrl, words, type DraftSentence, type DraftSource, type SignalRow } from "@/lib/draft-labels";
import { Badge, Button, Card, cx } from "@/components/ui";

function Source({ s }: { s: DraftSource }) {
  const url = webUrl(s.url);
  return (
    <li className="space-y-1 rounded-lg border border-line bg-canvas p-3 text-sm">
      <div className="text-xs font-semibold">{sourceKind(s)}</div>
      <div>{s.text}</div>
      {s.quote && s.quote !== s.text ? <blockquote className="border-l-2 border-brand/40 pl-3 text-muted italic">“{s.quote}”</blockquote> : null}
      <div className="flex gap-2 text-xs text-muted">
        {s.date ? <span>{s.date}</span> : null}
        {url ? <a href={url} target="_blank" rel="noreferrer" className="truncate text-brand underline">{new URL(url).hostname}</a> : null}
      </div>
    </li>
  );
}

export function DraftView({ to, subject, body, wordCount, sentences, signals, angle, framing, review }: {
  to: string; subject: string; body: string; wordCount: number; sentences: DraftSentence[]; signals: SignalRow[]; angle: string; framing: string;
  /** Phase 3: the review panel, shown in place of the plain email. It gets a way to open the breakdown. */
  review?: (openWhy: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState(0);
  const won = signals.find((s) => s.won);
  const also = signals.filter((s) => s.matched && !s.won);
  const sel = sentences[picked];

  if (!open && review) return <>{review(() => setOpen(true))}</>;
  if (!open) {
    return (
      <Card className="max-w-3xl space-y-4 p-7">
        <div className="space-y-1 border-b border-line pb-4">
          <div className="text-sm text-muted">To: {to}</div>
          <div className="text-lg font-semibold">{subject}</div>
        </div>
        {body.split("\n\n").map((p, i) => <p key={i} className="whitespace-pre-line leading-relaxed">{p}</p>)}
        <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
          <Button onClick={() => setOpen(true)}>Why this email? See where each line came from</Button>
          <span className="text-sm text-muted">{wordCount} words</span>
        </div>
      </Card>
    );
  }
  return (
    <div className="space-y-4">
      <Button variant="outline" onClick={() => setOpen(false)}>← Back to the full email</Button>
      <div className="grid items-start gap-5 lg:grid-cols-5">
        <Card className="space-y-3 p-6 lg:col-span-3">
          <div className="text-sm text-muted">To: {to}</div>
          <div className="text-lg font-semibold">{subject}</div>
          <p className="text-sm text-muted">Click any sentence to see where it came from.</p>
          <div className="space-y-1.5">
            {sentences.map((s, i) => (
              <button key={s.position} onClick={() => setPicked(i)} aria-pressed={i === picked}
                className={cx("flex w-full items-start gap-3 rounded-lg border-2 px-3 py-2.5 text-left leading-relaxed",
                  i === picked ? "border-brand bg-brand-soft" : "border-transparent hover:bg-canvas")}>
                <span className="w-16 flex-none pt-1 text-xs font-semibold text-muted">{words(s.role)}</span>
                <span>{s.text}</span>
              </button>
            ))}
          </div>
        </Card>
        <aside className="space-y-4 lg:col-span-2">
          <Card className="space-y-2 p-5 text-sm">
            <h2 className="text-base font-semibold">Why this email?</h2>
            <p><span className="text-muted">Angle:</span> <b>{angle}</b></p>
            <p>
              <span className="text-muted">Because:</span>{" "}
              {won ? <>signal <b>{words(won.id)}</b> (priority {won.priority}), from “{won.triggers[0]?.quote ?? won.triggers[0]?.text}”</> : "no signal was found, so the standard angle is used"}
            </p>
            <p><span className="text-muted">Framed for:</span> {framing}</p>
            {also.length ? <p className="text-muted">Also matched: {also.map((s) => `${words(s.id)} (priority ${s.priority})`).join(", ")}.</p> : null}
          </Card>
          {sel ? (
            <Card className="space-y-3 p-5 text-sm">
              <h2 className="flex items-center gap-2 text-base font-semibold">This sentence <Badge tone="brand">{words(sel.role)}</Badge></h2>
              <p><b>Why:</b> {sel.why}</p>
              <ul className="space-y-2">{sel.sources.map((s) => <Source key={s.type + s.id} s={s} />)}</ul>
            </Card>
          ) : null}
        </aside>
      </div>
    </div>
  );
}
