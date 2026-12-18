// Pure POC picker shared by the Vercel route and tests. Same rules as
// pipeline/src/pipeline/contacts/hunter.py::pick_contact (shared fixture:
// pipeline/tests/fixtures/hunter_cases.json).

export type HunterEmail = {
  value: string;
  first_name?: string | null;
  last_name?: string | null;
  position?: string | null;
  confidence?: number | null;
  seniority?: string | null;
  department?: string | null;
};

export type Contact = {
  first_name: string | null;
  last_name: string | null;
  position: string | null;
  email: string;
  confidence: number | null;
  seniority: string | null;
  department: string | null;
  match_type: "hierarchy" | "fallback";
  matched_tier: string | null;
};

export type PocConfig = {
  pocHierarchy: { tier: string; title_regex: string }[];
  pocFallback: { enabled: boolean; seniority_order: string[] };
};

export function pickContact(emails: HunterEmail[], conf: PocConfig): Contact | null {
  const usable = emails.filter((e) => e.value);
  const best = (xs: HunterEmail[]) => xs.reduce((a, b) => ((b.confidence ?? 0) > (a.confidence ?? 0) ? b : a));
  const make = (e: HunterEmail, match: Contact["match_type"], tier: string | null): Contact => ({
    first_name: e.first_name ?? null,
    last_name: e.last_name ?? null,
    position: e.position ?? null,
    email: e.value,
    confidence: e.confidence ?? null,
    seniority: e.seniority ?? null,
    department: e.department ?? null,
    match_type: match,
    matched_tier: tier,
  });
  for (const t of conf.pocHierarchy) {
    const rx = new RegExp(t.title_regex, "i");
    const hits = usable.filter((e) => e.position && rx.test(e.position));
    if (hits.length) return make(best(hits), "hierarchy", t.tier);
  }
  if (conf.pocFallback.enabled) {
    for (const level of conf.pocFallback.seniority_order) {
      const hits = usable.filter((e) => (e.seniority ?? "").toLowerCase() === level);
      if (hits.length) return make(best(hits), "fallback", `Most senior (${level})`);
    }
  }
  return null;
}
