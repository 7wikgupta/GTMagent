import "server-only";
import { liveSql, resetLiveSql } from "../db";
import { existingTables } from "../schema";
import { maskEmail, maskEmailsIn, safeUrl } from "./mask.ts";
import type { LiveAction, LiveCompany, LiveDraft, LiveMeeting, LiveSnapshot, LiveThread, OutreachStatus, Section } from "./types.ts";

// Builds what the public /live page shows. Every field is chosen here on purpose: masked emails, no credits,
// traces, prompts, vendor names or our sender address. A missing table makes its section "Coming online";
// a failing query does the same for that section only, and is logged by name.

const LIVE4 = ["threads", "messages", "agent_readings", "agent_actions", "meetings"];
const iso = (d: Date | string | null) => (d ? new Date(d).toISOString() : "");
const name = (f?: string | null, l?: string | null) => [f, l].filter(Boolean).join(" ") || "—";

async function section<T>(ok: boolean, label: string, f: () => Promise<T>): Promise<Section<T>> {
  if (!ok) return { available: false };
  try {
    return { available: true, items: await f() };
  } catch (e) {
    console.error("live_section_failed", label, (e as Error).name);
    return { available: false };
  }
}

async function num(ok: boolean, label: string, f: () => Promise<number | null>): Promise<number | null> {
  if (!ok) return null;
  try {
    return await f();
  } catch (e) {
    console.error("live_counter_failed", label, (e as Error).name);
    return null;
  }
}

