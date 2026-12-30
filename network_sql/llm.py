"""Generate SQL for review, or run it with --execute and enforced restrictions."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, HTTPRedirectHandler, build_opener

from network_sql.dates import resolve_question
from network_sql.metadata import read_metadata, METRIC_NOTES
from network_sql.source import application_schema


def build_messages(db, question, reference_date=None):
    question = resolve_question(question, reference_date)
    schema = application_schema(db)
    metric_note = METRIC_NOTES[read_metadata(db)["metric_kind"]]
    return [
        {"role": "system", "content": (
            "Translate the user's network monitoring question into SQLite SQL. "
            "Return exactly one SELECT query (WITH is allowed), without Markdown or explanation. "
            "Never modify data. Use only the schema below. If the question cannot be answered "
            "from this schema, return UNSUPPORTED. Do not invent tables or columns. "
            "Timestamps are UTC text in YYYY-MM-DD HH:MM:SS format. CPU and memory are "
            "percentages. A sample is not an incident or an outage. Use explicit date ranges; "
            "if a relative date has no reference date, return UNSUPPORTED. "
            "Response times are recorded averages in milliseconds; packet loss is a percentage, not a count. "
            "Null response time means unavailable, not zero latency. Alert occurrences count triggers, not notifications. "
            "Acknowledgment is not clearance, and clearance does not prove outage recovery. "
            "Open means cleared_at IS NULL as of snapshot_context.snapshot_at; never use the system clock. "
            "Compute alert ages against that explicit snapshot timestamp. Missing history is not downtime. "
            "No outage durations or SLA availability can be derived from sparse measurements. Correlation is not root cause. "
            "Use deterministic ordering for rankings, including a tie breaker. "
            "Limit lists to 100 rows unless the user requests fewer.\n" + metric_note + "\n\nSchema:\n" + schema
        )},
        {"role": "user", "content": question},
    ]



class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        # API credentials must stay at the configured endpoint.
        return None


def generate_sql(messages):
    base = os.environ.get("LLM_BASE_URL", "").rstrip("/")
    model = os.environ.get("LLM_MODEL", "").strip()
    key = os.environ.get("LLM_API_KEY", "")
    if not base or not model:
        raise ValueError("Set LLM_BASE_URL and LLM_MODEL in your local .env file.")
    parsed = urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("LLM_BASE_URL must be an HTTP(S) API base URL without credentials, query, or fragment.")
    if key and parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "host.docker.internal"}:
        raise ValueError("Use HTTPS when sending an API key to a remote provider.")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = Request(base + "/chat/completions", headers=headers,
                      data=json.dumps({"model": model, "messages": messages}).encode())
    try:
        with build_opener(NoRedirect).open(request, timeout=90) as response:
            body = response.read(1_000_001)
            if len(body) > 1_000_000:
                raise ValueError("Model response exceeded the 1 MB limit.")
            try:
                payload = json.loads(body)
            except (ValueError, UnicodeError):
                raise ValueError("Model service returned invalid JSON.") from None
    except HTTPError as error:
        # Provider bodies may echo input/configuration; keep errors concise.
        error.close()
        raise ValueError(f"Model service returned HTTP {error.code}. Check URL, model, credentials, and quota.") from None
    except (URLError, TimeoutError):
        raise ValueError("Could not reach the model service within the timeout. Check that it is running and reachable.") from None
    try:
        content = payload["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError
        return content.strip()
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError("Model service returned no text in the expected Chat Completions format.") from None

