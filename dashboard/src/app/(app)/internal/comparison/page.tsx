import { requireTeam } from "@/lib/auth";
import { isUnlocked } from "@/lib/comparison-gate";
import { agreementByRun, disagreements, fetcherSummary, labelAccuracy } from "@/lib/comparison";
import cfg from "@/generated/config.json";
import { Card, CardHeader, Empty, LinkButton, Stat, Td, Th } from "@/components/ui";
import { UnlockForm } from "./unlock-form";
import { DisagreementRow } from "./disagreement-row";

const pct = (a: number, b: number) => (b ? `${Math.round((a / b) * 100)}%` : "—");

export default async function ComparisonPage() {
  const viewer = await requireTeam();
  if (!(await isUnlocked(viewer.id))) {
    return (
      <Card className="mx-auto max-w-md">
        <CardHeader title="Fetcher comparison" sub="Internal. Enter the comparison password to continue." />
        <div className="p-5"><UnlockForm /></div>
      </Card>
    );
  }
  const [summary, agreement, dis, acc] = await Promise.all([fetcherSummary(), agreementByRun(), disagreements(), labelAccuracy()]);
  const qName = Object.fromEntries(cfg.questions.map((q) => [q.id, q.question]));
  const runs = [...new Set(agreement.status.map((s) => s.run_id).concat(agreement.perQ.map((p) => p.run_id)))];

  return (
    <div className="space-y-6">
      <div className="flex justify-end">
        <LinkButton href="/api/comparison/export" prefetch={false}>Export CSV</LinkButton>
      </div>
      <Card>
        <CardHeader title="Per fetcher" sub="BetterFetch (production) vs our scraper (shadow), on the same URLs." />
        {summary.length === 0 ? <Empty>No comparisons yet. They appear after a run with the shadow fetcher on.</Empty> : (
          <table className="w-full">
            <thead className="border-b border-line bg-canvas"><tr><Th>Fetcher</Th><Th>Pages</Th><Th>Success</Th><Th>Avg time</Th><Th>Avg characters</Th><Th>Footer present</Th><Th>Credits</Th></tr></thead>
            <tbody className="divide-y divide-line">
              {summary.map((s) => (
                <tr key={s.fetcher}>
                  <Td className="font-medium">{s.fetcher === "ours" ? "Our scraper" : "BetterFetch"}</Td>
                  <Td>{s.pages}</Td><Td>{s.success}%</Td><Td>{s.avg_ms ?? "—"} ms</Td><Td>{s.avg_chars ?? "—"}</Td><Td>{s.footer ?? "—"}%</Td><Td>{s.credits}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <div className="grid gap-3 md:grid-cols-4">
        <Stat label="Reviewed disagreements" value={acc?.total ?? 0} />
        <Stat label="BetterFetch right" value={pct(acc?.bf ?? 0, acc?.total ?? 0)} hint={`${acc?.bf ?? 0} labels`} />
        <Stat label="Our scraper right" value={pct(acc?.ours ?? 0, acc?.total ?? 0)} hint={`${acc?.ours ?? 0} labels`} />
        <Stat label="Both wrong" value={pct(acc?.both_wrong ?? 0, acc?.total ?? 0)} hint={`${acc?.both_wrong ?? 0} labels`} />
      </div>
      <Card>
        <CardHeader title="Agreement by run" sub="Per Evidence Map question and on the final status. Newest first." />
        {runs.length === 0 ? <Empty>No data yet.</Empty> : (
          <table className="w-full">
            <thead className="border-b border-line bg-canvas">
              <tr><Th>Run date</Th>{cfg.questions.map((q) => <Th key={q.id}>{q.question}</Th>)}<Th>Final status</Th></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {runs.map((rid) => {
                const st = agreement.status.find((s) => s.run_id === rid);
                const date = st?.run_date ?? agreement.perQ.find((p) => p.run_id === rid)?.run_date;
                return (
                  <tr key={rid}>
                    <Td>{date}</Td>
                    {cfg.questions.map((q) => {
                      const r = agreement.perQ.find((p) => p.run_id === rid && p.question === q.id);
                      return <Td key={q.id}>{r ? `${pct(r.agree, r.total)} (${r.total})` : "—"}</Td>;
                    })}
                    <Td>{st ? `${pct(st.agree, st.total)} (${st.total})` : "—"}</Td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
      <Card>
        <CardHeader title="Disagreements" sub="Mark which fetcher was right. Labels are stored as ground truth." />
        {dis.length === 0 ? <Empty>No disagreements yet.</Empty> : (
          <div className="divide-y divide-line">
            {dis.map((d) => <DisagreementRow key={d.id} d={d} qName={qName} />)}
          </div>
        )}
      </Card>
    </div>
  );
}
