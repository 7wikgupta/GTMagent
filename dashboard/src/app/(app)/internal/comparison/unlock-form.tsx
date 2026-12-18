"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui";

export function UnlockForm() {
  const router = useRouter();
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  return (
    <form
      className="space-y-3"
      onSubmit={async (e) => {
        e.preventDefault();
        const r = await fetch("/api/comparison/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password: pw }) });
        if (r.ok) router.refresh();
        else setErr((await r.json().catch(() => ({}))).error ?? "Wrong password");
      }}
    >
      <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} className="w-full rounded-md border border-line px-3 py-2" placeholder="Comparison password" autoFocus />
      <Button>Unlock</Button>
      {err ? <p className="text-sm text-red-700">{err}</p> : null}
    </form>
  );
}
