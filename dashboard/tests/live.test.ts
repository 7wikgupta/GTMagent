// The public /live board: open without login, read-only, and only masked, safe fields.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { maskEmail, maskEmailsIn, safeUrl } from "../src/lib/live/mask.ts";

const src = fileURLToPath(new URL("../src/", import.meta.url));
const read = (p: string) => readFileSync(join(src, p), "utf8");
function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => (statSync(join(dir, f)).isDirectory() ? files(join(dir, f)) : [join(dir, f)]));
}

test("emails are masked as p***@domain", () => {
  assert.equal(maskEmail("Priya.Nair@Acme.com"), "P***@acme.com");
  assert.equal(maskEmail("x@y.io"), "x***@y.io");
  assert.equal(maskEmail(null), "***");
  assert.equal(maskEmail("not an email"), "***");
  assert.equal(maskEmailsIn("Write to ada@beta-ops.test or bob@x.io."), "Write to a***@beta-ops.test or b***@x.io.");
});

test("only http(s) links are shown", () => {
  assert.equal(safeUrl("https://beta.io/careers"), "https://beta.io/careers");
  assert.equal(safeUrl("javascript:alert(1)"), null);
  assert.equal(safeUrl("not a url"), null);
});

test("only /live and /api/live open without login; everything else stays behind it", () => {
  const proxy = read("proxy.ts");
  const m = /createRouteMatcher\(\[([^\]]*)\]\)/.exec(proxy);
  assert.ok(m);
  const publicRoutes = [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]).sort();
  assert.deepEqual(publicRoutes, ["/api/live", "/live", "/no-access", "/sign-in(.*)"]);
  assert.match(proxy, /if \(!isPublic\(req\)\) await auth\.protect\(\)/);
  // The board lives outside the signed-in (app) layout, and nothing else does except sign-in pages.
  const pages = files(join(src, "app")).filter((p) => p.endsWith("page.tsx") && !p.includes("/(app)/"));
  assert.deepEqual(pages.map((p) => p.split("/src/app/")[1]).sort(), ["live/page.tsx", "no-access/page.tsx", "page.tsx", "sign-in/[[...sign-in]]/page.tsx"]);
  assert.match(read("app/page.tsx"), /redirect\("\/companies"\)/);   // "/" only redirects into the signed-in app
  // Internal pages still require the team role (403 for clients).
  for (const p of files(join(src, "app/(app)/internal")).filter((p) => p.endsWith("page.tsx"))) {
    assert.match(readFileSync(p, "utf8"), /await requireTeam\(\)/, p);
  }
});

test("/api/live and the board only read", () => {
  const route = read("app/api/live/route.ts");
  assert.match(route, /export async function GET\(/);
  assert.doesNotMatch(route, /export async function (POST|PUT|PATCH|DELETE)/);
  const snap = read("lib/live/snapshot.ts");
  assert.doesNotMatch(snap, /\b(insert|update|delete|truncate|alter|drop)\s+(into|from|table)?\s*\w/i);
  const board = read("app/live/board.tsx");
  assert.doesNotMatch(board, /method:\s*"(POST|PUT|PATCH|DELETE)"/);
  assert.match(board, /fetch\("\/api\/live"/);
});

test("/api/live never selects secrets, credits, traces, prompts or our sender", () => {
  const snap = read("lib/live/snapshot.ts").replace(/^\s*\/\/.*$/gm, "");   // code only, not comments
  for (const bad of ["credit", "draft_traces", "prompt", "SENDER_SMTP", "process.env", "page_fetches", "research_runs", "requested_by", "reviewer_id"]) {
    assert.ok(!snap.includes(bad), bad);
  }
  // Contact emails only ever leave through maskEmail; bodies and reasons through maskEmailsIn.
  assert.match(snap, /email: maskEmail\(r\.email\)/);
  assert.equal((snap.match(/\bk\.email\b/g) ?? []).length, 1);
});

test("the live contract (types) matches migration 004", () => {
  const sqlText = readFileSync(fileURLToPath(new URL("../../pipeline/src/pipeline/db/migrations/004_live.sql", import.meta.url)), "utf8");
  const types = read("lib/live/types.ts");
  for (const table of ["threads", "messages", "agent_readings", "agent_actions", "meetings", "do_not_contact", "agent_heartbeat"]) assert.match(sqlText, new RegExp(`create table ${table} \\(`));
  for (const col of ["first_message_id", "reply_status", "calendar_checked", "times_proposed", "reply_round", "meeting_status", "crm_logged",
    "direction", "in_reply_to", "quote", "confidence", "invite_sent", "calendar_event_id", "times_rejected", "confirmed_time",
    "prospect_timezone", "follow_up_due_at", "escalated", "escalation_reason", "last_inbound_message_id", "thread_message_ids",
    "processing_started_at", "processed_at", "cost_inr", "beat_at", "last_check_at"]) {
    assert.ok(sqlText.includes(col) && types.includes(col), col);
  }
  // Every allowed value in the SQL check constraints appears in the types, and the reverse.
  const sqlValues = (col: string) => {
    const m = sqlText.match(new RegExp(`check \\(${col} in \\(([^)]*)\\)`, "s"));
    assert.ok(m, col);
    return [...m[1].matchAll(/'([a-z_]+)'/g)].map((x) => x[1]).sort();
  };
  const tsValues = (name: string) => {
    const m = types.match(new RegExp(`export const ${name} = \\[([^\\]]*)\\]`, "s"));
    assert.ok(m, name);
    return [...m[1].matchAll(/"([a-z_]+)"/g)].map((x) => x[1]).sort();
  };
  assert.deepEqual(tsValues("REPLY_LABELS"), sqlValues("label"));
  assert.deepEqual(tsValues("REPLY_STATUSES"), sqlValues("reply_status"));
  assert.deepEqual(tsValues("MEETING_STATUSES"), sqlValues("meeting_status"));
  assert.deepEqual(tsValues("THREAD_STATUSES"), sqlValues("status"));
  assert.deepEqual(tsValues("ACTION_KINDS"), sqlValues("kind"));
});
