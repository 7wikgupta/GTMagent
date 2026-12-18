"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { SETTABLE, STATUS } from "@/lib/status";
import { Button } from "@/components/ui";

export function StatusForm({ id, current }: { id: string; current: string }) {
  const router = useRouter();
  const [to, setTo] = useState<string>(current === "flagged" ? "qualified" : SETTABLE.find((s) => s !== current) ?? "qualified");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <form
      className="space-y-2"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setMsg(null);
        const r = await fetch(`/api/companies/${id}/status`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ to, note }),
        });
        const j = await r.json().catch(() => ({}));
        setBusy(false);
        setMsg(r.ok ? j.message : j.error ?? "Couldn't change the status");
        if (r.ok) {
          setNote("");
          router.refresh();
        }
      }}
    >
      {current === "flagged" ? (
        <p className="text-xs text-muted">Clearing the flag marks the company qualified and looks up its contact.</p>
      ) : null}
      <select value={to} onChange={(e) => setTo(e.target.value)} className="w-full rounded-md border border-line px-2 py-1.5 text-sm">
        {SETTABLE.filter((s) => s !== current).map((s) => (
          <option key={s} value={s}>{current === "flagged" && s === "qualified" ? "Clear flag → Qualified" : STATUS[s].label}</option>
        ))}
      </select>
      <textarea
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="Note (optional)"
        maxLength={1000}
        className="w-full rounded-md border border-line px-2 py-1.5 text-sm"
        rows={2}
      />
      <Button disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
      {msg ? <p className="text-sm">{msg}</p> : null}
    </form>
  );
}