export async function buildSnapshot(): Promise<LiveSnapshot> {
  const sql = liveSql();
  const t = await existingTables(sql);
  const p3 = t.has("feedback_records") && t.has("email_sends");
  const p4 = LIVE4.every((x) => t.has(x));

  const outreach = async (contactIds: string[]): Promise<Map<string, OutreachStatus>> => {
    const m = new Map<string, OutreachStatus>();
    if (!contactIds.length) return m;
    // No array parameters: through the transaction pooler (prepare: false) they can stall. The tables are small.
    const wanted = new Set(contactIds);
    for (const r of (await sql`select contact_id, status from drafts`).filter((x) => wanted.has(x.contact_id))) {
      const s: OutreachStatus = r.status === "sent_approved" || r.status === "sent_edited" ? "sent" : r.status === "pending" ? "draft_ready" : "not_drafted";
      const rank = { not_drafted: 0, draft_ready: 1, sent: 2, replied: 3, meeting_booked: 4 };
      if (!m.has(r.contact_id) || rank[s] > rank[m.get(r.contact_id)!]) m.set(r.contact_id, s);
    }
    if (p4) {
      try {
        for (const r of await sql`
          select t.contact_id,
                 bool_or(exists (select 1 from meetings x where x.thread_id = t.id and x.calendar_status <> 'cancelled')) as met,
                 bool_or(exists (select 1 from messages x where x.thread_id = t.id and x.direction = 'inbound')) as replied
          from threads t group by t.contact_id`) {
          if (!wanted.has(r.contact_id)) continue;
          m.set(r.contact_id, r.met ? "meeting_booked" : r.replied ? "replied" : "sent");
        }
      } catch (e) {
        console.error("live_outreach_failed", (e as Error).name);
      }
    }
    return m;
  };

  // One query at a time: through Supabase's transaction pooler, postgres.js pipelining several queries on a
  // connection stalled /live (seen 23 Dec, once the 004 tables added more queries). The tables are small.
  const steps: (() => Promise<unknown>)[] = [
    () => num(p3 || p4, "emails_sent", async () => {
      const [r] = p3 && p4
        ? await sql`select (select count(*) from messages where direction = 'outbound')
                         + (select count(*) from email_sends s where s.state = 'sent'
                            and not exists (select 1 from messages m where m.message_id = s.message_id)) as n`
        : p3 ? await sql`select count(*) as n from email_sends where state = 'sent'`
          : await sql`select count(*) as n from messages where direction = 'outbound'`;
      return Number(r.n);
    }),
    () => num(p4, "replies", async () => Number((await sql`select count(*) as n from messages where direction = 'inbound'`)[0].n)),
    () => num(p4, "meetings", async () => Number((await sql`select count(*) as n from meetings where calendar_status <> 'cancelled'`)[0].n)),
    () => num(p4, "reply_time", async () => {
      // For each prospect message, seconds until our next email in the same thread.
      const [r] = await sql`
        select avg(extract(epoch from (select min(o.sent_at) from messages o
                   where o.thread_id = i.thread_id and o.direction = 'outbound' and o.sent_at >= i.sent_at) - i.sent_at)) as s
        from messages i where i.direction = 'inbound'`;
      return r.s == null ? null : Math.round(Number(r.s));
    }),
    () => (async () => {
      if (!p3) return null;
      try {
        const [r] = await sql`select round(avg(disagreement_score), 1) as score, count(*)::int as n from feedback_records`;
        return r.n ? { score: Number(r.score), drafts: r.n as number } : { score: 0, drafts: 0 };
      } catch (e) {
        console.error("live_counter_failed", "disagreement", (e as Error).name);
        return null;
      }
    })(),
    () => num(p4, "agent_cost", async () => Number((await sql`select coalesce(sum(cost_inr), 0) as n from threads`)[0].n)),
    () => section(t.has("companies") && t.has("contacts"), "companies", async (): Promise<LiveCompany[]> => {
      const rows = await sql`
        select c.id, c.name, c.funding_stage, c.status, c.status_reason,
               k.id as contact_id, k.first_name, k.last_name, k.position, k.email,
               (select array_agg(distinct f.source_url) from evidence e join evidence_facts f on f.evidence_id = e.id
                 where e.company_id = c.id and f.source_url is not null) as sources
        from companies c
        left join lateral (select * from contacts k where k.company_id = c.id order by k.found_at desc limit 1) k on true
        where c.status in ('qualified', 'flagged', 'dropped')
        order by case c.status when 'qualified' then 0 when 'flagged' then 1 else 2 end, c.status_updated_at desc nulls last
        limit 30`;
      const st = await outreach(rows.filter((r) => r.contact_id).map((r) => r.contact_id as string));
      return rows.map((r) => ({
        id: r.id, name: r.name, stage: r.funding_stage, status: r.status, reason: r.status_reason ? maskEmailsIn(String(r.status_reason)).slice(0, 160) : null,
        sources: ((r.sources ?? []) as unknown[]).map(safeUrl).filter((u): u is string => !!u).slice(0, 3),
        contact: r.contact_id ? { name: name(r.first_name, r.last_name), role: r.position, email: maskEmail(r.email) } : null,
        outreach: r.contact_id ? st.get(r.contact_id) ?? "not_drafted" : "not_drafted",
      }));
    }),
    () => section(t.has("drafts"), "review", async (): Promise<LiveDraft[]> =>
      (await sql`
        select d.id, d.subject, d.created_at, k.first_name, k.last_name, k.position, c.name as company
        from drafts d join contacts k on k.id = d.contact_id join companies c on c.id = d.company_id
        where d.status = 'pending' order by d.created_at asc limit 20`)
        .map((r) => ({ id: r.id, subject: maskEmailsIn(r.subject), contact: name(r.first_name, r.last_name), role: r.position, company: r.company, createdAt: iso(r.created_at) }))),
    () => section(p4, "conversations", async (): Promise<LiveThread[]> => {
      const threads = await sql`
        select t.id, t.status, t.escalated, t.escalation_reason, c.name as company, k.first_name, k.last_name,
               coalesce((select max(m.sent_at) from messages m where m.thread_id = t.id), t.updated_at) as last_at
        from threads t join companies c on c.id = t.company_id join contacts k on k.id = t.contact_id
        order by last_at desc limit 12`;
      if (!threads.length) return [];
      const msgs = await sql`
        select m.id, m.thread_id, m.direction, m.subject, m.body, m.sent_at,
               r.label, r.reason, r.quote, r.confidence
        from messages m left join agent_readings r on r.message_id = m.id
        where m.thread_id in (
          select x.id from (select t.id, coalesce((select max(mm.sent_at) from messages mm where mm.thread_id = t.id), t.updated_at) as last_at
                            from threads t order by last_at desc limit 12) x)
        order by m.sent_at asc`;
      return threads.map((th) => ({
        id: th.id, company: th.company, contact: name(th.first_name, th.last_name), status: th.status, lastAt: iso(th.last_at),
        needsHuman: Boolean(th.escalated), escalationReason: th.escalation_reason ? maskEmailsIn(String(th.escalation_reason)).slice(0, 200) : null,
        messages: msgs.filter((m) => m.thread_id === th.id).slice(-20).map((m) => ({
          id: m.id, direction: m.direction, subject: maskEmailsIn(m.subject), body: maskEmailsIn(m.body), at: iso(m.sent_at),
          reading: m.label ? { label: m.label, reason: maskEmailsIn(m.reason), quote: maskEmailsIn(m.quote), confidence: m.confidence == null ? null : Number(m.confidence) } : null,
        })),
      }));
    }),
    () => section(p4, "actions", async (): Promise<LiveAction[]> =>
      (await sql`
        select a.id, a.at, a.step, a.result, a.kind, c.name as company
        from agent_actions a left join threads t on t.id = a.thread_id left join companies c on c.id = t.company_id
        order by a.at desc limit 60`)
        .map((r) => ({ id: r.id, at: iso(r.at), step: maskEmailsIn(r.step), result: maskEmailsIn(r.result), kind: r.kind, company: r.company }))),
    () => section(p4, "meetings", async (): Promise<LiveMeeting[]> =>
      (await sql`
        select m.id, m.starts_at, m.invite_sent, m.calendar_status, c.name as company, k.first_name, k.last_name
        from meetings m join threads t on t.id = m.thread_id join companies c on c.id = t.company_id join contacts k on k.id = t.contact_id
        order by m.starts_at asc limit 20`)
        .map((r) => ({ id: r.id, who: name(r.first_name, r.last_name), company: r.company, startsAt: iso(r.starts_at), inviteSent: r.invite_sent, calendarStatus: r.calendar_status }))),
  ];
  const out: unknown[] = [];
  for (const step of steps) out.push(await step());
  const [emailsSent, replies, meetingsBooked, avgReplySeconds, disagreement, agentCostInr, companies, review, conversations, actions, meetings] = out as [
    number | null, number | null, number | null, number | null, LiveSnapshot["counters"]["disagreement"], number | null,
    Section<LiveCompany[]>, Section<LiveDraft[]>, Section<LiveThread[]>, Section<LiveAction[]>, Section<LiveMeeting[]>];

  let agent: LiveSnapshot["agent"] = null;
  if (t.has("agent_heartbeat")) {
    try {
      const [hb] = await sql`select extract(epoch from now() - beat_at)::float as beat, extract(epoch from now() - last_check_at)::float as chk from agent_heartbeat where id = 1`;
      if (hb) agent = { online: Number(hb.beat) < 120, lastBeatSeconds: Math.round(Number(hb.beat)), lastCheckSeconds: hb.chk == null ? null : Math.round(Number(hb.chk)) };
    } catch { agent = null; }
  }

  return {
    generatedAt: new Date().toISOString(),
    agent,
    counters: { emailsSent, replies, meetingsBooked, avgReplySeconds, disagreement, agentCostInr },
    companies, review, conversations, actions, meetings,
  };
}

