// The TypeScript send guard and the worker's Python copy run the same cases (D87), so they can't drift.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parseAllowlist, AllowlistError } from "../src/lib/mail/allowlist.ts";
import { assertSafeSend, SendBlocked, type Outgoing } from "../src/lib/mail/guard.ts";

type SendCase = { name: string; message: Outgoing; ctx: { inbox: string; allowlist: string; enabled: boolean }; ok: boolean; error: string | null };
type AllowCase = { raw: string; error?: string; addresses?: string[]; domains?: string[] };
const cases = JSON.parse(readFileSync(fileURLToPath(new URL("../../evals/shared/send_guard_cases.json", import.meta.url)), "utf8")) as
  { send: SendCase[]; allowlist: AllowCase[] };

for (const c of cases.send) {
  test(`shared send case: ${c.name}`, () => {
    const ctx = { inbox: c.ctx.inbox, allowlist: parseAllowlist(c.ctx.allowlist), enabled: c.ctx.enabled };
    if (c.ok) assertSafeSend(c.message, ctx);
    else assert.throws(() => assertSafeSend(c.message, ctx), (e: unknown) => e instanceof SendBlocked && e.message.includes(c.error!));
  });
}

for (const c of cases.allowlist) {
  test(`shared allowlist case: ${c.raw || "empty"}`, () => {
    if (c.error) assert.throws(() => parseAllowlist(c.raw), (e: unknown) => e instanceof AllowlistError && e.message.includes(c.error!));
    else assert.deepEqual(parseAllowlist(c.raw), { addresses: c.addresses, domains: c.domains });
  });
}
