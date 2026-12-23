import "server-only";
import postgres from "postgres";

// Server-only Postgres client. DATABASE_URL should be Supabase's transaction
// pooler URL (port 6543) on Vercel; prepared statements are off for pgbouncer.
declare global {
  var __sql: ReturnType<typeof postgres> | undefined;
}

function make() {
  const url = process.env.DATABASE_URL;
  if (!url) throw new Error("DATABASE_URL is not set");
  // max_pipeline 1: one query in flight per connection. Supabase's transaction pooler stalled pipelined
  // queries until Vercel's 300 s timeout (23 Dec); the rest wait their turn in the pool.
  return postgres(url, { prepare: false, max: 5, max_pipeline: 1, idle_timeout: 20, connect_timeout: 15 });
}

export const sql = globalThis.__sql ?? (globalThis.__sql = make());

// The public /live page gets its own single connection (one query at a time, never pipelined), so a stalled
// query there can't hold up the rest of the dashboard. resetLiveSql() drops it after a timeout.
declare global {
  var __liveSql: ReturnType<typeof postgres> | undefined;
}
export function liveSql() {
  const url = process.env.DATABASE_URL;
  if (!url) throw new Error("DATABASE_URL is not set");
  return (globalThis.__liveSql ??= postgres(url, { prepare: false, max: 1, idle_timeout: 20, connect_timeout: 10 }));
}
export function resetLiveSql() {
  const old = globalThis.__liveSql;
  globalThis.__liveSql = undefined;
  old?.end({ timeout: 0 }).catch(() => {});
}
