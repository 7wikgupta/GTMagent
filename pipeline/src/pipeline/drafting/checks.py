"""Turns Gemini's answer into the finished email and checks every line. Nothing is saved unless all pass."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..config import DraftingCfg
from ..extract.guard import normalize
from ..research.facts import SENSITIVE
from .angle import Decision, Source
from .pitch import Pitch

ORDER = ["opener", "bridge", "value", "proof", "ask", "opt_out"]
FRAMEWORK = re.compile(r"\b(soc ?[123]|iso ?\d{4,5}|gdpr|hipaa|pci(?: dss)?|fedramp|nist|ccpa|dora|hitrust)\b", re.I)
NUMBER = re.compile(r"\d[\d,.]*")


@dataclass
class Sentence:
    text: str
    role: str
    sources: list[dict[str, Any]]
    why: str


@dataclass
class Email:
    subject: str
    sentences: list[Sentence]
    greeting: str
    sign_off: str
    unknown_refs: list[str] = field(default_factory=list)

    def by_role(self, role: str) -> list[Sentence]:
        return [s for s in self.sentences if s.role == role]

    @property
    def body(self) -> str:
        def para(*roles: str) -> str:
            return " ".join(s.text for r in roles for s in self.by_role(r))
        parts = [self.greeting, para("opener", "bridge"), para("value", "proof"), para("ask"), self.sign_off,
                 para("opt_out")]
        return "\n\n".join(p for p in parts if p)

    @property
    def words(self) -> int:
        return len(self.body.split())


def assemble(data: dict[str, Any], pitch: Pitch, d: Decision, first_name: str) -> Email:
    facts = {s.ref: s for s in d.facts}
    vp, proof = pitch.value_point(d.angle), pitch.proof
    unknown: list[str] = []
    out: list[Sentence] = []
    for row in data.get("sentences") or []:
        sources = []
        for ref in dict.fromkeys(str(r).strip("[] ") for r in row.get("sources") or []):
            if ref in facts:
                sources.append(facts[ref].snapshot())
            elif ref == vp.id:
                sources.append({"type": "value_point", "id": vp.id, "text": vp.point.strip()})
            elif proof and ref == proof[0]:
                sources.append({"type": "proof_point", "id": proof[0], "text": proof[1].claim})
            else:
                unknown.append(ref)
        if row.get("role") == "value":
            sources.append({"type": "pitch", "id": "what_sprinto_does", "text": pitch.what_sprinto_does.strip()})
            sources.append({"type": "stage_framing", "id": d.stage, "text": pitch.stage_framing[d.stage].emphasis})
            if d.contact_level:
                sources.append({"type": "contact_framing", "id": d.contact_level,
                                "text": pitch.contact_framing[d.contact_level]})
        out.append(Sentence(" ".join((row.get("text") or "").split()), row.get("role") or "", sources,
                            (row.get("why") or "").strip()[:300]))
    ask = pitch.ask(d.signal_id, d.stage)
    if ask == pitch.stage_framing[d.stage].ask:
        src, why = {"type": "stage_framing", "id": d.stage}, f"the set question for {d.stage.replace('_', ' ')}"
    else:
        src, why = {"type": "template", "id": f"{d.signal_id}.ask"}, "the set question for this signal"
    out.append(Sentence(ask, "ask", [{**src, "text": ask}], why))
    opt = pitch.opt_out_line.strip()
    out.append(Sentence(opt, "opt_out", [{"type": "template", "id": "opt_out_line", "text": opt}],
                        "fixed line in every email"))
    return Email(" ".join((data.get("subject") or "").split()), out, f"Hi {first_name},",
                 pitch.sender_name_and_title.strip(), unknown)


def _facts(s: Sentence) -> list[dict[str, Any]]:
    return [x for x in s.sources if x["type"] in ("research_fact", "evidence")]


def _numbers(text: str) -> set[str]:
    return {n.strip(".,").replace(",", "") for n in NUMBER.findall(text)}


def run_checks(e: Email, pitch: Pitch, d: Decision, cfg: DraftingCfg, first_name: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(cid: str, label: str, problem: str | None) -> None:
        out.append({"id": cid, "label": label, "ok": problem is None, "problem": problem})

    roles = [s.role for s in e.sentences]
    want = ["opener", "bridge", "value"]
    good = (roles == sorted(roles, key=lambda r: ORDER.index(r) if r in ORDER else 99)
            and all(roles.count(r) == 1 for r in [*want, "ask", "opt_out"]) and roles.count("proof") <= 1
            and all(s.text for s in e.sentences) and bool(e.subject))
    add("structure", "Subject, then opener, bridge, value, proof, ask, opt-out", None if good else
        f"wrong or missing parts: {', '.join(roles)}")
    add("sources_exist", "Every source exists", f"unknown sources: {', '.join(e.unknown_refs)}" if e.unknown_refs
        else None)

    missing = [s.role for s in e.sentences if s.role in ("opener", "bridge") and not _facts(s)]
    missing += [s.role for s in e.by_role("value") if not any(x["type"] == "value_point" for x in s.sources)]
    missing += [s.role for s in e.by_role("proof") if not any(x["type"] == "proof_point" for x in s.sources)]
    add("sourced", "Every factual line has a source", f"no source for: {', '.join(missing)}" if missing else None)

    unsupported = []
    for s in e.sentences:
        src = normalize(" ".join(f"{x.get('text')} {x.get('quote') or ''} {x.get('date') or ''}" for x in s.sources))
        extra = _numbers(s.text) - _numbers(src)
        if s.role in ("value", "proof"):
            flat = src.replace(" ", "")
            extra |= {m for m in FRAMEWORK.findall(s.text) if m.lower().replace(" ", "") not in flat}
        if extra:
            unsupported.append(f"{s.role}: {', '.join(sorted(extra))}")
    all_src = normalize(" ".join(f"{x.get('text')} {x.get('quote') or ''} {x.get('date') or ''}"
                                 for s in e.sentences for x in s.sources))
    if _numbers(e.subject) - _numbers(all_src):
        unsupported.append("subject")
    add("figures", "Numbers and frameworks appear in their sources",
        f"not in the cited source: {'; '.join(unsupported)}" if unsupported else None)

    opener, bridge = e.by_role("opener"), e.by_role("bridge")
    pool = {s.id for s in d.opener_pool}
    ids = [x["id"] for s in opener for x in _facts(s)]
    add("opener", "The opener responds to one fact, the best kind available",
        None if len(ids) == 1 and ids[0] in pool else "the opener must cite exactly one of the facts listed for it")

    used = {x["id"]: x for s in e.sentences for x in _facts(s)}
    personal = [x for x in used.values() if x.get("about") == "person_professional"]
    limit = 1 if personal else cfg.max_company_facts
    company = len(used) - len(personal)
    add("fact_limits", f"At most 1 personal fact and {cfg.max_company_facts} company facts",
        f"{len(personal)} personal and {company} company facts used" if len(personal) > 1 or company > limit else None)
    leak = any(SENSITIVE.search(s.text) for s in [*opener, *bridge] if any(
        x.get("about") == "person_professional" for x in s.sources))
    add("person", "Nothing private about the contact", "touches a sensitive topic" if leak else None)

    text = normalize(f"{e.subject}\n{e.body}")
    banned = [b for b in pitch.banned_phrases if normalize(b) in text]
    add("banned", "No banned phrases", f"banned: {', '.join(banned)}" if banned else None)
    claim = pitch.proof[1].claim if pitch.proof else None
    bad_proof = any(claim is None or normalize(claim) not in normalize(s.text) for s in e.by_role("proof"))
    leaked = any(not p.usable and normalize(p.claim) in text for p in pitch.proof_points)
    add("proof", "Only a confirmed proof point, word for word",
        "proof point is unconfirmed or reworded" if bad_proof or leaked else None)
    add("length", f"Under {cfg.max_words} words", f"{e.words} words" if e.words >= cfg.max_words else None)

    written = " ".join([e.subject, *(s.text for s in e.sentences if s.role in ("opener", "bridge", "value", "proof"))])
    style = [w for w, rx in (("exclamation mark", r"!"), ("link or address", r"https?://|www\.|\S@\S"),
                             ("question", r"\?"), ("greeting", r"^(hi|hey|hello|dear)\b")) if re.search(rx, written, re.I)]
    add("style", "No links, extra questions or exclamation marks", f"contains: {', '.join(style)}" if style else None)
    add("name", "Greets the right person", None if first_name and e.greeting == f"Hi {first_name},"
        else "wrong or missing first name")
    exact = (e.sentences[-1].text == pitch.opt_out_line.strip() and
             [s.text for s in e.by_role("ask")] == [pitch.ask(d.signal_id, d.stage)])
    add("fixed_lines", "Ask and opt-out match the pitch file exactly", None if exact else "a fixed line was changed")
    return out


def verify_prompt(e: Email) -> str:
    """Asks for a second opinion on wording, which code can't judge."""
    rows = [("subject", e.subject, [x for s in e.sentences for x in s.sources])]
    rows += [(s.role, s.text, s.sources) for s in e.sentences if s.role not in ("ask", "opt_out")]
    out = []
    for i, (role, text, sources) in enumerate(rows):
        src = "\n".join(f"   - {x.get('text')}{' | quote: ' + x['quote'] if x.get('quote') else ''}"
                        f"{' | date: ' + x['date'] if x.get('date') else ''}"
                        for x in sources if x["type"] != "contact_framing")
        out.append(f"{i}. ({role}) {text}\n   Sources:\n{src}")
    return "\n\n".join(out)


def verify_result(e: Email, data: dict[str, Any]) -> dict[str, Any]:
    n = 1 + sum(s.role not in ("ask", "opt_out") for s in e.sentences)
    lines = {r.get("line"): r for r in data.get("lines") or []}
    bad = [f"line {i}: {(lines.get(i) or {}).get('problem') or 'not checked'}" for i in range(n)
           if not (lines.get(i) or {}).get("supported")]
    return {"id": "claims", "label": "Every claim is supported by its source (second Gemini check)", "ok": not bad,
            "problem": "; ".join(bad) or None}


def personalisation(e: Email) -> tuple[str, dict[str, Any]]:
    s = e.by_role("opener")[0]
    f = _facts(s)[0]
    kind = ("person" if f.get("about") == "person_professional" else
            "company" if f["type"] == "research_fact" else "evidence_only")
    return kind, {"research_fact_id": f["id"] if f["type"] == "research_fact" else None,
                  "evidence_id": f["id"] if f["type"] == "evidence" else None, "why": s.why}


__all__ = ["Email", "Sentence", "Source", "assemble", "run_checks", "verify_prompt", "verify_result", "personalisation"]
