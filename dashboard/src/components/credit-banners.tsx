import type { CreditState } from "@/lib/ops";
import { fmtDate } from "./ui";
import { CheckBalanceButton } from "./check-balance";

/** Internal view (D16): full detail, on every page. Can't be dismissed while stopped. */
export function TeamCreditBanner({ c }: { c: CreditState }) {
  if (c.state === "out") {
    return (
      <div role="alert" className="border-b border-red-200 bg-red-50">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-6 py-3 text-sm text-red-900">
          <strong>Scraping stopped:</strong>
          <span>
            page-fetch credits ran out{c.stoppedAt ? ` at ${fmtDate(c.stoppedAt, true)}` : ""}. {c.waiting} companies are waiting and
            will be processed on the next run once credits are available. Current balance: {c.balance ?? "unknown"}.
          </span>
          <a className="font-medium underline" href="https://betterfetch.co/pricing" target="_blank" rel="noreferrer">
            Top up credits
          </a>
          <CheckBalanceButton />
        </div>
      </div>
    );
  }
  if (c.state === "low") {
    return (
      <div role="status" className="border-b border-amber-200 bg-amber-50">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-6 py-2.5 text-sm text-amber-900">
          <span>
            <strong>{c.balance}</strong> page credits left, about {c.daysLeft} days of runs.
          </span>
          <a className="underline" href="https://betterfetch.co/pricing" target="_blank" rel="noreferrer">
            Top up
          </a>
          <CheckBalanceButton />
        </div>
      </div>
    );
  }
  return null;
}

/** Client view (D16): neutral wording, no vendor names, no top-up. */
export function ClientCreditNotice({ c }: { c: CreditState }) {
  if (c.state !== "out" && c.waiting === 0) return null;
  return (
    <div role="status" className="border-b border-line bg-white">
      <div className="mx-auto max-w-7xl px-6 py-2.5 text-sm text-muted">
        Daily scraping limit reached. {c.waiting} companies are queued for the next run. Our team has been notified.
      </div>
    </div>
  );
}
