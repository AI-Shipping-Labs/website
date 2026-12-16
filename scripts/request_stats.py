"""Pipe time-bounded production Gunicorn logs to uv run python scripts/request_stats.py.

Only aggregate the final server-generated fields. Timings are milliseconds and
overlap (e.g. database cache reads are also SQL). Queue is outside duration.
"""

import json
import math
import re
import sys
from collections import Counter, defaultdict
from statistics import mean

_SUFFIX = re.compile(
    r' status=(\d{3}) duration_ms=(\d+) auth=(user|anon|-) authenticated=[01-] '
    r'route="([\w.:-]+)" queue_ms=(-|\d+) app_ms=(\d+) cpu_ms=(\d+) '
    r'db_n=(\d+) db_ms=(\d+) cache_n=(\d+) cache_ms=(\d+) render_ms=(\d+) render_n=(\d+)$'
)
_FIELDS = ("duration_ms", "queue_ms", "app_ms", "cpu_ms", "db_n", "db_ms", "cache_n", "cache_ms", "render_ms", "render_n")
_AUTH = {"user": "signed", "anon": "anon", "-": "unknown"}


def _parse(line):
    match = _SUFFIX.search(line.rstrip())
    if not match:
        return None
    status, duration, auth, route, *values = match.groups()
    row = {}
    for key, value in zip(_FIELDS, [duration, *values], strict=True):
        if value != "-":
            row[key] = int(value)
    return int(status), _AUTH[auth], route, row


def _summary(rows):
    result = {"n": len(rows)}
    for field in _FIELDS:
        values = []
        for row in rows:
            if field in row:
                values.append(row[field])
        if not values:
            continue
        values.sort()
        result[field] = [values[(len(values) - 1) // 2], values[math.ceil(0.95 * len(values)) - 1]]
        if field == "db_n":
            result["sql_per_request"] = round(mean(values), 2)
        if field == "queue_ms":
            result["queue_n"] = len(values)
    return result


def _slowest(groups):
    summaries = []
    for key, rows in groups.items():
        summaries.append({"endpoint": key, **_summary(rows)})
    summaries.sort(key=lambda item: item["duration_ms"][1], reverse=True)
    return summaries[:10]


def report(lines):
    statuses = Counter()
    cohorts = defaultdict(list)
    routes = defaultdict(list)
    rejected = Counter()
    for line in lines:
        parsed = _parse(line)
        if not parsed:
            continue
        status, auth, route, row = parsed
        statuses[status] += 1
        if status >= 400:
            rejected[(status, route)] += 1
        if status != 200 or route == "-":
            continue
        routes[auth + " " + route].append(row)
        cohorts[auth].append(row)
        if route.split(":")[-1] == "api_unread_count":
            cohorts[auth + "_poll"].append(row)
        if row["render_n"] > 0:
            cohorts[auth + "_rendered"].append(row)
    return {
        "status": dict(statuses),
        "http_200_p50_p95": {key: _summary(rows) for key, rows in cohorts.items()},
        "slowest_http_200": _slowest(routes),
        "errors": [[code, route, n] for (code, route), n in rejected.most_common(10)],
    }


if __name__ == "__main__":
    print(json.dumps(report(sys.stdin), indent=2))
