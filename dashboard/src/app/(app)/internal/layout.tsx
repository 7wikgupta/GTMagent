import { requireTeam } from "@/lib/auth";

// Team-only area. Each page also calls requireTeam() itself (layouts don't re-run
// on every client navigation), and every internal API route checks the role.
export default async function InternalLayout({ children }: { children: React.ReactNode }) {
  await requireTeam();
  return <>{children}</>;
}
