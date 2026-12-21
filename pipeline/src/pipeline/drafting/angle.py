"""Picks the angle, framing and facts for one email. Pure code: same inputs, same answer."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .pitch import Pitch


@dataclass
class Source:
    """One fact an email may use. `ref` is the short id Gemini sees (R1, E2)."""
    type: str                     # research_fact | evidence
    id: str
    text: str
    quote: str | None = None
    url: str | None = None
    date: str | None = None
    about: str = "company"
    signals: list[str] = field(default_factory=list)
    relevance: int = 0
    field_name: str | None = None
    value: Any = None
    ref: str = ""

    @property
    def personal(self) -> bool:
        return self.about == "person_professional"

    def snapshot(self) -> dict[str, Any]:
        return {"type": self.type, "id": self.id, "text": self.text, "quote": self.quote, "url": self.url,
                "date": self.date, "about": self.about}


def evidence_text(f: str, v: Any) -> str | None:
    if v in (None, "", []) or v is False:
        return None
    many = ", ".join(map(str, v)) if isinstance(v, list) else str(v)
    return {
        "buyer": f"Sells to {many}",
        "funding_stage": f"Funding stage: {many.replace('_', ' ').title()}",
        "open_roles_count": f"{many} open roles listed",
        "headcount": f"About {many} employees",
        "enterprise_tier": "Offers an Enterprise plan",
        "enterprise_customers": f"Names these customers: {many}",
    }.get(f)


def evidence_sources(rows: list[dict]) -> list[Source]:
    """Phase 1 evidence with a quote and link. Absences ("no certification found") are never used:
    telling someone what they lack is a guess, not a fact."""
    out = []
    for r in rows:
        text = evidence_text(r["field"], r["value"])
        if text and r["provenance"] != "absence" and r["quote"] and r["source_url"]:
            out.append(Source("evidence", str(r["id"]), text, r["quote"], r["source_url"],
                              field_name=r["field"], value=r["value"]))
    return out


def research_sources(rows: list[dict]) -> list[Source]:
    out = []
    for r in rows:
        allowed = r["about"] == "company" or (r["authored_by_person"] and not r["sensitive_topic"])
        if r["kept"] and allowed and r["source_url"] and r["text"]:
            out.append(Source("research_fact", str(r["id"]), r["text"], r["quote"], r["source_url"],
                              str(r["published_at"]) if r["published_at"] else None, r["about"],
                              list(r["signals"] or []), r["relevance"]))
    return out


def _evidence_triggers(signal_id: str, evidence: list[Source]) -> list[Source]:
    if signal_id == "enterprise_push":
        return [e for e in evidence if e.field_name == "enterprise_tier" and e.value is True]
    if signal_id == "ai_product":
        return [e for e in evidence if e.field_name == "buyer"
                and re.search(r"\b(AI|artificial intelligence)\b", f"{e.text} {e.quote}")]
    return []


def contact_level(tier: str | None, position: str | None) -> str | None:
    t = (tier or "").lower()
    if "compliance" in t or "security" in t:
        return "compliance_lead" if re.search(r"complian|\bGRC\b|\bCCO\b|audit|privacy", position or "", re.I) \
            else "security_lead"
    return t if t in ("cto", "ceo") else None


def label(signal_id: str) -> str:
    words = signal_id.replace("_", " ").replace("ai ", "AI ")
    return words[0].upper() + words[1:]


@dataclass
class Decision:
    signals: list[dict[str, Any]]
    signal_id: str | None
    angle: str
    why: str
    stage: str
    contact_level: str | None
    facts: list[Source]           # what Gemini may use, best first

    @property
    def opener_pool(self) -> list[Source]:
        """Which facts the first line may respond to: the contact's own words, else company news, else evidence."""
        for test in (lambda s: s.personal, lambda s: s.type == "research_fact", lambda s: True):
            hit = [s for s in self.facts if test(s)]
            if hit:
                return hit
        return []

    def trace(self) -> dict[str, Any]:
        return {"signals": self.signals, "signal_id": self.signal_id, "angle": self.angle, "why": self.why,
                "stage": self.stage, "contact_level": self.contact_level,
                "facts_offered": [{"ref": s.ref, "type": s.type, "id": s.id} for s in self.facts]}


def decide(pitch: Pitch, evidence: list[Source], research: list[Source], *, stage: str | None,
           tier: str | None, position: str | None, max_facts: int = 8) -> Decision:
    # At most one fact about the person goes any further, so nothing unused about them is kept in a prompt.
    personal = sorted((r for r in research if r.personal), key=lambda s: (s.relevance, s.date or ""), reverse=True)
    pool = personal[:1] + [r for r in research if not r.personal]

    checked, winner, winner_ids = [], None, set()
    for sig in sorted(pitch.signals, key=lambda s: s.priority):
        hits = _evidence_triggers(sig.id, evidence) + [r for r in pool if sig.id in r.signals]
        checked.append({"id": sig.id, "priority": sig.priority, "angle": sig.angle, "matched": bool(hits),
                        "detected_when": sig.detected_when, "won": bool(hits) and winner is None,
                        "triggers": [h.snapshot() for h in hits]})
        if hits and winner is None:
            winner, winner_ids = sig, {h.id for h in hits}
    others = [c["id"] for c in checked if c["matched"] and not c["won"]]
    if winner:
        why = f"{label(winner.id)} is the highest-priority signal found (priority {winner.priority})"
        why += f"; {', '.join(map(label, others))} also matched" if others else ""
    else:
        why = "No signal found, so the fallback angle is used"

    def order(s: Source):
        return (not s.personal, s.id not in winner_ids, s.type != "research_fact", -s.relevance,
                -(date.fromisoformat(s.date).toordinal() if s.date else 0))
    facts = sorted([*pool, *evidence], key=order)[:max_facts]
    n = {"research_fact": 0, "evidence": 0}
    for s in facts:
        n[s.type] += 1
        s.ref = f"{'R' if s.type == 'research_fact' else 'E'}{n[s.type]}"
    return Decision(checked, winner.id if winner else None, winner.angle if winner else pitch.fallback_angle, why,
                    stage if stage in pitch.stage_framing else "unknown_stage", contact_level(tier, position), facts)
