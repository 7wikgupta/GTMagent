"""Stage 3: Find contacts (Hunter). Qualified companies only; never dropped or flagged (D10/D11)."""
from __future__ import annotations

from ..contacts.hunter import HunterError, HunterQuotaExhausted, pick_contact
from ..log import context, log
from .base import RunContext


class EnrichContacts:
    name = "enrich_contacts"

    def run(self, ctx: RunContext) -> None:
        store = ctx.store
        with context(stage=self.name):
            todo = store.companies_needing_contact()
            if not todo:
                log.info("no_companies_need_contacts")
                return
            if ctx.hunter is None:
                log.warn("hunter_not_configured", companies=len(todo))
                for c in todo:
                    store.set_contact_status(str(c["id"]), "pending")
                ctx.contact_pending += len(todo)
                return

            remaining = ctx.hunter_before
            for i, c in enumerate(todo):
                cid, domain = str(c["id"]), c["domain"]
                with context(company=domain):
                    if remaining is not None and remaining < 1:
                        self._pending(ctx, todo[i:], "Hunter quota is 0")
                        break
                    try:
                        emails = ctx.hunter.domain_search(domain, ctx.settings.icp)
                    except HunterQuotaExhausted:
                        self._pending(ctx, todo[i:], "Hunter quota exhausted (429)")
                        break
                    except HunterError as e:
                        ctx.error(self.name, str(e), company=domain)
                        store.set_contact_status(cid, "pending")
                        ctx.contact_pending += 1
                        continue
                    if emails:
                        ctx.hunter_used += 1
                        if remaining is not None:
                            remaining -= 1
                    contact = pick_contact(emails, ctx.settings.icp)
                    if contact:
                        store.save_contact(cid, contact.as_row())
                        log.info("contact_found", match=contact.match_type, tier=contact.matched_tier,
                                 confidence=contact.confidence)
                    else:
                        store.set_contact_status(cid, "not_found")
                        log.info("contact_not_found", emails_returned=len(emails))
            if ctx.hunter:
                try:
                    ctx.hunter_after, detail = ctx.hunter.remaining()
                    store.record_credit_check("hunter", ctx.hunter_after, detail)
                except Exception as e:
                    log.warn("hunter_account_check_failed", error=str(e))

    @staticmethod
    def _pending(ctx: RunContext, comps: list[dict], why: str) -> None:
        log.warn("hunter_stopped", reason=why, pending=len(comps))
        for c in comps:
            ctx.store.set_contact_status(str(c["id"]), "pending")
        ctx.contact_pending += len(comps)
