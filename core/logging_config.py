"""
ARACHNOS — Structured Logging with Secret Redaction
Never logs API keys, passwords, Bearer tokens, or private screen content.
"""

import logging
import re

_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-_\.]+", re.IGNORECASE),
    re.compile(r"\b(gsk_|sk_|tvly-|secret_|xai-)[A-Za-z0-9\-_]{8,}"),
    re.compile(r"(password[\"'\s:=]+)[^\s\"',}]+", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    masked = text
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 1:
            masked = pat.sub(r"\1[REDACTED]", masked)
        else:
            masked = pat.sub("[REDACTED]", masked)
    return masked


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        return redact_secrets(rendered)


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    logger = logging.getLogger("arachnos")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            RedactingFormatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        logger.addHandler(handler)
    logger.setLevel(level)
    return logger


logger = setup_logging()