// One snapshot at a time per server instance, reused for 2 s: many open screens cost one set of queries.
// A hard 10 s limit: if the database stalls, /live answers "coming online" instead of hanging (23 Dec incident).
const LIMIT_MS = 10_000;
const offline = (): LiveSnapshot => ({
  generatedAt: new Date().toISOString(), agent: null,
  counters: { emailsSent: null, replies: null, meetingsBooked: null, avgReplySeconds: null, disagreement: null, agentCostInr: null },
  companies: { available: false }, review: { available: false }, conversations: { available: false },
  actions: { available: false }, meetings: { available: false },
});
let cached: { at: number; snap: Promise<LiveSnapshot> } | null = null;
export function liveSnapshot(): Promise<LiveSnapshot> {
  if (cached && Date.now() - cached.at < 2_000) return cached.snap;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const limit = new Promise<LiveSnapshot>((resolve) => {
    timer = setTimeout(() => {
      console.error("live_snapshot_timeout");
      resetLiveSql();
      cached = null;
      resolve(offline());
    }, LIMIT_MS);
  });
  const snap = Promise.race([buildSnapshot().finally(() => clearTimeout(timer)), limit]).catch((e) => {
    cached = null;
    throw e;
  });
  cached = { at: Date.now(), snap };
  return snap;
}
