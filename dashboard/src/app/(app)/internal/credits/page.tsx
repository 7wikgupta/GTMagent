import { requireTeam } from "@/lib/auth";
import { sql } from "@/lib/db";
import { creditState } from "@/lib/ops";
import { RUN_STATE } from "@/lib/status";
import { Badge, Card, CardHeader, ComingOnline, Empty, Stat, Td, Th, fmtDate } from "@/components/ui";
import { CheckBalanceButton } from "@/components/check-balance";
import { TestInboxControls } from "@/components/test-inbox";
import { phase3Ready } from "@/lib/schema";
import { reviewDeps } from "@/lib/review/deps.ts";
import { allowlistOf, sendBlocker, testInbox } from "@/lib/review/service.ts";

async function inboxState() {
  try {
    const list = allowlistOf(process.env);
    return { list: [...list.addresses, ...list.domains.map((d) => `@${d}`)], inbox: await testInbox(sql, process.env),
      blocked: await sendBlocker(reviewDeps()), bad: null as string | null };
  } catch (e) {
    return { list: [], inbox: null, blocked: null, bad: (e as Error).message };
  }
}

export default async function CreditsPage() {
  await requireTeam();
  const ready = await phase3Ready();     // the test inbox tables arrive with migration 003
  const [c, runs, [hunter], ib, changes, checks] = await Promise.all([
    creditState(),
    sql`select * from runs order by started_at desc limit 100`,
    sql`select balance, checked_at from credit_checks where provider = 'hunter' order by checked_at desc limit 1`,
    ready ? inboxState() : null,
    ready ? sql`select * from test_inbox_changes order by changed_at desc limit 10` : [],
    ready ? sql`select * from test_inbox_checks order by sent_at desc limit 5` : [],
  ]);
  return (
    <div className="space-y-6">
      <div className="grid gap-3 md:grid-cols-4">
        <Stat label="BetterFetch balance" value={c.balance ?? "—"} hint={<>checked {fmtDate(c.checkedAt, true)} · <CheckBalanceButton /></>} />
        <Stat label="Days of runs left" value={c.daysLeft ?? "—"} hint={`amber below ${c.lowThreshold} credits`} />
        <Stat label="Waiting for credits" value={c.waiting} />
        <Stat label="Hunter credits left" value={hunter?.balance ?? "—"} hint={hunter ? `checked ${fmtDate(hunter.checked_at, true)}` : "not checked yet"} />
      </div>
      {!ib ? <ComingOnline title="Test inbox">Review and sending start once the Phase 3 database update is applied.</ComingOnline> : <Card>
        <CardHeader title="Test inbox" sub="Every email from the review screen goes here, never to the contact. Team only." />
        <div className="grid gap-4 p-5 text-sm md:grid-cols-2">
          <div className="space-y-2">
            {ib.bad ? <p className="text-red-800">{ib.bad}</p> : null}
            <p>Test inbox: <b>{ib.inbox?.address ?? "not set"}</b> <span className="text-muted">({ib.inbox?.source === "dashboard" ? "set here" : ib.inbox?.source === "env" ? "from TEST_INBOX_ADDRESS" : "—"})</span></p>
            <p className="text-muted">Allowed (TEST_INBOX_ALLOWLIST, changed only by someone with deploy access): {ib.list.join(", ") || "nothing"}</p>
            <p>{ib.blocked ? <Badge tone="red">Not sending</Badge> : <Badge tone="green">Ready to send</Badge>} {ib.blocked ?? ""}</p>
            <TestInboxControls current={ib.inbox?.address ?? null} />
          </div>
          <div className="space-y-3">
            <div>
              <h3 className="mb-1 font-semibold">Changes</h3>
              {changes.length ? <ul className="space-y-1">{changes.map((x) => <li key={x.id}>{fmtDate(x.changed_at, true)}: {x.old_address ?? "(none)"} → <b>{x.new_address}</b> <span className="text-muted">by {x.changed_by}</span></li>)}</ul> : <p className="text-muted">No changes yet.</p>}
            </div>
            <div>
              <h3 className="mb-1 font-semibold">Check emails</h3>
              {checks.length ? <ul className="space-y-1">{checks.map((x) => <li key={x.id}>{fmtDate(x.sent_at, true)}: {x.address} {x.ok ? <Badge tone="green">sent</Badge> : <Badge tone="red">{x.error}</Badge>}</li>)}</ul> : <p className="text-muted">None sent yet.</p>}
            </div>
          </div>
        </div>
      </Card>}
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
