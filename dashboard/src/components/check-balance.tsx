"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";

export function CheckBalanceButton() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <span className="inline-flex items-center gap-2">
      <button
        className="rounded-md border border-current px-2 py-0.5 text-xs font-medium disabled:opacity-50"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setMsg(null);
          const r = await fetch("/api/credits/check", { method: "POST" });
          const j = await r.json().catch(() => ({}));
          setBusy(false);
          setMsg(r.ok ? `Balance: ${j.balance}` : j.error ?? "Check failed");
          router.refresh();
        }}
      >
        {busy ? "Checking…" : "Check balance"}
      </button>
      {msg ? <span className="text-xs">{msg}</span> : null}
    </span>
  );
}
