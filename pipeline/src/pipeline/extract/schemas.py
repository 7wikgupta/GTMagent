"""JSON schemas for Gemini structured output, built from the Evidence Map config."""
from __future__ import annotations

from typing import Any

from ..config import ExtractField, Question

FUNDING_STAGES = ["pre_seed", "seed", "series_a", "series_b", "series_c", "series_d_plus",
                  "ipo", "acquisition", "debt", "unknown"]


def _value_schema(f: ExtractField) -> dict[str, Any]:
    if f.type == "string_list":
        return {"type": "array", "items": {"type": "string"}}
    if f.type == "integer":
        return {"anyOf": [{"type": "integer"}, {"type": "null"}]}
    if f.type == "boolean":
        return {"anyOf": [{"type": "boolean"}, {"type": "null"}]}
    if f.type == "enum":
        return {"anyOf": [{"type": "string", "enum": list(f.values or [])}, {"type": "null"}]}
    return {"anyOf": [{"type": "string"}, {"type": "null"}]}


def page_schema(questions: list[Question]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for q in questions:
        fields = {}
        for f in q.extract:
            fields[f.name] = {
                "type": "object",
                "properties": {
                    "value": _value_schema(f),
                    "quote": {"anyOf": [{"type": "string"}, {"type": "null"}],
                              "description": "Exact text copied from the page that states the value"},
                },
                "required": ["value", "quote"],
            }
        props[q.id] = {"type": "object", "properties": fields, "required": list(fields)}
    return {"type": "object", "properties": props, "required": list(props)}


DISCOVERY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "is_funding_news": {"type": "boolean",
                                        "description": "true only if a single named company announced raising money"},
                    "company_name": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    "funding_stage": {"type": "string", "enum": FUNDING_STAGES},
                    "stage_quote": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    "amount": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    "b2b_software_signal": {"type": "string", "enum": ["yes", "no", "unclear"]},
                },
                "required": ["index", "is_funding_news", "company_name", "funding_stage", "stage_quote",
                             "amount", "b2b_software_signal"],
            },
        }
    },
    "required": ["items"],
}

LINK_PICK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "url": {"anyOf": [{"type": "string"}, {"type": "null"}],
                "description": "The company's own website link from the list, or null"},
    },
    "required": ["url"],
}
