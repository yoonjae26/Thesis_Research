import logging
import re

_SECRET = re.compile(r"(Bearer\s+|api[_-]?key=|token=)[^\s&\"']+", re.I)


class RedactSecrets(logging.Filter):
    """Never let a key or token reach the log (spec §13)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _SECRET.sub(r"\1***", str(record.msg))
        return True


def setup_logging(level: str = "INFO") -> None:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    h.addFilter(RedactSecrets())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
