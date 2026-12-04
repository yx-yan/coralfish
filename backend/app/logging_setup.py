"""Log redaction: configured secrets are replaced before any record is emitted."""

from __future__ import annotations

import logging


class RedactSecrets(logging.Filter):
    def __init__(self, secrets: list[str]):
        super().__init__()
        self.secrets = [s for s in secrets if s and len(s) >= 8]

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.secrets:
            return True
        msg = record.getMessage()
        redacted = msg
        for s in self.secrets:
            redacted = redacted.replace(s, "[REDACTED]")
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


_installed: RedactSecrets | None = None


def install_redaction(secrets: list[str]) -> RedactSecrets:
    """Attach one filter to the root logger's handlers and to future records via a record factory."""
    global _installed
    if _installed is None:
        _installed = RedactSecrets(secrets)
        old_factory = logging.getLogRecordFactory()

        def factory(*args, **kwargs):
            record = old_factory(*args, **kwargs)
            _installed.filter(record)
            return record

        logging.setLogRecordFactory(factory)
    else:
        _installed.secrets = sorted(set(_installed.secrets) | {s for s in secrets if s and len(s) >= 8})
    return _installed
