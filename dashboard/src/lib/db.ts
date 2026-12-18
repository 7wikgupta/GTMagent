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
  return postgres(url, { prepare: false, max: 5, idle_timeout: 20, connect_timeout: 15 });
}

export const sql = globalThis.__sql ?? (globalThis.__sql = make());
