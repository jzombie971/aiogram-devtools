"""Redacts the bot token and configured secret keys from arbitrary payloads.

Redaction is non-mutating: the original structure is never modified.
"""

from __future__ import annotations

from typing import Any

from aiogram_devtools.config import DevToolsConfig

REDACTED = "[REDACTED]"


class Redactor:
    def __init__(self, bot_token: str | None, config: DevToolsConfig) -> None:
        self._token = bot_token or ""
        self._config = config

    def redact(self, payload: Any) -> Any:
        """Return a deep-redacted copy of payload."""
        if isinstance(payload, dict):
            return self._redact_dict(payload)
        if isinstance(payload, list):
            return [self.redact(item) for item in payload]
        if isinstance(payload, str):
            return self._redact_string(payload)
        return payload

    def _redact_dict(self, d: dict) -> dict:
        result: dict = {}
        for key, value in d.items():
            if str(key) in self._config.secret_keys:
                result[key] = REDACTED
            else:
                result[key] = self.redact(value)
        return result

    def _redact_string(self, s: str) -> str:
        if self._config.redact_bot_token and self._token and self._token in s:
            return s.replace(self._token, REDACTED)
        return s
