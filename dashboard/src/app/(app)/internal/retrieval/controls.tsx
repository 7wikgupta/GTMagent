"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Button, cx } from "@/components/ui";

export function Judge({ logId, feedbackId, relevant }: { logId: string; feedbackId: string; relevant: boolean | null }) {
  const router = useRouter();
  const [v, setV] = useState(relevant);
  const save = async (x: boolean) => {
    setV(x);
    await fetch("/api/retrieval/judge", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ logId, feedbackId, relevant: x }) });
    router.refresh();
  };
  const chip = (on: boolean) => cx("rounded-full border px-2 py-0.5 text-xs", on ? "border-brand bg-brand-soft font-medium" : "border-line");
  return (
    <div className="flex gap-1">
      <button className={chip(v === true)} onClick={() => save(true)}>relevant</button>
      <button className={chip(v === false)} onClick={() => save(false)}>not relevant</button>
    </div>
  );
}

export function RunAgain({ draftId }: { draftId: string }) {
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <span className="flex items-center gap-2">
      <Button variant="outline" onClick={async () => {
        const r = await fetch("/api/retrieval/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ draftId }) }).catch(() => null);
        setMsg(r?.ok ? "Started. Reload in about a minute." : "Couldn't start it.");
      }}>Run retrieval again</Button>
      {msg ? <span className="text-sm text-muted">{msg}</span> : null}
    </span>
  );
}
