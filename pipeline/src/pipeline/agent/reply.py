"""What the agent may say (guardrails). Replies are templates plus FAQ answers copied word for word, so a reply
can't contain a claim that isn't in config/reply_faq.yaml or config/sprinto_pitch.yaml. Code checks every reply
before it is sent; a failed check blocks the send and escalates."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..drafting.pitch import DEFAULT_CONFIG_DIR, Pitch


@dataclass
class Faq:
    entries: dict[str, dict]          # id -> {topics, answer}
    not_covered: str
    status: str

    def answer(self, fid: str, sender: str) -> str:
        return " ".join(self.entries[fid]["answer"].split()).replace("{sender}", sender)

    def menu(self) -> str:
        return "\n".join(f"- {k}: {v['topics']}" for k, v in self.entries.items())


def load_faq(config_dir: Path | None = None) -> Faq:
    raw = yaml.safe_load(((config_dir or DEFAULT_CONFIG_DIR) / "reply_faq.yaml").read_text())
    return Faq({e["id"]: e for e in raw["entries"]}, " ".join(raw["not_covered"].split()), raw.get("status", "draft"))


def _p(s: str) -> str:
    return " ".join(s.split())


@dataclass
class Voice:
    """Everything a reply is built from."""
    pitch: Pitch
    faq: Faq

    @property
    def sender(self) -> str:
        return self.pitch.sender_name_and_title.split(",")[0].strip()

    @property
    def sign_off(self) -> str:
        return _p(self.pitch.sender_name_and_title)

    @property
    def opt_out(self) -> str:
        return _p(self.pitch.opt_out_line)

    def bridge(self, company: str) -> str:
        return f"If it's useful, I'm happy to set up a short call to look at how this would work for {company}."

    def acknowledgement(self, company: str) -> str:
        return f"Understood, thanks for letting me know. I won't email you again, and all the best to the team at {company}."

    def answer(self, *, first_name: str | None, company: str, faq_ids: list[str]) -> str:
        known = [f for f in faq_ids if f in self.faq.entries][:2]
        body = [self.faq.answer(f, self.sign_off) for f in known] or [self.faq.not_covered]
        return self._wrap(first_name, [" ".join(body), self.bridge(company), self.opt_out])

    def decline(self, *, first_name: str | None, company: str) -> str:
        return self._wrap(first_name, [self.acknowledgement(company)])

    # ── Sequence 2 (scheduling). Each returns (body, the code-built lines the claim check may allow). ──
    TZ_LINE = "All times are in IST (India Standard Time)."

    def offer(self, *, first_name: str | None, company: str, slots: list[str], note: str | None = None,
              clarify: bool = False) -> tuple[str, list[str]]:
        lead = ("Happy to find a time. To lock one in, could you pick one of these for a 30-minute call about " + company + "?"
                if clarify else f"Here are a few times for a 30-minute call about {company}:")
        lst = "\n".join(f"- {x}" for x in slots)
        paras = ([note] if note else []) + [lead, lst, "Just reply with the one that suits you. " + self.TZ_LINE, self.opt_out]
        return self._wrap(first_name, paras), [x for x in (note, lead, lst, "Just reply with the one that suits you.", self.TZ_LINE) if x]

    def confirm(self, *, first_name: str | None, company: str, when: str) -> tuple[str, list[str]]:
        line = (f"You're booked for {when}, a 30-minute call with {self.sign_off} about {company}. "
                "A calendar invite is on its way.")
        return self._wrap(first_name, [line]), [line]

    def holding(self, *, first_name: str | None, company: str) -> tuple[str, list[str]]:
        line = (f"Thanks for bearing with me. Rather than keep going back and forth, I'll pick this up personally and "
                f"come back to you with a time that works for {company}.")
        return self._wrap(first_name, [line]), [line]

    def _wrap(self, first_name: str | None, paras: list[str]) -> str:
        hi = f"Hi {first_name}," if first_name else "Hi,"
        return "\n\n".join([hi, *paras, self.sign_off])

    def allowed_segments(self, company: str) -> list[str]:
        return ([self.faq.answer(f, self.sign_off) for f in self.faq.entries] + [self.faq.not_covered, self.bridge(company),
                self.acknowledgement(company), self.opt_out, self.sign_off])


# A price, discount or currency figure (fixed rule 6). "SOC 2", "ISO 27001" and "30-minute" are not prices.
PRICE = re.compile(r"[$€£₹]|\b(usd|inr|eur|gbp|rs\.?|rupees?|dollars?|lakhs?|crores?)\b|\d+\s*(k|%)\b|% off|"
                   r"\bper (month|year|seat|user|employee)\b|/\s?(mo|month|yr|year)\b|\bdiscount|\bfree trial\b|\bcoupon\b", re.I)
HUMAN_CLAIM = re.compile(r"\b(i'?m|i am) (a |an )?(real |actual )?(human|person|not a bot|not an ai)\b", re.I)


def check_reply(body: str, *, company: str, voice: Voice, kind: str, max_words: int,
                extra_allowed: list[str] | None = None) -> list[str]:
    """Every rule a reply must pass. Empty list = OK to send."""
    fails = []
    words = len(body.split())
    if words >= max_words:
        fails.append(f"{words} words (limit is under {max_words})")
    if company.lower() not in body.lower():
        fails.append("the company's name isn't in the reply")
    if PRICE.search(body):
        fails.append(f"price or currency: “{PRICE.search(body).group(0)}”")
    low = body.lower()
    banned = [b for b in voice.pitch.banned_phrases if b.lower() in low]
    if banned:
        fails.append("banned phrase: " + ", ".join(banned))
    if HUMAN_CLAIM.search(body):
        fails.append("claims to be human")
    if kind in ("answer", "offer", "clarify") and voice.opt_out not in body:
        fails.append("the opt-out line is missing")
    rest = body
    for seg in sorted(voice.allowed_segments(company) + (extra_allowed or []), key=len, reverse=True):
        rest = rest.replace(seg, " ")
    rest = re.sub(r"^\s*Hi( [^,\n]{1,40})?,", " ", rest)
    if rest.strip():
        fails.append(f"text that isn't from the pitch or FAQ: “{_p(rest)[:80]}”")
    return fails
