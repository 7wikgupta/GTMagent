import Link from "next/link";
import { notFound } from "next/navigation";
import { requireTeam } from "@/lib/auth";
import { sql } from "@/lib/db";
import { webUrl, words, type DraftSentence, type DraftSource, type SignalRow } from "@/lib/draft-labels";
import { Badge, Card, CardHeader, cx, fmtDate, Stat, Td, Th } from "@/components/ui";

type Check = { id: string; label: string; ok: boolean; problem: string | null };
type Attempt = {
  attempt: number; system: string; prompt: string; raw: string | null; verify_raw?: string; tokens_in: number; tokens_out: number;
  seconds?: number; checks: Check[]; problems?: string[];
};

const short = (id: string) => id.slice(0, 8);

function Raw({ title, text }: { title: string; text: string }) {
  return (
    <details className="rounded-lg border border-line bg-canvas p-3 text-sm">
      <summary className="cursor-pointer font-medium">{title}<span className="ml-2 text-xs font-normal text-muted">Show full</span></summary>
      <pre className="mt-3 whitespace-pre-wrap break-words font-mono text-xs leading-relaxed">{text}</pre>
    </details>
  );
}

/** Accepts a draft id or a job id, so failed attempts can be opened too. */
export default async function TracePage({ params }: { params: Promise<{ id: string }> }) {
  await requireTeam();
  const { id } = await params;
  if (!/^[0-9a-f-]{36}$/.test(id)) notFound();
  const [t] = await sql`
    select t.*, j.state, j.error_detail, j.company_id, c.name as company, k.first_name, k.last_name
    from draft_traces t join draft_jobs j on j.id = t.job_id
    join companies c on c.id = j.company_id join contacts k on k.id = j.contact_id
    where t.job_id = ${id} or t.draft_id = ${id}`;
  if (!t) notFound();
  const runId: string | null = t.research?.run_id ?? null;
  const [runs, facts, sentences] = await Promise.all([
    runId ? sql`select * from research_runs where id = ${runId}` : [],
    runId ? sql`select * from research_facts where research_run_id = ${runId} order by kept desc, published_at desc nulls last` : [],
    t.draft_id ? sql<DraftSentence[]>`select * from draft_sentences where draft_id = ${t.draft_id} order by position` : [],
  ]);
  const run = runs[0];
  const signals = (t.decision?.signals ?? []) as SignalRow[];
  const attempts = (t.generation?.attempts ?? []) as Attempt[];
  const last = attempts.at(-1);
  const usedIn = new Map<string, string[]>();
  for (const s of sentences) for (const x of s.sources) usedIn.set(x.id, [...(usedIn.get(x.id) ?? []), words(s.role).toLowerCase()]);
  const sum = (k: "tokens_in" | "tokens_out") => attempts.reduce((n, a) => n + (a[k] ?? 0), 0).toLocaleString("en-IN");
  const kept = facts.filter((f) => f.kept).length;
  const failedChecks = (last?.checks ?? []).filter((c) => !c.ok).length;
  const trigger = (x: DraftSource) => `${short(x.id)} ${x.quote ?? x.text ?? ""}`;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link href="/internal/traces" className="text-sm text-brand">← Draft traces</Link>
          <h1 className="mt-1 text-2xl font-semibold">Trace: {[t.first_name, t.last_name].filter(Boolean).join(" ")}, {t.company}</h1>
          <p className="text-sm text-muted">Team only · {fmtDate(t.created_at, true)}</p>
        </div>
        {t.draft_id ? <Link href={`/companies/${t.company_id}/drafts/${t.draft_id}`} className="text-sm font-medium text-brand">Open the draft →</Link>
          : <Badge tone="red">Draft failed</Badge>}
      </div>
      {t.error_detail ? <p className="rounded-lg bg-red-50 p-3 text-sm text-red-900">{t.error_detail}</p> : null}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Total time" value={`${t.timings?.total_s ?? "—"} s`} />
        <Stat label="Research" value={`${t.timings?.research_s ?? "—"} s`} hint={t.research?.reused ? "reused earlier research" : undefined} />
        <Stat label="Facts kept / dropped" value={`${kept} / ${facts.length - kept}`} />
        <Stat label="Tokens in / out" value={`${sum("tokens_in")} / ${sum("tokens_out")}`} hint="writing and checking" />
        <Stat label="Checks" value={!last ? "Not run" : failedChecks || !last.checks.length ? `${failedChecks} failed` : "All passed"} hint={`${Math.max(0, attempts.length - 1)} retries`} />
      </div>

      <Card>
        <CardHeader title="1. Research" sub={run ? `last30days commit ${run.tool_commit.slice(0, 7)} · ${fmtDate(run.started_at, true)} · ${words(run.research_status)}` : "No research was run."} />
        <div className="space-y-4 p-5">
          <div className="flex flex-wrap gap-2">
            {((run?.sources ?? []) as { source: string; search: string; state: string; results: number; note?: string }[]).map((s, i) => (
              <Badge key={i} tone={["ok", "no-results"].includes(s.state) ? "grey" : "amber"}>
                {words(s.source)} ({s.search}): {["ok", "no-results"].includes(s.state) ? s.results : s.note ?? s.state}
              </Badge>
            ))}
          </div>
          {facts.length ? (
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead><tr><Th>Fact</Th><Th>Text</Th><Th>Source</Th><Th>Result</Th></tr></thead>
                <tbody className="divide-y divide-line">
                  {facts.map((f) => {
                    const url = webUrl(f.source_url);
                    const label = `${words(f.source_type)} · ${f.published_at ? fmtDate(f.published_at) : "no date"}`;
                    return (
                      <tr key={f.id}>
                        <Td className="font-mono text-xs">{short(f.id)}</Td>
                        <Td>{f.text ?? (f.sensitive_topic ? "(personal post, topic withheld)" : "(about a person, text not stored)")}</Td>
                        <Td>{url ? <a href={url} target="_blank" rel="noreferrer" className="text-brand underline">{label}</a> : label}</Td>
                        <Td className={cx(f.kept ? "text-emerald-800" : "text-red-800")}>
                          {f.kept ? `Kept · ${usedIn.has(f.id) ? `used (${usedIn.get(f.id)!.join(", ")})` : "not used"}` : `Dropped: ${f.drop_reason}`}
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : <p className="text-sm text-muted">No research facts. The draft relies on the company&apos;s evidence.</p>}
          <p className="text-xs text-muted">Facts about people that no draft used are deleted after 30 days.</p>
        </div>
      </Card>

      <Card>
        <CardHeader title="2. Signals and angle" sub={t.decision?.why} />
        <div className="overflow-x-auto p-5">
          <table className="w-full">
            <thead><tr><Th>Signal</Th><Th>Priority</Th><Th>Matched</Th><Th>Triggered by</Th></tr></thead>
            <tbody className="divide-y divide-line">
              {signals.map((s) => (
                <tr key={s.id}>
                  <Td className={s.won ? "font-semibold" : undefined}>{words(s.id)}</Td><Td>{s.priority}</Td>
                  <Td>{s.won ? "Yes · winner" : s.matched ? "Yes" : "No"}</Td>
                  <Td>{s.triggers.length ? s.triggers.map(trigger).join("; ") : "—"}</Td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-3 text-sm">
            <b>Result:</b> angle <b>{t.decision?.angle ?? "—"}</b> · stage framing <b>{t.decision?.stage ?? "—"}</b> · contact framing <b>{t.decision?.contact_level ?? "none"}</b>
          </p>
        </div>
      </Card>

      <Card>
        <CardHeader title="3. Gemini calls and checks" sub={`prompt ${t.generation?.prompt_version} · ${t.generation?.model} · temperature ${t.generation?.settings?.temperature}`} />
        <div className="space-y-6 p-5">
          {attempts.length ? null : <p className="text-sm text-muted">Gemini wasn&apos;t asked to write anything.</p>}
          {attempts.map((a) => (
            <section key={a.attempt} className="space-y-3">
              <h3 className="text-sm font-semibold">Attempt {a.attempt}{a.seconds != null ? ` · ${a.seconds} s` : ""}</h3>
              <Raw title="Prompt sent" text={`${a.system}\n\n${a.prompt}`} />
              {a.raw ? <Raw title="Raw response" text={a.raw} /> : null}
              {a.verify_raw ? <Raw title="Raw response from the claim check" text={a.verify_raw} /> : null}
              <ul className="grid gap-x-6 gap-y-1.5 text-sm md:grid-cols-2">
                {a.checks.map((c) => (
                  <li key={c.id}><b className={c.ok ? "text-emerald-800" : "text-red-800"}>{c.ok ? "Pass" : "Fail"}</b> · {c.label}{c.problem ? `: ${c.problem}` : ""}</li>
                ))}
              </ul>
              {!a.checks.length && a.problems?.length ? <p className="text-sm text-red-800">{a.problems.join("; ")}</p> : null}
            </section>
          ))}
        </div>
      </Card>

      {sentences.length ? (
        <Card>
          <CardHeader title="4. Final email, line by line" />
          <div className="overflow-x-auto p-5">
            <table className="w-full">
              <thead><tr><Th>#</Th><Th>Role</Th><Th>Sentence</Th><Th>Sources</Th></tr></thead>
              <tbody className="divide-y divide-line">
                {sentences.map((s) => (
                  <tr key={s.position}>
                    <Td>{s.position + 1}</Td><Td>{words(s.role)}</Td><Td>{s.text}</Td>
                    <Td className="text-xs">{s.sources.map((x) => (["research_fact", "evidence"].includes(x.type) ? short(x.id) : x.id)).join(" · ")}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : null}
    </div>
  );
}
