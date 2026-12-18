import { gunzipSync } from "node:zlib";
import { sql } from "@/lib/db";
import { comparisonAccess } from "../guard";

// Raw page text of one fetcher for a comparison row, from Supabase Storage (D33).
export async function GET(req: Request) {
  const a = await comparisonAccess();
  if ("deny" in a) return a.deny;
  const u = new URL(req.url);
  const id = u.searchParams.get("id") ?? "";
  const which = u.searchParams.get("which");
  if (!/^[0-9a-f-]{36}$/.test(id) || !["betterfetch", "ours"].includes(which ?? "")) {
    return new Response("Bad request", { status: 400 });
  }
  const [row] = await sql`select bf_raw_path, ours_raw_path from fetch_comparisons where id = ${id}`;
  const path = which === "ours" ? row?.ours_raw_path : row?.bf_raw_path;
  if (!path) return new Response("(no raw text stored: the page failed or it was pruned)", { status: 200 });
  const base = process.env.SUPABASE_URL;
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!base || !key) return new Response("Storage not configured", { status: 500 });
  const r = await fetch(`${base.replace(/\/+$/, "").replace(/\/(rest|storage|auth)\/v1$/, "")}/storage/v1/object/raw-pages/${path}`, {
    headers: { Authorization: `Bearer ${key}`, apikey: key },
    cache: "no-store",
  });
  if (!r.ok) return new Response(`(raw text unavailable: ${r.status})`, { status: 200 });
  const text = gunzipSync(Buffer.from(await r.arrayBuffer())).toString("utf8");
  return new Response(text, { headers: { "Content-Type": "text/plain; charset=utf-8" } });
}
