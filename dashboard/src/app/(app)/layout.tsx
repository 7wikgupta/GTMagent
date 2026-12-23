import Link from "next/link";
import { UserButton } from "@clerk/nextjs";
import { requireViewer } from "@/lib/auth";
import { creditState } from "@/lib/ops";
import { ClientCreditNotice, TeamCreditBanner } from "@/components/credit-banners";

export const dynamic = "force-dynamic";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const viewer = await requireViewer();
  const credits = await creditState();
  const team = viewer.role === "team";
  const nav = [
    { href: "/companies", label: "Companies" },
    { href: "/drafts", label: "Drafts to review" },
    { href: "/runs", label: "Run history" },
    ...(team
      ? [
          { href: "/internal/credits", label: "Runs & credits" },
          { href: "/internal/comparison", label: "Fetcher comparison" },
          { href: "/internal/traces", label: "Draft traces" },
          { href: "/internal/lessons", label: "Lessons" },
          { href: "/internal/retrieval", label: "Retrieval" },
          { href: "/internal/run-now", label: "Run now" },
          { href: "/internal/orgs", label: "Organizations" },
        ]
      : []),
  ];
  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-7xl items-center gap-6 px-6 py-3">
          <Link href="/companies" className="flex items-center gap-2 font-semibold text-brand">
            <span className="inline-block h-6 w-6 rounded-md bg-brand" aria-hidden />
            Lead Discovery
          </Link>
          <nav className="flex flex-1 flex-wrap gap-1 text-sm">
            {nav.map((n) => (
              <Link key={n.href} href={n.href} className="rounded-md px-2.5 py-1.5 text-muted hover:bg-brand-soft hover:text-ink">
                {n.label}
              </Link>
            ))}
          </nav>
          <span className="hidden text-xs text-muted sm:block">
            {viewer.orgName} · {team ? "Team" : "Client"}
          </span>
          <UserButton />
        </div>
      </header>
      {team ? <TeamCreditBanner c={credits} /> : <ClientCreditNotice c={credits} />}
      <main className="mx-auto max-w-7xl px-6 py-6">{children}</main>
    </div>
  );
}
