import "server-only";
import { currentUser } from "@clerk/nextjs/server";
import { forbidden, redirect } from "next/navigation";
import { cache } from "react";
import { sql } from "./db";

export type Role = "client" | "team";
export type Viewer = {
  id: string;
  email: string;
  name: string | null;
  role: Role;
  orgId: string;
  orgName: string;
  plan: "free" | "paid";
};

/**
 * Signed-in Clerk user → our `users` row (role + org). On first sign-in a user
 * whose address or email domain is in `allowed_domains` is created with that role (D32).
 * Returns null for anyone not allowed.
 */
export const getViewer = cache(async (): Promise<Viewer | null> => {
  if (process.env.OPEN_TEAM_VIEW === "true" || process.env.OPEN_TEAM_VIEW === "full") {
    // Read-only demo (see proxy.ts): every visitor is shown as the first team user.
    const [t] = await sql<Viewer[]>`
      select u.id, u.email, 'Demo viewer' as name, u.role, u.org_id as "orgId", o.name as "orgName", o.plan
      from users u join organizations o on o.id = u.org_id
      where u.role = 'team' and not u.disabled order by u.created_at limit 1`;
    return t ?? null;
  }
  const u = await currentUser();
  if (!u) return null;
  const primary = u.emailAddresses.find((e) => e.id === u.primaryEmailAddressId) ?? u.emailAddresses[0];
  if (!primary || primary.verification?.status !== "verified") return null;
  const email = primary.emailAddress.toLowerCase();
  const name = [u.firstName, u.lastName].filter(Boolean).join(" ") || null;

  let rows = await sql<Viewer[]>`
    select u.id, u.email, u.name, u.role, u.org_id as "orgId", o.name as "orgName", o.plan
    from users u join organizations o on o.id = u.org_id
    where (u.clerk_user_id = ${u.id} or u.email = ${email}) and not u.disabled limit 1`;
  if (rows.length) {
    await sql`update users set clerk_user_id = ${u.id}, last_seen_at = now() where id = ${rows[0].id}`;
    return rows[0];
  }
  const domain = email.split("@")[1];
  // An entry is a whole domain or one exact address; the address wins (D32, B13).
  const allowed = await sql<{ org_id: string; role: Role }[]>`
    select org_id, role from allowed_domains where domain in (${email}, ${domain})
    order by (domain = ${email}) desc limit 1`;
  if (!allowed.length) return null;
  await sql`
    insert into users (clerk_user_id, email, name, role, org_id)
    values (${u.id}, ${email}, ${name}, ${allowed[0].role}, ${allowed[0].org_id})
    on conflict (email) do nothing`;
  rows = await sql<Viewer[]>`
    select u.id, u.email, u.name, u.role, u.org_id as "orgId", o.name as "orgName", o.plan
    from users u join organizations o on o.id = u.org_id where u.email = ${email} and not u.disabled`;
  return rows[0] ?? null;
});

/** Pages: any allowed user. */
export async function requireViewer(): Promise<Viewer> {
  const v = await getViewer();
  if (!v) redirect("/no-access");
  return v;
}

/** Pages: team only. Client users get a real 403 (src/app/forbidden.tsx). */
export async function requireTeam(): Promise<Viewer> {
  const v = await requireViewer();
  if (v.role !== "team") forbidden();
  return v;
}

/** Route handlers: returns a Response to send when access is denied. */
export async function apiViewer(teamOnly = false): Promise<{ viewer: Viewer } | { deny: Response }> {
  const v = await getViewer();
  if (!v) return { deny: Response.json({ error: "Not signed in or no access" }, { status: 401 }) };
  if (teamOnly && v.role !== "team") return { deny: Response.json({ error: "Forbidden" }, { status: 403 }) };
  return { viewer: v };
}
