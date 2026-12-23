"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { cx } from "@/components/ui";
import type { LiveAction, LiveCompany, LiveDraft, LiveMeeting, LiveSnapshot, LiveThread, OutreachStatus, ReplyLabel, Section } from "@/lib/live/types";

// The public /live board. Read-only: it only polls GET /api/live every 3 seconds and redraws.
// Sized for a 1440px projector: body text ≥14px, labels ≥13px; panels stack on a phone.

const POLL_MS = 3_000;
const IST = "Asia/Kolkata";

const fmtTime = (iso: string) => new Date(iso).toLocaleString("en-IN", { timeZone: IST, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
const fmtClock = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { timeZone: IST, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
const fmtMeeting = (iso: string) => new Date(iso).toLocaleString("en-IN", { timeZone: IST, weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
const stageWords = (s: string | null) => (s ? s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) : "—");
function ago(ms: number) {
  const s = Math.max(0, Math.round(ms / 1000));
  return s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m` : s < 86400 ? `${Math.floor(s / 3600)}h` : `${Math.floor(s / 86400)}d`;
}

// ── chips (13px, same colours as the rest of the app) ──────────────────────────────────────────
const TONES = {
  green: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  amber: "bg-amber-50 text-amber-900 ring-amber-200",
  red: "bg-red-50 text-red-800 ring-red-200",
  grey: "bg-zinc-100 text-zinc-700 ring-zinc-200",
  brand: "bg-brand-soft text-brand-strong ring-brand/20",
  blue: "bg-sky-50 text-sky-800 ring-sky-200",
};
type Tone = keyof typeof TONES;
function Chip({ tone = "grey", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={cx("inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-[13px] font-medium ring-1 ring-inset", TONES[tone])}>{children}</span>;
}

const STATUS: Record<LiveCompany["status"], [string, Tone]> = { qualified: ["Qualified", "green"], flagged: ["Flagged", "amber"], dropped: ["Dropped", "red"] };
const OUTREACH: Record<OutreachStatus, [string, Tone]> = {
  not_drafted: ["Not drafted", "grey"], draft_ready: ["Draft ready", "amber"], sent: ["Sent", "blue"], replied: ["Replied", "brand"], meeting_booked: ["Meeting booked", "green"],
};
const LABEL: Record<ReplyLabel, [string, Tone]> = {
  interested: ["Interested", "green"], not_interested: ["Not interested", "grey"], ambiguous: ["Ambiguous → human", "amber"],
  confirms: ["Confirms", "green"], counter_proposes: ["Counter-proposes", "blue"], unsubscribe: ["Unsubscribe", "red"],
  question: ["Question", "brand"], auto_reply: ["Auto-reply → silent", "grey"], referral: ["Referral → human", "amber"],
  adversarial: ["Tried to change the rules → human", "red"], vague_time: ["No exact time", "blue"],
};

// ── icons ─────────────────────────────────────────────────────────────────────────────────────
const Svg = ({ children, className }: { children: ReactNode; className?: string }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" className={cx("h-4 w-4 shrink-0", className)} aria-hidden>{children}</svg>
);
const LinkIcon = () => <Svg><path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7" /><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7" /></Svg>;
const StepIcon = () => <Svg className="text-emerald-600"><path d="M20 6 9 17l-5-5" /></Svg>;
const SilentIcon = () => <Svg className="text-zinc-500"><path d="M11 5 6 9H2v6h4l5 4z" /><path d="m23 9-6 6M17 9l6 6" /></Svg>;
const EscalateIcon = () => <Svg className="text-amber-600"><path d="M12 9v4M12 17h.01" /><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" /></Svg>;

// ── layout pieces ─────────────────────────────────────────────────────────────────────────────
function Panel({ title, sub, children, className }: { title: string; sub?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("flex min-w-0 flex-col rounded-xl border border-line bg-surface shadow-sm", className)}>
      <header className="border-b border-line px-5 py-3.5">
        <h2 className="text-lg font-semibold">{title}</h2>
        {sub ? <p className="mt-0.5 text-sm text-muted">{sub}</p> : null}
      </header>
      <div className="min-h-0 flex-1">{children}</div>
    </section>
  );
}
const EmptyState = ({ children }: { children: ReactNode }) => <p className="px-5 py-10 text-center text-[15px] text-muted">{children}</p>;
function ComingOnline({ children }: { children: ReactNode }) {
  return (
    <div className="px-5 py-10 text-center">
      <Chip tone="blue"><span className="mr-1.5 h-2 w-2 rounded-full bg-sky-500" />Coming online</Chip>
      <p className="mt-3 text-[15px] text-muted">{children}</p>
    </div>
  );
}
function Body<T extends unknown[]>({ s, soon, empty, children }: { s: Section<T>; soon: ReactNode; empty: ReactNode; children: (items: T) => ReactNode }) {
  if (!s.available) return <ComingOnline>{soon}</ComingOnline>;
  if (!s.items.length) return <EmptyState>{empty}</EmptyState>;
  return <>{children(s.items)}</>;
}

function Counter({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="rounded-xl border border-line bg-surface px-5 py-4 shadow-sm">
      <div className="text-[13px] font-medium uppercase tracking-wide text-muted">{label}</div>
      <div className="mt-1 text-4xl font-semibold tabular-nums">{value}</div>
      <div className="mt-1 min-h-5 text-sm text-muted">{hint}</div>
    </div>
  );
}

/** Highlights the reading's quoted words inside the prospect's message, when they appear there. */
function Highlighted({ text, quote }: { text: string; quote?: string }) {
  const i = quote ? text.toLowerCase().indexOf(quote.toLowerCase()) : -1;
  if (!quote || i < 0) return <>{text}</>;
  return <>{text.slice(0, i)}<mark className="rounded bg-amber-100 px-0.5 text-ink">{text.slice(i, i + quote.length)}</mark>{text.slice(i + quote.length)}</>;
}

// ── sections ──────────────────────────────────────────────────────────────────────────────────
function Companies({ items, fresh }: { items: LiveCompany[]; fresh: Set<string> }) {
  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="w-full text-sm">
        <thead className="sticky top-0 z-10 border-b border-line bg-canvas text-left text-[13px] uppercase tracking-wide text-muted">
          <tr><th className="px-4 py-2.5 font-semibold">Company</th><th className="px-3 py-2.5 font-semibold">Status</th><th className="px-3 py-2.5 font-semibold">Why</th>
            <th className="px-3 py-2.5 font-semibold">Sources</th><th className="px-3 py-2.5 font-semibold">Contact</th><th className="px-4 py-2.5 font-semibold">Outreach</th></tr>
        </thead>
        <tbody className="divide-y divide-line align-top">
          {items.map((c) => (
            <tr key={c.id} className={cx(fresh.has(c.id) && "live-new")}>
              <td className="px-4 py-3"><div className="text-[15px] font-semibold">{c.name}</div><div className="text-[13px] text-muted">{stageWords(c.stage)}</div></td>
              <td className="px-3 py-3"><Chip tone={STATUS[c.status][1]}>{STATUS[c.status][0]}</Chip></td>
              <td className="max-w-56 px-3 py-3">{c.reason ?? "—"}</td>
              <td className="px-3 py-3">
                <div className="flex gap-2">
                  {c.sources.length ? c.sources.map((u, i) => (
                    <a key={u} href={u} target="_blank" rel="noopener noreferrer nofollow" title={new URL(u).hostname} aria-label={`Source ${i + 1}: ${new URL(u).hostname}`}
                      className="rounded-md border border-line p-1.5 text-brand hover:bg-brand-soft"><LinkIcon /></a>
                  )) : <span className="text-muted">—</span>}
                </div>
              </td>
              <td className="px-3 py-3">
                {c.contact ? (
                  <>
                    <div className="flex flex-wrap items-center gap-1.5 font-medium">{c.contact.name} <Chip>Demo only</Chip></div>
                    <div className="text-[13px] text-muted">{c.contact.role ?? "—"} · {c.contact.email}</div>
                  </>
                ) : <span className="text-muted">No contact</span>}
              </td>
              <td className="px-4 py-3">{c.status === "dropped" ? <span className="text-muted">—</span> : <Chip tone={OUTREACH[c.outreach][1]}>{OUTREACH[c.outreach][0]}</Chip>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Review({ items, now, fresh }: { items: LiveDraft[]; now: number | null; fresh: Set<string> }) {
  return (
    <ul className="divide-y divide-line">
      {items.map((d) => (
        <li key={d.id} className={cx("px-5 py-3", fresh.has(d.id) && "live-new")}>
          <div className="flex items-start justify-between gap-3">
            <div className="text-[15px] font-medium">{d.subject}</div>
            <span className="whitespace-nowrap text-[13px] text-muted">{now ? `${ago(now - Date.parse(d.createdAt))} old` : fmtTime(d.createdAt)}</span>
          </div>
          <div className="text-sm text-muted">{d.contact}{d.role ? `, ${d.role}` : ""} · {d.company}</div>
        </li>
      ))}
    </ul>
  );
}

function AgentStatus({ agent }: { agent: LiveSnapshot["agent"] }) {
  if (!agent) return <span className="text-sm text-muted">Agent: coming online</span>;
  const secs = agent.lastCheckSeconds ?? agent.lastBeatSeconds;
  return agent.online
    ? <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-3 py-1 text-sm font-semibold text-emerald-800 ring-1 ring-inset ring-emerald-200">Agent: online · last check {secs}s ago</span>
    : <span className="inline-flex items-center gap-1.5 rounded-full bg-zinc-100 px-3 py-1 text-sm font-semibold text-zinc-700 ring-1 ring-inset ring-zinc-200">Agent: offline · last seen {Math.round(agent.lastBeatSeconds / 60)} min ago</span>;
}

function Conversations({ items, fresh }: { items: LiveThread[]; fresh: Set<string> }) {
  return (
    <div className="max-h-[720px] space-y-4 overflow-y-auto p-4">
      {items.map((t) => (
        <article key={t.id} className={cx("rounded-lg border border-line", fresh.has(t.id) && "live-new")}>
          <header className="flex items-center justify-between gap-3 border-b border-line bg-canvas px-4 py-2.5">
            <div className="text-[15px] font-semibold">{t.contact} <span className="font-normal text-muted">· {t.company}</span></div>
            <div className="flex items-center gap-2">
              {t.needsHuman ? <Chip tone="red">Needs a human</Chip> : null}
              <Chip tone={t.status === "meeting_booked" ? "green" : t.status === "escalated" ? "amber" : t.status === "unsubscribed" || t.status === "closed" ? "grey" : "blue"}>{t.status.replace(/_/g, " ")}</Chip>
            </div>
          </header>
          {t.needsHuman && t.escalationReason ? <p className="border-b border-line bg-red-50 px-4 py-2 text-sm text-red-900">Handed to a person: {t.escalationReason}</p> : null}
          <div className="space-y-3 p-4">
            {t.messages.length ? t.messages.map((m) => {
              const ours = m.direction === "outbound";
              return (
                <div key={m.id} className={cx("flex flex-col", ours ? "items-end" : "items-start", fresh.has(m.id) && "live-new")}>
                  <div className={cx("max-w-[85%] rounded-2xl px-4 py-2.5 text-sm", ours ? "rounded-br-sm bg-brand text-white" : "rounded-bl-sm bg-zinc-100 text-ink")}>
                    <p className={cx("mb-1 text-[13px] font-semibold", ours ? "text-white/85" : "text-muted")}>{ours ? "Us" : t.contact} · {m.subject}</p>
                    <p className="whitespace-pre-line leading-relaxed"><Highlighted text={m.body} quote={ours ? undefined : m.reading?.quote} /></p>
                  </div>
                  <span className="mt-1 text-[13px] text-muted">{fmtTime(m.at)} IST</span>
                  {!ours ? (
                    m.reading ? (
                      <div className="mt-2 w-full max-w-[85%] rounded-lg border border-line bg-white px-3.5 py-2.5 text-sm">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[13px] font-semibold uppercase tracking-wide text-muted">Agent&apos;s reading</span>
                          <Chip tone={LABEL[m.reading.label][1]}>{LABEL[m.reading.label][0]}</Chip>
                          {m.reading.confidence != null ? <span className="text-[13px] text-muted">{Math.round(m.reading.confidence * 100)}% sure</span> : null}
                        </div>
                        <p className="mt-1.5">{m.reading.reason}</p>
                        <blockquote className="mt-1.5 border-l-4 border-amber-300 pl-3"><mark className="rounded bg-amber-100 px-1 text-ink">&ldquo;{m.reading.quote}&rdquo;</mark></blockquote>
                      </div>
                    ) : <p className="mt-2 text-[13px] text-muted">Agent is reading this reply…</p>
                  ) : null}
                </div>
              );
            }) : <p className="text-sm text-muted">No messages yet.</p>}
          </div>
        </article>
      ))}
    </div>
  );
}

function Actions({ items, fresh }: { items: LiveAction[]; fresh: Set<string> }) {
  return (
    <ol className="max-h-[720px] divide-y divide-line overflow-y-auto">
      {items.map((a) => (
        <li key={a.id} className={cx("flex gap-3 px-5 py-2.5 text-sm", a.kind === "silent" && "bg-zinc-50", a.kind === "escalated" && "bg-amber-50/60", a.kind === "blocked" && "bg-red-50/60", fresh.has(a.id) && "live-new")}>
          <span className="mt-0.5">{a.kind === "silent" ? <SilentIcon /> : a.kind === "escalated" ? <EscalateIcon /> : <StepIcon />}</span>
          <div className="min-w-0 flex-1">
            <p><span className="font-medium">{a.step}</span> → {a.result}</p>
            <p className="text-[13px] text-muted">
              {fmtClock(a.at)} IST{a.company ? ` · ${a.company}` : ""}
              {a.kind === "silent" ? " · stayed silent" : a.kind === "escalated" ? " · escalated to a human" : a.kind === "blocked" ? " · blocked by a check" : ""}
            </p>
          </div>
        </li>
      ))}
    </ol>
  );
}

function Meetings({ items, fresh }: { items: LiveMeeting[]; fresh: Set<string> }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="border-b border-line bg-canvas text-left text-[13px] uppercase tracking-wide text-muted">
          <tr><th className="px-5 py-2.5 font-semibold">Who</th><th className="px-3 py-2.5 font-semibold">Company</th><th className="px-3 py-2.5 font-semibold">When (IST)</th>
            <th className="px-3 py-2.5 font-semibold">Invite sent</th><th className="px-5 py-2.5 font-semibold">Calendar</th></tr>
        </thead>
        <tbody className="divide-y divide-line">
          {items.map((m) => (
            <tr key={m.id} className={cx(fresh.has(m.id) && "live-new")}>
              <td className="px-5 py-3 text-[15px] font-medium">{m.who}</td>
              <td className="px-3 py-3">{m.company}</td>
              <td className="px-3 py-3 tabular-nums">{fmtMeeting(m.startsAt)}</td>
              <td className="px-3 py-3">{m.inviteSent ? <span className="font-semibold text-emerald-700">✓ Sent</span> : <span className="text-muted">Not yet</span>}</td>
              <td className="px-5 py-3"><Chip tone={m.calendarStatus === "confirmed" ? "green" : m.calendarStatus === "cancelled" ? "red" : "amber"}>{m.calendarStatus}</Chip></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ── the board ─────────────────────────────────────────────────────────────────────────────────
function ids(s: LiveSnapshot): string[] {
  const of = <T extends { id: string }>(x: Section<T[]>) => (x.available ? x.items.map((i) => i.id) : []);
  const msgs = s.conversations.available ? s.conversations.items.flatMap((t) => t.messages.map((m) => m.id)) : [];
  return [...of(s.companies), ...of(s.review), ...of(s.conversations), ...msgs, ...of(s.actions), ...of(s.meetings)];
}

export function LiveBoard({ first }: { first: LiveSnapshot | null }) {
  const [snap, setSnap] = useState<LiveSnapshot | null>(first);
  // Not shown until the first clock tick, so the server and browser render the same text.
  const [receivedAt, setReceivedAt] = useState<number>(() => Date.now());
  const [now, setNow] = useState<number | null>(null);
  const [failing, setFailing] = useState(false);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const seen = useRef<Set<string>>(new Set(first ? ids(first) : []));

  useEffect(() => {
    let busy = false, alive = true;
    const poll = async () => {
      if (busy) return;
      busy = true;
      try {
        const r = await fetch("/api/live", { cache: "no-store" });
        if (!r.ok) throw new Error(String(r.status));
        const next = (await r.json()) as LiveSnapshot;
        if (!alive) return;
        const all = ids(next);
        const isNew = new Set(all.filter((i) => !seen.current.has(i)));
        all.forEach((i) => seen.current.add(i));
        setFresh(isNew);
        setSnap(next);
        setReceivedAt(Date.now());
        setFailing(false);
      } catch {
        if (alive) setFailing(true);
      } finally {
        busy = false;
      }
    };
    if (!first) poll();
    const p = setInterval(poll, POLL_MS);
    const tick = setInterval(() => setNow(Date.now()), 1_000);
    return () => { alive = false; clearInterval(p); clearInterval(tick); };
  }, [first]);

  const c = snap?.counters;
  const dash = (v: number | null | undefined) => (v == null ? "—" : v.toLocaleString("en-IN"));
  return (
    <main className="mx-auto max-w-[1440px] space-y-5 px-4 py-5 text-[15px] sm:px-6">
      <header className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-xl border border-line bg-surface px-5 py-4 shadow-sm">
        <span className="inline-block h-7 w-7 rounded-lg bg-brand" aria-hidden />
        <h1 className="text-2xl font-semibold tracking-tight">Sprinto · Outreach to Meeting, live</h1>
        <span className="inline-flex items-center gap-2 rounded-full bg-emerald-50 px-3 py-1 text-sm font-semibold text-emerald-800 ring-1 ring-inset ring-emerald-200">
          <span className="relative flex h-2.5 w-2.5">
            {!failing ? <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-500 opacity-75" /> : null}
            <span className={cx("relative inline-flex h-2.5 w-2.5 rounded-full", failing ? "bg-zinc-400" : "bg-emerald-500")} />
          </span>
          {failing ? "Reconnecting…" : "Live"}
        </span>
        <span className="text-sm text-muted">Updated {now ? `${ago(now - receivedAt)} ago` : "just now"}</span>
        <AgentStatus agent={snap?.agent ?? null} />
        <span className="ml-auto text-sm text-muted">All times IST · read-only view</span>
      </header>

      {!snap ? (
        <div className="rounded-xl border border-line bg-surface p-10 text-center text-muted">Connecting to live data…</div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-6">
            <Counter label="Emails sent" value={dash(c?.emailsSent)} hint={c?.emailsSent == null ? "coming online" : "to the test inbox"} />
            <Counter label="Replies" value={dash(c?.replies)} hint={c?.replies == null ? "coming online" : "from prospects"} />
            <Counter label="Meetings booked" value={dash(c?.meetingsBooked)} hint={c?.meetingsBooked == null ? "coming online" : "on the calendar"} />
            <Counter label="Avg agent reply time" value={c?.avgReplySeconds == null ? "—" : `${dash(c.avgReplySeconds)}s`} hint={c?.replies == null ? "coming online" : c?.avgReplySeconds == null ? "no replies yet" : "from reply to our answer"} />
            <Counter label="Disagreement score" value={c?.disagreement ? (c.disagreement.drafts ? c.disagreement.score : "—") : "—"}
              hint={c?.disagreement ? `0–100, lower is better · ${c.disagreement.drafts} draft${c.disagreement.drafts === 1 ? "" : "s"}` : "coming online"} />
            <Counter label="Agent cost" value={c?.agentCostInr == null ? "—" : `₹${c.agentCostInr.toFixed(2)}`}
              hint={c?.agentCostInr == null ? "coming online" : "Gemini, reading and replying"} />
          </div>

          <div className="grid gap-5 lg:grid-cols-5">
            <Panel className="lg:col-span-3" title="ICP-fit companies" sub="Found and checked against Sprinto's ideal customer profile, with the evidence behind each call.">
              <Body s={snap.companies} soon="Company research results appear here." empty="No companies yet: the next daily run adds them.">
                {(items) => <Companies items={items} fresh={fresh} />}
              </Body>
            </Panel>
            <Panel className="lg:col-span-2" title="Review & send" sub="Drafts waiting for a person to approve, edit or reject. Sending happens in the operator console.">
              <Body s={snap.review} soon="Drafts waiting for review appear here." empty="No drafts waiting for review.">
                {(items) => <Review items={items} now={now} fresh={fresh} />}
              </Body>
            </Panel>
          </div>

          <div className="grid gap-5 lg:grid-cols-5">
            <Panel className="lg:col-span-3" title="Conversations" sub="Every email thread with a prospect, newest activity first, and how the agent read each reply.">
              <Body s={snap.conversations} soon="The meeting-booking agent's email threads appear here." empty="No replies yet: waiting for the prospect.">
                {(items) => <Conversations items={items} fresh={fresh} />}
              </Body>
            </Panel>
            <Panel className="lg:col-span-2" title="Action log" sub="Every step the agent takes, including when it stays silent or hands over to a human.">
              <Body s={snap.actions} soon="The agent's steps appear here as it works." empty="No agent steps yet.">
                {(items) => <Actions items={items} fresh={fresh} />}
              </Body>
            </Panel>
          </div>

          <Panel title="Meetings" sub="Meetings the agent booked.">
            <Body s={snap.meetings} soon="Booked meetings appear here." empty="No meetings booked yet.">
              {(items) => <Meetings items={items} fresh={fresh} />}
            </Body>
          </Panel>
        </>
      )}
    </main>
  );
}
