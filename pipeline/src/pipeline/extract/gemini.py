"""Gemini client: structured JSON extraction + grounded search. Model from GEMINI_MODEL."""
from __future__ import annotations

import json
import random
import re
import time
from typing import Any, Protocol

from ..config import GeminiCfg, Question
from ..log import log
from ..models import Fact
from .schemas import page_schema

SYSTEM_EXTRACT = (
    "You extract facts from one company web page for a B2B sales qualification process. "
    "Only report what the page itself states. Never guess or use outside knowledge. "
    "Every non-null value MUST come with `quote`: text copied character-for-character from the page "
    "(5 to 200 characters) that states it. If the page does not state a field, set value to null "
    "(or [] for lists) and quote to null."
)


class GeminiError(Exception):
    pass


class LLM(Protocol):
    def generate_json(self, prompt: str, schema: dict[str, Any], system: str | None = None) -> dict[str, Any]: ...

    def grounded(self, prompt: str) -> tuple[str, list[str]]: ...


class GeminiClient:
    def __init__(self, api_key: str, model: str, cfg: GeminiCfg):
        from google import genai  # imported lazily so tests never need it

        self._genai = genai
        opts = genai.types.HttpOptions(timeout=int(cfg.timeout_s * 1000)) if cfg.timeout_s else None
        self.client = genai.Client(api_key=api_key, http_options=opts) if opts else genai.Client(api_key=api_key)
        self.model = model
        self.cfg = cfg
        self.calls = 0

    def _call(self, fn):
        attempt = 0
        while True:
            attempt += 1
            try:
                self.calls += 1
                return fn()
            except Exception as e:  # google.genai.errors.APIError and network errors
                code = getattr(e, "code", None)
                transient = code in (429, 500, 502, 503, 504) or code is None
                if not transient or attempt > self.cfg.max_retries:
                    raise GeminiError(f"Gemini call failed ({code}): {e}") from e
                delay = min(2 ** attempt + random.random(), 30)
                log.warn("gemini_retry", attempt=attempt, code=code, delay_s=round(delay, 1))
                time.sleep(delay)

    def generate_json(self, prompt: str, schema: dict[str, Any], system: str | None = None) -> dict[str, Any]:
        types = self._genai.types
        cfg = types.GenerateContentConfig(
            temperature=self.cfg.temperature,
            response_mime_type="application/json",
            response_json_schema=schema,
            system_instruction=system,
        )
        resp = self._call(lambda: self.client.models.generate_content(model=self.model, contents=prompt, config=cfg))
        text = resp.text or ""
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise GeminiError(f"Gemini returned invalid JSON: {text[:200]}") from e

    def generate_traced(self, prompt: str, schema: dict[str, Any], *, system: str | None = None,
                        temperature: float | None = None) -> dict[str, Any]:
        """Like generate_json, plus what the draft trace needs: raw text, tokens, time."""
        cfg = self._genai.types.GenerateContentConfig(
            temperature=self.cfg.temperature if temperature is None else temperature,
            response_mime_type="application/json", response_json_schema=schema, system_instruction=system)
        t0 = time.monotonic()
        resp = self._call(lambda: self.client.models.generate_content(model=self.model, contents=prompt, config=cfg))
        raw, um = resp.text or "", resp.usage_metadata
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            raise GeminiError("Gemini returned invalid JSON") from e
        return {"data": data, "raw": raw, "seconds": round(time.monotonic() - t0, 1),
                "tokens_in": getattr(um, "prompt_token_count", None) or 0,
                "tokens_out": getattr(um, "candidates_token_count", None) or 0}

    def embed(self, text: str, *, model: str, dims: int) -> list[float]:
        """One embedding, cut to `dims` numbers and scaled to length 1 so cosine distance is meaningful."""
        cfg = self._genai.types.EmbedContentConfig(output_dimensionality=dims)
        resp = self._call(lambda: self.client.models.embed_content(model=model, contents=text, config=cfg))
        v = list(resp.embeddings[0].values)
        n = sum(x * x for x in v) ** 0.5 or 1.0
        return [x / n for x in v]

    def grounded(self, prompt: str) -> tuple[str, list[str]]:
        """Google Search grounding. Returns (answer text, source URLs)."""
        types = self._genai.types
        cfg = types.GenerateContentConfig(
            temperature=0,
            tools=[types.Tool(google_search=types.GoogleSearch())],
        )
        resp = self._call(lambda: self.client.models.generate_content(model=self.model, contents=prompt, config=cfg))
        sources: list[str] = []
        try:
            gm = resp.candidates[0].grounding_metadata
            for ch in (gm.grounding_chunks or []) if gm else []:
                if ch.web and ch.web.uri:
                    sources.append(ch.web.uri)
        except (AttributeError, IndexError, TypeError):
            pass
        return resp.text or "", sources


class PageExtractor:
    """Turns one page into raw facts for the given questions (guard runs after)."""

    def __init__(self, llm: LLM, cfg: GeminiCfg):
        self.llm = llm
        self.cfg = cfg

    def extract(self, *, company: str, url: str, text: str, footer: str,
                questions: list[Question]) -> list[Fact]:
        if not questions:
            return []
        body = text[: self.cfg.max_page_chars]
        qlines = []
        for q in questions:
            hints = ", ".join(sorted({p.section for p in q.where_it_lives if p.section})) or "anywhere"
            qlines.append(f"[{q.id}] {q.question}: looking for {q.data_that_answers_it} (look in: {hints})")
            for f in q.extract:
                extra = f" one of {f.values}" if f.values else ""
                qlines.append(f"    - {f.name} ({f.type}{extra}): {f.description}")
        prompt = (
            f"Company: {company}\nPage URL: {url}\n\nQuestions and fields to fill:\n" + "\n".join(qlines)
            + "\n\n=== PAGE FOOTER ===\n" + (footer[:5000] or "(none captured)")
            + "\n\n=== PAGE TEXT ===\n" + body
        )
        data = self.llm.generate_json(prompt, page_schema(questions), system=SYSTEM_EXTRACT)
        facts: list[Fact] = []
        for q in questions:
            block = data.get(q.id) or {}
            for f in q.extract:
                cell = block.get(f.name) or {}
                val = _coerce(cell.get("value"), f.type)
                if val in (None, "", []):
                    continue
                facts.append(Fact(q.id, f.name, val, cell.get("quote"), url, "page"))
        return facts


def _coerce(v: Any, ftype: str) -> Any:
    if v is None:
        return None
    if ftype == "integer":
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return int(v)
        m = re.search(r"\d+", str(v))
        return int(m.group()) if m else None
    if ftype == "boolean":
        return v if isinstance(v, bool) else None
    if ftype == "string_list":
        if isinstance(v, str):
            return [v] if v.strip() else []
        return [str(x).strip() for x in v if str(x).strip()]
    return str(v).strip() if isinstance(v, str) else v
