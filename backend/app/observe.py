"""Logging: a ticket number (request ID) on every line, written as JSON (labelled boxes)."""
import contextvars
import json
import logging

# ---------- 1. The badge: the current request's ticket number ----------
request_id = contextvars.ContextVar("request_id", default="-")

# What the current Gemini call is FOR (safety / chat / memory_fold / ...), so costs can be split by purpose.
llm_purpose = contextvars.ContextVar("llm_purpose", default="")


class purpose:
    """with purpose("safety"): every Gemini call inside is logged with purpose="safety"."""

    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        self.token = llm_purpose.set(self.name)

    def __exit__(self, *exc):
        llm_purpose.reset(self.token)


# ---------- 2. The sticker machine ----------
class AddRequestId(logging.Filter):
    """Before each log line is printed, attach the current ticket number to it."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get()
        return True          # True = yes, print this line


# ---------- 3. Labelled boxes ----------
class JsonFormatter(logging.Formatter):
    """Write each log line as JSON instead of a sentence."""

    def format(self, record: logging.LogRecord) -> str:
        data = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "request_id": getattr(record, "request_id", "-"),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        data.update(getattr(record, "fields", {}))      # the named values from event()
        if record.exc_info:                             # an error? include the full traceback
            data["error"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False, default=str)


# ---------- 4. Setting up the boss ----------
def setup_logging(log_file: str = "") -> None:
    handler = logging.StreamHandler()     # print log lines to the terminal
    handler.addFilter(AddRequestId())
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    if log_file:                          # also keep them in a file, one JSON object per line (evals/perf.py reads it)
        from pathlib import Path
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        to_file = logging.FileHandler(log_file, encoding="utf-8")
        to_file.addFilter(AddRequestId())
        to_file.setFormatter(JsonFormatter())
        root.handlers.append(to_file)
    root.setLevel(logging.INFO)
    for noisy in ("httpx", "httpx2"):                    # they log every HTTP call: too chatty
        logging.getLogger(noisy).setLevel(logging.WARNING)
    logging.getLogger("google_genai").setLevel(logging.ERROR)   # warns on every reply about skipped "thinking" parts


# ---------- 5. The helper: one event with named values ----------
def event(log: logging.Logger, name: str, **fields) -> None:
    """event(log, "llm_call", ms=840, model="x") → one JSON line with those boxes."""
    log.info(name, extra={"fields": fields})
