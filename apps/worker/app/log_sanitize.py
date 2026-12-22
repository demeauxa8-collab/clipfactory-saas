from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

import structlog

EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
# An error can quote the request it comes from, with its key.
_KEY_RE = re.compile(
    r"\bsk-(?=[\w-]*\d)[\w-]{16,}|\bAIza[\w-]{30,}|\bBearer (?=\S*\d)[\w.~+/=-]{16,}"
)


def _hash_email(value: str) -> str:
    digest = hashlib.sha256(value.lower().encode("utf-8")).hexdigest()[:16]
    return f"email_sha256:{digest}"


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        value = _KEY_RE.sub("[key]", value)
        return EMAIL_RE.sub(lambda match: _hash_email(match.group(0)), value)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub(item) for item in value)
    return value


def scrub_private_values(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    return {key: _scrub(value) for key, value in event_dict.items()}


def configure_logging(level: str) -> None:
    """Same JSON logs, without e-mail addresses nor keys, for every worker process."""
    logging.basicConfig(level=level.upper())
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            scrub_private_values,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level.upper())),
    )
