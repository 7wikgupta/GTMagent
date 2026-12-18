import { revalidatePath } from "next/cache";
import { requireTeam } from "@/lib/auth";
import { sql } from "@/lib/db";
import { Badge, Button, Card, CardHeader, Td, Th } from "@/components/ui";

async function setPlan(form: FormData) {
  "use server";
  await requireTeam();
  const id = String(form.get("id"));
  const plan = String(form.get("plan"));
  if (!["free", "paid"].includes(plan)) return;
  await sql`update organizations set plan = ${plan} where id = ${id} and kind = 'client'`;
  revalidatePath("/internal/orgs");
}

async function addDomain(form: FormData) {
  "use server";
  await requireTeam();
  const domain = String(form.get("domain") ?? "").trim().toLowerCase().replace(/^@/, "");
  const orgId = String(form.get("org_id"));
  const role = String(form.get("role"));
  if (!/^([^@\s]+@)?[a-z0-9.-]+\.[a-z]{2,}$/.test(domain) || !["client", "team"].includes(role)) return;
  await sql`insert into allowed_domains (domain, org_id, role) values (${domain}, ${orgId}, ${role})
            on conflict (domain) do update set org_id = excluded.org_id, role = excluded.role`;
  revalidatePath("/internal/orgs");
}

async function removeDomain(form: FormData) {
  "use server";
  await requireTeam();
  await sql`delete from allowed_domains where domain = ${String(form.get("domain"))}`;
  revalidatePath("/internal/orgs");
}

export default async function OrgsPage() {
  await requireTeam();
  const [orgs, domains, users] = await Promise.all([
    sql`select * from organizations order by kind, name`,
    sql`select d.*, o.name as org_name from allowed_domains d join organizations o on o.id = d.org_id order by d.domain`,
    sql`select u.email, u.role, u.last_seen_at, o.name as org_name from users u join organizations o on o.id = u.org_id order by u.email`,
  ]);
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader title="Organizations" sub="Plan controls run-history access for client organizations (no payments in Phase 1)." />
        <table className="w-full">
          <thead className="border-b border-line bg-canvas"><tr><Th>Name</Th><Th>Kind</Th><Th>Plan</Th><Th /></tr></thead>
          <tbody className="divide-y divide-line">
            {orgs.map((o) => (
              <tr key={o.id}>
                <Td>{o.name}</Td>
                <Td>{o.kind}</Td>
                <Td><Badge tone={o.plan === "paid" ? "green" : "grey"}>{o.plan}</Badge></Td>
                <Td>
                  {o.kind === "client" ? (
                    <form action={setPlan}>
                      <input type="hidden" name="id" value={o.id} />
                      <input type="hidden" name="plan" value={o.plan === "paid" ? "free" : "paid"} />
                      <Button variant="outline">Switch to {o.plan === "paid" ? "free" : "paid"}</Button>
                    </form>
                  ) : null}
                </Td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card>
        <CardHeader title="Allowed domains and addresses" sub="Anyone signing in with one of these domains or exact addresses gets this role. An exact address overrides its domain." />
        <table className="w-full">
          <thead className="border-b border-line bg-canvas"><tr><Th>Domain</Th><Th>Organization</Th><Th>Role</Th><Th /></tr></thead>
          <tbody className="divide-y divide-line">
            {domains.map((d) => (
              <tr key={d.domain}>
                <Td>{d.domain.includes("@") ? d.domain : `@${d.domain}`}</Td><Td>{d.org_name}</Td><Td>{d.role}</Td>
                <Td>
                  <form action={removeDomain}>
                    <input type="hidden" name="domain" value={d.domain} />
                    <Button variant="ghost">Remove</Button>
                  </form>
                </Td>
              </tr>
            ))}
          </tbody>
        </table>
        <form action={addDomain} className="flex flex-wrap items-center gap-2 border-t border-line p-4 text-sm">
          <input name="domain" placeholder="company.com or name@company.com" className="rounded-md border border-line px-2 py-1.5" required />
          <select name="org_id" className="rounded-md border border-line px-2 py-1.5">
            {orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
          <select name="role" className="rounded-md border border-line px-2 py-1.5">
            <option value="client">client</option>
            <option value="team">team</option>
          </select>
          <Button>Add domain</Button>
        </form>
      </Card>
      <Card>
        <CardHeader title="Users" />
        <table className="w-full">
          <thead className="border-b border-line bg-canvas"><tr><Th>Email</Th><Th>Organization</Th><Th>Role</Th></tr></thead>
          <tbody className="divide-y divide-line">
            {users.map((u) => <tr key={u.email}><Td>{u.email}</Td><Td>{u.org_name}</Td><Td>{u.role}</Td></tr>)}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
