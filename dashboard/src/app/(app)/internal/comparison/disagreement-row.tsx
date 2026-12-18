"use client";
import { useState } from "react";
import type { Disagreement, Side } from "@/lib/comparison";
import { Badge, Button } from "@/components/ui";

const VERDICTS = [
  { v: "betterfetch", label: "BetterFetch right" },
  { v: "ours", label: "Ours right" },
  { v: "both_wrong", label: "Both wrong" },
] as const;

function SideView({ s }: { s: Side }) {
  return (
    <div className="text-sm">
      <div className="text-xs text-muted">rule: {s.rule.replaceAll("_", " ")}</div>
      {Object.keys(s.answer).length === 0 ? <div className="text-muted">no answer</div> : null}
      {Object.entries(s.answer).map(([k, v]) => (
        <div key={k}>
          <span className="text-muted">{k}:</span> {Array.isArray(v) ? v.join(", ") : String(v)}
          {s.quotes[k] ? <div className="border-l-2 border-line pl-2 italic text-muted">“{s.quotes[k]}”</div> : null}
        </div>
      ))}
    </div>
  );
}

function Raw({ id, which }: { id: string; which: "betterfetch" | "ours" }) {
  const [text, setText] = useState<string | null>(null);
  return (
    <details
      onToggle={async (e) => {
        if ((e.target as HTMLDetailsElement).open && text === null) {
          const r = await fetch(`/api/comparison/raw?id=${id}&which=${which}`);
          setText(r.ok ? await r.text() : "(raw text unavailable)");
        }
      }}
    >
      <summary className="cursor-pointer text-xs text-brand">Raw text ({which === "ours" ? "our scraper" : "BetterFetch"})</summary>
      <pre className="mt-1 max-h-80 overflow-auto whitespace-pre-wrap rounded bg-canvas p-2 text-xs">{text ?? "Loading…"}</pre>
    </details>
  );
}

export function DisagreementRow({ d, qName }: { d: Disagreement; qName: Record<string, string> }) {
  const [labels, setLabels] = useState<Record<string, string>>(d.labels ?? {});
  const label = async (qid: string, verdict: string) => {
    const r = await fetch("/api/comparison/label", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ comparisonId: d.id, questionId: qid, verdict }),
    });
    if (r.ok) setLabels({ ...labels, [qid]: verdict });
  };
  return (
    <div className="space-y-3 px-5 py-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">{d.company}</span>
        <a href={d.url} target="_blank" rel="noreferrer" className="truncate text-brand underline">{d.url}</a>
        <span className="text-muted">{d.run_date}</span>
        <Badge tone={(d.bf as { ok?: boolean }).ok ? "green" : "red"}>BF {(d.bf as { ok?: boolean }).ok ? "ok" : String((d.bf as { error?: string }).error)}</Badge>
        <Badge tone={(d.ours as { ok?: boolean }).ok ? "green" : "red"}>Ours {(d.ours as { ok?: boolean }).ok ? "ok" : String((d.ours as { error?: string }).error)}</Badge>
      </div>
      {Object.entries(d.questions).filter(([, q]) => !q.agree).map(([qid, q]) => (
        <div key={qid} className="rounded-lg border border-line p-3">
          <div className="mb-2 text-sm font-medium">{qName[qid] ?? qid}</div>
          <div className="grid gap-4 md:grid-cols-2">
            <div><div className="mb-1 text-xs font-semibold uppercase text-muted">BetterFetch</div><SideView s={q.betterfetch} /></div>
            <div><div className="mb-1 text-xs font-semibold uppercase text-muted">Our scraper</div><SideView s={q.ours} /></div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {VERDICTS.map((v) => (
              <Button key={v.v} variant={labels[qid] === v.v ? "primary" : "outline"} onClick={() => label(qid, v.v)}>{v.label}</Button>
            ))}
          </div>
        </div>
      ))}
      <div className="grid gap-4 md:grid-cols-2">
        <Raw id={d.id} which="betterfetch" />
        <Raw id={d.id} which="ours" />
      </div>
    </div>
  );
}
