import "server-only";
import cfg from "@/generated/config.json";
import { pickContact as pick, type Contact, type HunterEmail } from "./poc";

export type { Contact, HunterEmail };
export class HunterQuotaExhausted extends Error {}

export function pickContact(emails: HunterEmail[]): Contact | null {
  return pick(emails, cfg);
}

export async function domainSearch(domain: string): Promise<HunterEmail[]> {
  const key = process.env.HUNTER_API_KEY;
  if (!key) throw new Error("HUNTER_API_KEY not set");
  const p = new URLSearchParams({ domain, type: "personal", limit: String(cfg.hunter.limit ?? 10), api_key: key });
  if (cfg.hunter.seniority?.length) p.set("seniority", cfg.hunter.seniority.join(","));
  if (cfg.hunter.department?.length) p.set("department", cfg.hunter.department.join(","));
  const r = await fetch(`https://api.hunter.io/v2/domain-search?${p}`, { cache: "no-store" });
  if (r.status === 429) throw new HunterQuotaExhausted("Hunter usage limit reached");
  if (!r.ok) throw new Error(`Hunter ${r.status}`);
  const j = await r.json();
  return (j?.data?.emails ?? []) as HunterEmail[];
}
