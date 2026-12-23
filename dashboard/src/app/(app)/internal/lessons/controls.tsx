"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Button, cx } from "@/components/ui";

async function post(url: string, body: object) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  return r?.ok ? null : ((await r?.json().catch(() => null))?.error ?? "Couldn't save.");
}

export function LessonEditor({ id, lesson }: { id: string; lesson: string | null }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(lesson ?? "");
  const [err, setErr] = useState<string | null>(null);
  if (!open) return <button className="text-xs font-medium text-brand" onClick={() => setOpen(true)}>{lesson ? "Correct" : "Write one"}</button>;
  return (
    <div className="space-y-1">
      <textarea aria-label="Lesson" className="w-full rounded-lg border border-line p-2 text-sm" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="flex gap-2">
        <Button onClick={async () => { const e = await post(`/api/lessons/${id}`, { lesson: text }); setErr(e); if (!e) { setOpen(false); router.refresh(); } }}>Save</Button>
        <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
      {err ? <p className="text-xs text-red-800">{err}</p> : null}
    </div>
  );
}

export function EditLabel({ id, label, labelsCorrect }: { id: string; label: string | null; labelsCorrect: boolean | null }) {
  const router = useRouter();
  const [l, setL] = useState(label);
  const [c, setC] = useState(labelsCorrect);
  const save = async (nl: string, nc: boolean | null) => { setL(nl); setC(nc); await post("/api/edit-labels", { feedbackId: id, label: nl, labelsCorrect: nc }); router.refresh(); };
  const chip = (on: boolean) => cx("rounded-full border px-2 py-0.5 text-xs", on ? "border-brand bg-brand-soft font-medium" : "border-line");
  return (
    <div className="space-y-1">
      <div className="flex gap-1">
        {(["meaningful", "noise"] as const).map((x) => <button key={x} className={chip(l === x)} onClick={() => save(x, c)}>{x}</button>)}
      </div>
      {l ? (
        <div className="flex items-center gap-1 text-xs text-muted">labels right?
          {([true, false] as const).map((x) => <button key={String(x)} className={chip(c === x)} onClick={() => save(l, x)}>{x ? "yes" : "no"}</button>)}
        </div>
      ) : null}
    </div>
  );
}
