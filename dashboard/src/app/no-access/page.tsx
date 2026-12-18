import { SignOutButton } from "@clerk/nextjs";

export default function NoAccess() {
  return (
    <div className="mx-auto mt-24 max-w-md rounded-xl border border-line bg-white p-8 text-center">
      <h1 className="text-lg font-semibold">No access</h1>
      <p className="mt-2 text-sm text-muted">
        Your email address isn&apos;t set up for this dashboard. Ask your administrator to add your company&apos;s email domain.
      </p>
      <div className="mt-6">
        <SignOutButton>
          <button className="rounded-lg border border-line px-3 py-1.5 text-sm">Sign out</button>
        </SignOutButton>
      </div>
    </div>
  );
}
