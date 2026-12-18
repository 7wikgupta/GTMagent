"""Structured JSON logging: one line per event, with run/company/step context."""
from __future__ import annotations

import contextvars
import json
import logging
import sys
import time
from typing import Any

_ctx: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("log_ctx", default={})

SECRET_HINTS = ("key", "token", "password", "secret", "authorization")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + "Z",
            "level": record.levelname.lower(),
            "event": record.getMessage(),
        }
        payload.update(_ctx.get())
        extra = getattr(record, "fields", None)
        if extra:
            payload.update({k: _redact(k, v) for k, v in extra.items()})
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def _redact(k: str, v: Any) -> Any:
    if any(h in k.lower() for h in SECRET_HINTS) and isinstance(v, str):
        return "***"
    return v


def setup(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.handlers.clear()
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    root.addHandler(h)
    root.setLevel(level)
    for noisy in ("httpx", "httpcore", "google_genai", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class Log:
    def __init__(self, name: str = "pipeline"):
        self._l = logging.getLogger(name)

    def _emit(self, level: int, event: str, **fields: Any) -> None:
        self._l.log(level, event, extra={"fields": fields})

    def info(self, event: str, **f: Any) -> None:
        self._emit(logging.INFO, event, **f)

    def warn(self, event: str, **f: Any) -> None:
        self._emit(logging.WARNING, event, **f)

    def error(self, event: str, **f: Any) -> None:
        self._emit(logging.ERROR, event, **f)

    def exception(self, event: str, **f: Any) -> None:
        self._l.exception(event, extra={"fields": f})


log = Log()


class context:
    """with context(company="acme.com", step="qualify"): ..."""

    def __init__(self, **fields: Any):
        self.fields = fields
        self.token: contextvars.Token | None = None

    def __enter__(self) -> "context":
        self.token = _ctx.set({**_ctx.get(), **self.fields})
        return self

    def __exit__(self, *exc: Any) -> None:
        if self.token is not None:
            _ctx.reset(self.token)
