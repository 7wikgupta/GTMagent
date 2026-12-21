import "server-only";
import cfg from "@/generated/config.json";
import { sql } from "./db";

/** Slack alert from the dashboard (team only; never shown to clients). Never throws. */
export async function slackAlert(title: string, lines: string[]) {
  const url = process.env.SLACK_WEBHOOK_URL;
  if (!url) return;
  try {
    await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: `*${title}*\n${lines.join("\n")}` }),
    });
  } catch (e) {
    console.error("slack_alert_failed", e);
  }
}

/** BetterFetch balance via the account endpoint. The key never reaches the browser. */
export async function checkBetterFetchBalance(): Promise<{ balance: number; resetsAt: string | null }> {
  const key = process.env.BETTERFETCH_API_KEY;
  if (!key) throw new Error("BETTERFETCH_API_KEY not set");
  const r = await fetch("https://betterfetch.co/api/v1/account", {
    headers: { Authorization: `Bearer ${key}` },
    cache: "no-store",
  });
  if (!r.ok) throw new Error(`BetterFetch account check failed (${r.status})`);
  const j = await r.json();
  const balance = Number((j.account ?? j).creditsBalance ?? 0);
  await sql`insert into credit_checks (provider, balance, detail)
            values ('betterfetch', ${balance}, ${sql.json({ planId: j.planId, creditsResetAt: j.creditsResetAt })})`;
  return { balance, resetsAt: j.creditsResetAt ?? null };
}

export type CreditState = {
  balance: number | null;
  checkedAt: Date | null;
  waiting: number;
  stoppedAt: Date | null;
  lowThreshold: number;
  daysLeft: number | null;
  state: "out" | "low" | "ok" | "unknown";
};

export async function creditState(): Promise<CreditState> {
  const [[chk], [w], [stop]] = await Promise.all([
    sql<{ balance: string | null; checked_at: Date }[]>`
      select balance, checked_at from credit_checks where provider = 'betterfetch' order by checked_at desc limit 1`,
    sql<{ n: number }[]>`select count(*)::int as n from companies where status = 'waiting_for_credits'`,
    sql<{ stopped_at: Date | null }[]>`
      select stopped_at from runs where status = 'stopped_no_credits' order by started_at desc limit 1`,
  ]);
  const balance = chk?.balance == null ? null : Number(chk.balance);
  const perDay = Math.max(1, cfg.shortlistSize * cfg.pagesPerCompany);
  const lowThreshold = Number(process.env.LOW_CREDITS_THRESHOLD ?? cfg.lowBalanceThreshold);
  const state = balance == null ? "unknown" : balance <= 0 ? "out" : balance < lowThreshold ? "low" : "ok";
  return {
    balance,
    checkedAt: chk?.checked_at ?? null,
    waiting: w?.n ?? 0,
    stoppedAt: stop?.stopped_at ?? null,
    lowThreshold,
    daysLeft: balance == null ? null : Math.floor(balance / perDay),
    state,
  };
}

/** A run is in progress if a run row says so and is still sending heartbeats. */
export async function runInProgress(): Promise<boolean> {
  const rows = await sql`
    select 1 from runs where status = 'running' and heartbeat_at > now() - interval '3 hours' limit 1`;
  return rows.length > 0;
}

export function githubConfig() {
  return {
    token: process.env.GITHUB_DISPATCH_TOKEN,
    repo: process.env.GITHUB_REPO, // "owner/name"
    workflow: process.env.GITHUB_WORKFLOW_FILE ?? "pipeline.yml",
    draftWorkflow: process.env.GITHUB_DRAFT_WORKFLOW_FILE ?? "draft.yml",
    ref: process.env.GITHUB_REF_NAME ?? "main",
  };
}

export type Dispatch =
  | { ok: true; runsUrl: string; runUrl: string | null }
  | { ok: false; reason: "not_configured" | "token" | "rejected"; detail: string };

/** Starts a GitHub workflow. A rejected token also alerts the team on Slack. Never throws. */
export async function dispatchWorkflow(workflow: string, inputs: Record<string, string>, what: string): Promise<Dispatch> {
  const gh = githubConfig();
  if (!gh.token || !gh.repo) {
    return { ok: false, reason: "not_configured", detail: "GITHUB_DISPATCH_TOKEN / GITHUB_REPO missing in Vercel" };
  }
  try {
    const r = await fetch(`https://api.github.com/repos/${gh.repo}/actions/workflows/${workflow}/dispatches`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${gh.token}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: gh.ref, inputs }),
    });
    if (r.status === 401 || r.status === 403) {
      await slackAlert(`${what} failed: GitHub token rejected`, [
        `GitHub returned ${r.status} for the workflow dispatch.`,
        "Generate a new fine-grained token (this repo only, Actions: read and write) and update GITHUB_DISPATCH_TOKEN in Vercel.",
      ]);
      return { ok: false, reason: "token", detail: `GitHub returned ${r.status}` };
    }
    if (!r.ok) return { ok: false, reason: "rejected", detail: `(${r.status}): ${(await r.text()).slice(0, 200)}` };
    // Newer API versions may return run details; 204 has no body.
    const j = await r.json().catch(() => null);
    return { ok: true, runsUrl: `https://github.com/${gh.repo}/actions/workflows/${workflow}`, runUrl: j?.html_url ?? null };
  } catch {
    return { ok: false, reason: "rejected", detail: "couldn't reach GitHub" };
  }
}
