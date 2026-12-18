import type { EvidenceItem, PageFetch } from "@/lib/queries";
import { Badge } from "./ui";

const RESULT = {
  answered: { label: "Answered", tone: "green" as const },
  not_answered: { label: "Not answered", tone: "amber" as const },
  short_circuit: { label: "Decided (stopped here)", tone: "red" as const },
};

function show(v: unknown): string {
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (v == null) return "—";
  return String(v).replaceAll("_", " ");
}

const FIELD_LABEL: Record<string, string> = {
  certifications: "Certifications",
  buyer: "Buyer",
  buyer_type: "Buyer type",
  is_software: "Software product",
  funding_stage: "Funding stage",
  open_roles_count: "Open roles",
  headcount: "Headcount",
  enterprise_tier: "Enterprise tier",
  enterprise_customers: "Enterprise customers",
};

/** Why a company got its status: per Evidence Map question, the answer, the exact
 *  quote and its source, plus every page that couldn't be fetched (and why). */
export function EvidenceTrail({ evidence, pages }: { evidence: EvidenceItem[]; pages: PageFetch[] }) {
  if (!evidence.length) return <p className="text-sm text-muted">No assessment yet.</p>;
  return (
    <div className="space-y-3">
      {evidence.map((e) => {
        const skipped = pages.filter((p) => !p.ok && p.for_questions.includes(e.question_id));
        const r = RESULT[e.result as keyof typeof RESULT] ?? RESULT.not_answered;
        return (
          <div key={e.question_id} className="rounded-lg border border-line bg-white p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{e.question}</span>
              <Badge tone={r.tone}>{r.label}</Badge>
            </div>
            {e.note ? <p className="mt-1 text-sm text-muted">{e.note}</p> : null}
            <ul className="mt-2 space-y-2">
              {e.facts
                .filter((f) => f.provenance !== "absence")
                .map((f, i) => (
                  <li key={i} className="text-sm">
                    <span className="text-muted">{FIELD_LABEL[f.field] ?? f.field}:</span>{" "}
                    <span className="font-medium">{show(f.value)}</span>
                    {f.provenance === "discovery" ? <Badge tone="blue">from news article</Badge> : null}
                    {f.provenance === "api" ? <Badge tone="blue">job board API</Badge> : null}
                    {f.quote ? (
                      <blockquote className="mt-1 border-l-2 border-brand/40 pl-3 text-muted italic">“{f.quote}”</blockquote>
                    ) : null}
                    {f.source_url ? (
                      <a href={f.source_url} target="_blank" rel="noreferrer" className="block truncate text-xs text-brand underline">
                        {f.source_url}
                      </a>
                    ) : null}
                  </li>
                ))}
            </ul>
            {skipped.map((p, i) => (
              <p key={i} className="mt-2 text-sm text-red-800">
                Couldn&apos;t fetch {p.label}: {p.error_detail ?? "unknown error"}
              </p>
            ))}
          </div>
        );
      })}
    </div>
  );
}
