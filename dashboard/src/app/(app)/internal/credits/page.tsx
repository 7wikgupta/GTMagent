import { requireTeam } from "@/lib/auth";
import { sql } from "@/lib/db";
import { creditState } from "@/lib/ops";
import { RUN_STATE } from "@/lib/status";
import { Badge, Card, CardHeader, Empty, Stat, Td, Th, fmtDate } from "@/components/ui";
import { CheckBalanceButton } from "@/components/check-balance";

export default async function CreditsPage() {
  await requireTeam();
  const [c, runs, [hunter]] = await Promise.all([
    creditState(),
    sql`select * from runs order by started_at desc limit 100`,
    sql`select balance, checked_at from credit_checks where provider = 'hunter' order by checked_at desc limit 1`,
  ]);
  return (
    <div className="space-y-6">
      <div className="grid gap-3 md:grid-cols-4">
        <Stat label="BetterFetch balance" value={c.balance ?? "—"} hint={<>checked {fmtDate(c.checkedAt, true)} · <CheckBalanceButton /></>} />
        <Stat label="Days of runs left" value={c.daysLeft ?? "—"} hint={`amber below ${c.lowThreshold} credits`} />
        <Stat label="Waiting for credits" value={c.waiting} />
        <Stat label="Hunter credits left" value={hunter?.balance ?? "—"} hint={hunter ? `checked ${fmtDate(hunter.checked_at, true)}` : "not checked yet"} />
      </div>
      <Card>
        <CardHeader title="Runs" sub="Every run with its outcome, credits and errors." />
        {runs.length === 0 ? (
          <Empty>No runs yet.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="border-b border-line bg-canvas">
                <tr>
                  <Th>Started</Th><Th>Trigger</Th><Th>State</Th><Th>Found</Th><Th>Processed</Th><Th>Q / F / D</Th>
                  <Th>Waiting</Th><Th>Page credits</Th><Th>Hunter</Th><Th>Errors</Th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {runs.map((r) => {
                  const st = RUN_STATE[r.status] ?? { label: r.status, tone: "grey" as const };
                  const errors = (r.errors as { stage?: string; error?: string; company?: string }[]) ?? [];
                  return (
                    <tr key={r.id}>
                      <Td className="whitespace-nowrap">
                        {fmtDate(r.started_at, true)}
                        {r.github_run_url ? <a href={r.github_run_url} target="_blank" rel="noreferrer" className="block text-xs text-brand underline">GitHub run</a> : null}
                      </Td>
                      <Td>{r.trigger}</Td>
                      <Td>
                        <Badge tone={st.tone}>{st.label}</Badge>
                        {r.stopped_at ? <div className="text-xs text-muted">stopped {fmtDate(r.stopped_at, true)}</div> : null}
                      </Td>
                      <Td>{r.found}</Td>
                      <Td>{r.qualified + r.flagged + r.dropped} of {r.shortlisted}</Td>
                      <Td>{r.qualified} / {r.flagged} / {r.dropped}</Td>
                      <Td>{r.waiting}</Td>
                      <Td className="whitespace-nowrap">{r.credits_used} used<div className="text-xs text-muted">{r.credits_before ?? "—"} → {r.credits_after ?? "—"}</div></Td>
                      <Td className="whitespace-nowrap">{r.hunter_used} used<div className="text-xs text-muted">{r.hunter_remaining_after ?? "—"} left</div></Td>
                      <Td>
                        {errors.length ? (
                          <details>
                            <summary className="cursor-pointer text-sm text-red-700">{errors.length}</summary>
                            <ul className="mt-1 space-y-1 text-xs">
                              {errors.map((e, i) => <li key={i}>[{e.stage}] {e.company ? `${e.company}: ` : ""}{e.error}</li>)}
                            </ul>
                          </details>
                        ) : "0"}
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
