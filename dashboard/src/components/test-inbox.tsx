"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "./ui";

/** Team only (D60): change the test inbox within the allowlist, with a confirm step, and send a check email. */
export function TestInboxControls({ current }: { current: string | null }) {
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [address, setAddress] = useState(current ?? "");
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const post = async (url: string, body?: object) => {
    setBusy(true);
    setMsg(null);
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) }).catch(() => null);
    const j = await r?.json().catch(() => null);
    setBusy(false);
    return { ok: !!r?.ok, j };
  };
  const save = async () => {
    const { ok, j } = await post("/api/test-inbox", { address });
    setConfirming(false);
    if (ok) { setEditing(false); setMsg({ ok: true, text: `Test emails now go to ${j.address}.` }); router.refresh(); }
    else setMsg({ ok: false, text: j?.error ?? "Couldn't save." });
  };
  const check = async () => {
    const { ok, j } = await post("/api/test-inbox/check");
    setMsg(ok ? { ok: true, text: `Check email sent to ${j.address}. Confirm it arrived.` } : { ok: false, text: j?.error ?? "Couldn't send." });
    router.refresh();
  };
  return (
    <div className="space-y-2 text-sm">
      {editing ? (
        <div className="flex flex-wrap items-center gap-2">
          <input aria-label="Test inbox address" className="w-72 rounded-lg border border-line px-3 py-1.5" value={address} onChange={(e) => { setAddress(e.target.value); setConfirming(false); }} />
          {confirming ? (
            <>
              <span>Send all test emails to <b>{address}</b>?</span>
              <Button disabled={busy} onClick={save}>Yes, change it</Button>
              <Button variant="outline" onClick={() => setConfirming(false)}>No</Button>
            </>
          ) : (
            <>
              <Button disabled={busy || !address.trim()} onClick={() => setConfirming(true)}>Save</Button>
              <Button variant="outline" onClick={() => { setEditing(false); setAddress(current ?? ""); }}>Cancel</Button>
            </>
          )}
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setEditing(true)}>Change</Button>
          <Button variant="outline" disabled={busy || !current} onClick={check}>{busy ? "Sending…" : "Send test email"}</Button>
        </div>
      )}
      {msg ? <p className={msg.ok ? "text-emerald-800" : "text-red-800"} role="status">{msg.text}</p> : null}
    </div>
  );
}
