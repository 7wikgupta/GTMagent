import Link from "next/link";

export default function Forbidden() {
  return (
    <div className="mx-auto mt-24 max-w-md rounded-xl border border-line bg-white p-8 text-center">
      <p className="text-sm font-semibold text-muted">403</p>
      <h1 className="mt-1 text-lg font-semibold">You don&apos;t have access to this page</h1>
      <Link href="/companies" className="mt-6 inline-block text-sm text-brand underline">
        Back to companies
      </Link>
    </div>
  );
}
