import "server-only";
import { sql } from "./db";

// Which tables the live database has. Phase 3 (migration 003) and the live-page tables (004) are applied
// later than the code ships, so pages check here and show "Coming online" instead of failing.
let cache: { at: number; tables: Set<string> } | null = null;
const TTL_MS = 30_000;

export async function existingTables(client: typeof sql = sql): Promise<Set<string>> {
  if (cache && Date.now() - cache.at < TTL_MS) return cache.tables;
  const rows = await client<{ t: string }[]>`select table_name as t from information_schema.tables where table_schema = 'public'`;
  cache = { at: Date.now(), tables: new Set(rows.map((r) => r.t)) };
  return cache.tables;
}

/** True once migration 003 (review, send, capture) is applied. */
export async function phase3Ready(): Promise<boolean> {
  return (await existingTables()).has("feedback_records");
}
