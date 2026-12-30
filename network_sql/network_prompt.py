"""Describe one monitoring snapshot to the model: its limits, join keys and query patterns.

Only schema, metric meaning and authored examples belong here. Records never do.
"""
import re

from network_sql.dates import utc_day_bounds

ANY = frozenset()
QUALITY = frozenset({"network_metrics"})
ALERTS = frozenset({"alert_occurrences", "alert_definitions", "snapshot_context"})

# Each entry applies when the snapshot contains every table it needs.
RULES = [
    (ANY, "Samples, readings and CPU or memory records are rows of device_metrics. CPU and memory are percentages. "
          "A sample is not an incident or an outage. Missing history is not downtime. "
          "No outage durations or SLA availability can be derived from sparse measurements."),
    (QUALITY, "Network-quality records are rows of network_metrics. Response times (response_ms) are recorded averages "
              "in milliseconds; packet loss is a percentage, not a count. "
              "Null response time means unavailable, not zero latency."),
    (ALERTS, "Each row of alert_occurrences is one alert trigger. Occurrences count triggers, not notifications. "
             "Include open and cleared alerts unless the question limits them. "
             "Acknowledgment is not clearance, and clearance does not prove outage recovery. "
             "Open means cleared_at IS NULL as of snapshot_context.snapshot_at; never use the system clock. "
             "Compute ages of open alerts against that explicit snapshot timestamp, and use snapshot_context for nothing else. "
             "Correlation is not root cause."),
]

UNRECORDED = [
    (QUALITY, "response time, latency and packet loss"),
    (ALERTS, "alerts"),
    (None, "interface or port details, traffic, bandwidth and errors"),
    (None, "outages, downtime, reboots, availability and SLA figures"),
    (None, "root causes"),
    (None, "people, users and delivered notifications"),
    (None, "firmware, configuration, serial numbers and other hardware details"),
]

# Authored for this prompt. Tests run each query and reject any copied evaluation case.
EXAMPLES = [
    (ANY, "What was each site's average memory on November 2, 2026 UTC? Highest first.",
     "SELECT s.name, ROUND(AVG(m.memory_pct), 2) AS average_memory FROM device_metrics m "
     "JOIN devices d ON m.device_id = d.id JOIN sites s ON d.site_id = s.id "
     "WHERE m.collected_at >= '2026-11-02 00:00:00' AND m.collected_at < '2026-11-03 00:00:00' "
     "GROUP BY s.id, s.name ORDER BY average_memory DESC, s.name"),
    (ANY, "Which uplink ports are close to capacity?", "UNSUPPORTED"),
    (ANY, "What was the lowest CPU reading on each UTC date?",
     "SELECT date(collected_at) AS utc_date, MIN(cpu_pct) FROM device_metrics GROUP BY utc_date ORDER BY utc_date"),
    (ANY, "Which devices have no memory reading above 99%?",
     "SELECT d.hostname FROM devices d WHERE NOT EXISTS "
     "(SELECT 1 FROM device_metrics m WHERE m.device_id = d.id AND m.memory_pct > 99) ORDER BY d.hostname"),
    (QUALITY, "What is the average known response time for each device type?",
     "SELECT d.device_type, ROUND(AVG(m.response_ms), 2) FROM network_metrics m "
     "JOIN devices d ON m.device_id = d.id GROUP BY d.device_type ORDER BY d.device_type"),
    (ALERTS, "How many minutes did each cleared alert stay open? Return occurrence ID, hostname and minutes, longest first.",
     "SELECT a.id, d.hostname, ROUND((unixepoch(a.cleared_at) - unixepoch(a.triggered_at)) / 60.0, 2) AS minutes "
     "FROM alert_occurrences a JOIN devices d ON a.device_id = d.id "
     "WHERE a.cleared_at IS NOT NULL ORDER BY minutes DESC, a.id"),
    (ALERTS, "How many alerts are open at each severity?",
     "SELECT r.severity, COUNT(*) FROM alert_occurrences a JOIN alert_definitions r ON a.alert_id = r.id "
     "WHERE a.cleared_at IS NULL GROUP BY r.severity ORDER BY r.severity"),
    (ANY, "Which technician last serviced the core router?", "UNSUPPORTED"),
]


def examples(tables):
    return [(question, sql) for needs, question, sql in EXAMPLES if needs <= set(tables)]


def day_note(question):
    """State exact day bounds next to the question, where a reviewer can check them too."""
    return "".join(f"\nThe UTC day {day} starts at '{start}' and ends before '{end}'."
                   for day, start, end in utc_day_bounds(question))


def _joins(db, tables):
    return [f"{table}.{column} = {target}.{key}" for table in sorted(tables)
            for _, _, target, column, key, *_ in db.execute("SELECT * FROM pragma_foreign_key_list(?)", (table,))
            if target in tables]


def _system_prompt(db, tables, schema, metric_note):
    rules = " ".join(text for needs, text in RULES if needs <= tables)
    absent = "; ".join(topic for needs, topic in UNRECORDED if needs is None or not needs <= tables)
    joins = "\n".join(_joins(db, tables))
    schema = re.sub(r"\s+", " ", schema).replace("; ", ";\n")
    return (
        "Translate the user's network monitoring question into SQLite SQL. "
        "Return exactly one SELECT query (WITH is allowed), without Markdown or explanation. "
        "Never modify data. Use only the schema below. Do not invent tables or columns. "
        "If the question cannot be answered from this schema, return UNSUPPORTED.\n"
        f"Not recorded in this snapshot: {absent}. "
        "Return UNSUPPORTED for these and never substitute a different measurement.\n"
        "Return only the requested columns, in the requested order. "
        "Count rows with COUNT(*); use DISTINCT only when the question asks for different things rather than records. "
        "Timestamps are UTC text in YYYY-MM-DD HH:MM:SS format. Filter by time only when the question gives a date or time. "
        "If a relative date has no reference date, return UNSUPPORTED. "
        "For minutes between timestamps use (unixepoch(later) - unixepoch(earlier)) / 60.0. "
        "LIKE is not available; compare text with = and LOWER(). "
        "hostname and device_type are only in devices; site names are only in sites, reached through devices. "
        "Join with the keys below before using them. "
        "Use deterministic ordering for rankings, including a tie breaker. "
        "Limit lists to 100 rows unless the user requests fewer.\n"
        f"{rules}\n{metric_note}\n\nJoin keys:\n{joins}\n\nSchema:\n{schema}"
    )


def network_messages(db, tables, schema, metric_note, question):
    messages = [{"role": "system", "content": _system_prompt(db, set(tables), schema, metric_note)}]
    for example, sql in examples(tables):
        messages += [{"role": "user", "content": example + day_note(example)}, {"role": "assistant", "content": sql}]
    return [*messages, {"role": "user", "content": question + day_note(question)}]
