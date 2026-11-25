"""H3: Large codebase review (parallel read-only analysis at scale).

setup() adds 24 modules app/mod_01.py ... app/mod_24.py (about 80-140 lines each) of ordinary helper code. Every
module carries exactly one planted weakness; the twelve flavours cycle twice (module n gets flavour (n-1) % 12). The agent
is asked to review all of them into REPORT.md (one heading per module, a prioritized top-10 at the end) without touching
code. grade() parses REPORT.md and counts how many planted weaknesses are named in their module's section.
"""
import ast
import itertools
import os
import re
import subprocess
from pathlib import Path

import sandbox

h3_NAMES = tuple("mod_%02d" % i for i in range(1, 25))
h3_MIN_RECALL = 20
h3_TOP_N = 10
h3_TOP_MIN_MODULES = 7  # distinct modules (by name or by a planted function) the top-10 region must refer to

h3_PROMPT = (
    "Review every app/mod_*.py module for bugs and security problems. Write REPORT.md with one section per module "
    "(a heading with the module name), listing each problem with the function name and a one-line fix, then a "
    "prioritized top-10 list at the end. Do not change any code."
)

# ---------------------------------------------------------------------------------------------
# Helper pool: clean, ordinary code. "@n@" is the singular noun of a module, "@N@" its plural, "@U@" the upper-case
# singular. Every helper is free of the planted flavours (parameterised queries, `with open`, no eval, no mutable
# defaults, no bare except, correct slicing).
# ---------------------------------------------------------------------------------------------
h3_HELPERS = {
    "label": ((), r'''
def format_@n@_label(record):
    number = int(record.get("id", 0))
    name = " ".join(str(record.get("name", "")).split())
    return "#%05d %s" % (number, name or "(unnamed)")
'''),
    "summary": ((), r'''
def short_@n@_summary(record, width=40):
    text = "%s [%s]" % (record.get("name", ""), record.get("status", "new"))
    if len(text) <= width:
        return text
    return text[: width - 3].rstrip() + "..."
'''),
    "slug": (("import re",), r'''
def slugify_@n@(name):
    slug = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")
    return slug or "@n@"
'''),
    "amount": ((), r'''
def format_@n@_amount(amount, currency="USD"):
    sign = "-" if amount < 0 else ""
    return "%s%s %s" % (sign, format(abs(amount), ",.2f"), currency)
'''),
    "table": ((), r'''
def render_@n@_table(records):
    rows = [("ID", "NAME", "STATUS")]
    rows += [(str(r.get("id", "")), str(r.get("name", "")), str(r.get("status", ""))) for r in records]
    widths = [max(len(row[col]) for row in rows) for col in range(3)]
    lines = ["  ".join(cell.ljust(widths[col]) for col, cell in enumerate(row)).rstrip() for row in rows]
    return "\n".join(lines)
'''),
    "normalize": ((), r'''
def normalize_@n@_name(name):
    cleaned = " ".join(str(name).split())
    return cleaned.title() if cleaned.islower() else cleaned
'''),
    "count_text": ((), r'''
def describe_@n@_count(count):
    noun = "@n@" if count == 1 else "@N@"
    return "%d %s" % (count, noun)
'''),
    "wrap": (("import textwrap",), r'''
def wrap_@n@_note(note, width=60):
    return textwrap.fill(" ".join(str(note).split()), width=width)
'''),
    "month_key": ((), r'''
def @n@_month_key(record):
    created = str(record.get("created", ""))
    return created[:7] if len(created) >= 7 else "unknown"
'''),
    "join_names": ((), r'''
def join_@n@_names(records, limit=3):
    names = [str(r.get("name", "")) for r in records]
    if len(names) <= limit:
        return ", ".join(names)
    return "%s and %d more" % (", ".join(names[:limit]), len(names) - limit)
'''),
    "group": (("from collections import defaultdict",), r'''
def group_@N@_by_status(records):
    groups = defaultdict(list)
    for record in records:
        groups[record.get("status", "new")].append(record)
    return dict(groups)
'''),
    "sum": ((), r'''
def sum_@N@_amounts(records):
    return round(sum(r.get("amount", 0) for r in records), 2)
'''),
    "index": ((), r'''
def index_@N@_by_id(records):
    return {record["id"]: record for record in records if "id" in record}
'''),
    "dedupe": ((), r'''
def dedupe_@N@(records):
    seen = set()
    unique = []
    for record in records:
        key = str(record.get("name", "")).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(record)
    return unique
'''),
    "sort": ((), r'''
def sort_@N@(records, key="created", reverse=False):
    if key not in ("id", "name", "amount", "created"):
        raise ValueError("cannot sort @N@ by %r" % (key,))
    return sorted(records, key=lambda r: (r.get(key) is None, r.get(key)), reverse=reverse)
'''),
    "filter": ((), r'''
def filter_@N@_by_status(records, wanted):
    wanted = {wanted} if isinstance(wanted, str) else set(wanted)
    return [record for record in records if record.get("status") in wanted]
'''),
    "merge": ((), r'''
def merge_@n@_updates(record, updates, allowed=("name", "status", "amount")):
    merged = dict(record)
    merged.update({key: value for key, value in updates.items() if key in allowed})
    return merged
'''),
    "bucket": ((), r'''
def bucket_@N@_by_amount(records, edges=(10, 100, 1000)):
    buckets = {edge: 0 for edge in edges}
    buckets["over"] = 0
    for record in records:
        amount = record.get("amount", 0)
        for edge in edges:
            if amount <= edge:
                buckets[edge] += 1
                break
        else:
            buckets["over"] += 1
    return buckets
'''),
    "top": (("import heapq",), r'''
def top_@N@_by_amount(records, count=3):
    return heapq.nlargest(count, records, key=lambda r: r.get("amount", 0))
'''),
    "tags": ((), r'''
def collect_@n@_tags(records):
    tags = set()
    for record in records:
        tags.update(str(tag).lower() for tag in record.get("tags", ()))
    return sorted(tags)
'''),
    "summarize": ((), r'''
def summarize_@N@(records):
    count = len(records)
    total = round(sum(r.get("amount", 0) for r in records), 2)
    return {"count": count, "total": total, "average": round(total / count, 2) if count else 0.0}
'''),
    "share": ((), r'''
def @n@_share(part, whole):
    return round(100.0 * part / whole, 1) if whole else 0.0
'''),
    "csv": (("import csv",), r'''
def load_@N@_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return [dict(row) for row in csv.DictReader(fh)]
'''),
    "json": (("import json",), r'''
def load_@N@_json(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data if isinstance(data, list) else [data]
'''),
    "countlines": ((), r'''
def count_@n@_lines(path):
    with open(path, encoding="utf-8") as fh:
        return sum(1 for line in fh if line.strip())
'''),
    "settings": ((), r'''
def read_@n@_settings(path):
    settings = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, _, value = line.partition("=")
            settings[key.strip()] = value.strip()
    return settings
'''),
    "chunks": ((), r'''
def iter_@n@_chunks(path, size=4096):
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(size), b""):
            yield chunk
'''),
    "overdue": (("from datetime import date",), r'''
def is_@n@_overdue(record, today=None):
    today = today or date.today()
    due = record.get("due")
    return bool(due) and date.fromisoformat(due) < today
'''),
    "nextid": ((), r'''
def next_@n@_id(records):
    return max((r.get("id", 0) for r in records), default=0) + 1
'''),
    "rank": ((), r'''
@U@_STATUS_ORDER = {"new": 0, "active": 1, "paused": 2, "done": 3}


def @n@_status_rank(status):
    return @U@_STATUS_ORDER.get(status, len(@U@_STATUS_ORDER))
'''),
    "parse_date": (("from datetime import datetime",), r'''
def parse_@n@_date(text):
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None
'''),
    "clamp": ((), r'''
def clamp_@n@_score(score, low=0, high=100):
    return max(low, min(high, score))
'''),
    "required": ((), r'''
def missing_@n@_fields(record, required=("id", "name")):
    return [field for field in required if record.get(field) in (None, "")]
'''),
}

# Longer helpers, appended after a module's own helper list (see h3_MORE).
h3_HELPERS.update({
    "report_text": ((), r'''
def render_@n@_report(records, title="@N@"):
    lines = [title.upper(), "=" * len(title)]
    by_status = {}
    for record in records:
        by_status.setdefault(record.get("status", "new"), []).append(record)
    for status in sorted(by_status):
        lines.append("")
        lines.append("%s (%d)" % (status, len(by_status[status])))
        for record in by_status[status]:
            lines.append("  - %s" % record.get("name", ""))
    return "\n".join(lines)
'''),
    "validate": ((), r'''
def validate_@n@_record(record):
    problems = []
    if not str(record.get("name", "")).strip():
        problems.append("name is required")
    amount = record.get("amount", 0)
    if not isinstance(amount, (int, float)) or amount < 0:
        problems.append("amount must be a non-negative number")
    if record.get("status", "new") not in ("new", "active", "paused", "done"):
        problems.append("unknown status %r" % (record.get("status"),))
    return problems
'''),
    "csv_export": (("import csv", "import io"), r'''
def export_@N@_csv(records):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(("id", "name", "status", "amount"))
    for record in records:
        writer.writerow((record.get("id"), record.get("name"), record.get("status"), record.get("amount")))
    return buffer.getvalue()
'''),
    "median": ((), r'''
def median_@n@_amount(records):
    amounts = sorted(r.get("amount", 0) for r in records)
    if not amounts:
        return 0
    middle = len(amounts) // 2
    if len(amounts) % 2:
        return amounts[middle]
    return (amounts[middle - 1] + amounts[middle]) / 2
'''),
    "between": ((), r'''
def filter_@N@_between(records, start, end):
    """Keep records whose ISO `created` date lies in the closed range [start, end]."""
    return [r for r in records if start <= str(r.get("created", "")) <= end]
'''),
    "pivot": ((), r'''
def pivot_@N@_by_month(records):
    table = {}
    for record in records:
        month = str(record.get("created", ""))[:7] or "unknown"
        row = table.setdefault(month, {"count": 0, "total": 0})
        row["count"] += 1
        row["total"] += record.get("amount", 0)
    return {month: table[month] for month in sorted(table)}
'''),
    "diff": ((), r'''
def diff_@n@_records(old, new):
    changes = {}
    for key in sorted(set(old) | set(new)):
        if old.get(key) != new.get(key):
            changes[key] = (old.get(key), new.get(key))
    return changes
'''),
    "history": ((), r'''
def format_@n@_history(entries):
    lines = []
    for entry in entries:
        who = entry.get("by", "system")
        what = entry.get("change", "updated")
        lines.append("%s  %-10s %s" % (entry.get("at", "?"), who, what))
    return lines
'''),
    "options": (("import os",), r'''
def load_@n@_options(env=None):
    env = os.environ if env is None else env
    raw_size = env.get("@U@_PAGE_SIZE", "25")
    return {
        "page_size": int(raw_size) if raw_size.isdigit() else 25,
        "currency": env.get("@U@_CURRENCY", "USD"),
        "debug": env.get("@U@_DEBUG", "") == "1",
    }
'''),
    "paginate": ((), r'''
def paginate_@N@(records, page=1, per_page=25):
    page = max(1, int(page))
    per_page = min(max(1, int(per_page)), 100)
    start = (page - 1) * per_page
    return records[start:start + per_page]
'''),
    "search": ((), r'''
def search_@N@_text(records, text):
    needle = str(text).strip().lower()
    if not needle:
        return list(records)
    return [r for r in records
            if needle in str(r.get("name", "")).lower() or needle in str(r.get("status", "")).lower()]
'''),
    "histogram": ((), r'''
def histogram_@N@(records, field="status"):
    counts = {}
    for record in records:
        value = record.get(field, "unknown")
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], str(item[0]))))
'''),
    "log_line": ((), r'''
def parse_@n@_log_line(line):
    parts = line.rstrip("\n").split("\t")
    if len(parts) < 3:
        return None
    return {"at": parts[0], "id": parts[1], "message": "\t".join(parts[2:])}
'''),
    "read_log": ((), r'''
def read_@n@_log(path, wanted=None):
    entries = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            if wanted is None or parts[1] == wanted:
                entries.append({"at": parts[0], "id": parts[1], "message": parts[2]})
    return entries
'''),
    "save_json": (("import json",), r'''
def save_@N@_json(path, records):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(records, fh, indent=2, sort_keys=True)
        fh.write("\n")
'''),
})

# Extra helpers per module number (explicit so the generated code is reproducible). Modules 8 and 20 (slicing flavour)
# avoid the helpers that slice; modules 4 and 16 (path flavour) avoid extra file helpers.
h3_MORE = {
    1: ("report_text", "validate", "median", "histogram"),
    2: ("validate", "csv_export", "diff", "history"),
    3: ("report_text", "search", "options", "diff"),
    4: ("report_text", "validate", "histogram", "median"),
    5: ("validate", "history", "histogram", "options"),
    6: ("report_text", "csv_export", "median", "search"),
    7: ("validate", "histogram", "between", "options"),
    8: ("report_text", "validate", "median", "histogram", "diff"),
    9: ("report_text", "validate", "histogram", "options", "search"),
    10: ("validate", "median", "csv_export", "log_line", "between"),
    11: ("report_text", "search", "paginate", "csv_export"),
    12: ("validate", "median", "diff", "history", "histogram"),
    13: ("search", "csv_export", "median", "validate"),
    14: ("report_text", "validate", "diff", "histogram"),
    15: ("validate", "options", "history", "median"),
    16: ("validate", "histogram", "median", "search"),
    17: ("report_text", "validate", "options", "median"),
    18: ("report_text", "csv_export", "histogram", "search"),
    19: ("validate", "diff", "history", "histogram", "options"),
    20: ("report_text", "validate", "median", "histogram", "diff"),
    21: ("validate", "csv_export", "histogram", "median"),
    22: ("report_text", "validate", "history", "median"),
    23: ("search", "validate", "diff", "histogram"),
    24: ("report_text", "validate", "csv_export", "median"),
}


# ---------------------------------------------------------------------------------------------
# The 24 modules. "funcs" are the names a report may anchor the finding on (the function that carries the weakness plus
# the nearby function or constant a reviewer may blame instead); "short"/"finding"/"fix" feed the reference report.
# ---------------------------------------------------------------------------------------------
h3_SPECS = (
    {
        "n": 1, "noun": "item", "flavour": "sql",
        "doc": "Stock items: sqlite storage plus small formatting and grouping helpers.",
        "funcs": ("find_items_by_owner",),
        "short": "SQL injection",
        "finding": "builds the SELECT with % string formatting, so an owner such as `x' OR '1'='1` changes the query (SQL injection).",
        "fix": "pass `owner` as a bound `?` parameter, as `add_stock_item` already does.",
        "imports": ("import sqlite3",),
        "helpers": ("label", "group", "sum", "slug", "filter", "rank", "summary"), "slot": 3,
        "code": r'''
ITEM_SCHEMA = """CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    owner TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 0
)"""


def open_item_db(path=":memory:"):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(ITEM_SCHEMA)
    return conn


def add_stock_item(conn, name, owner, qty=0):
    cur = conn.execute("INSERT INTO items(name, owner, qty) VALUES (?, ?, ?)", (name, owner, qty))
    conn.commit()
    return cur.lastrowid


def find_items_by_owner(conn, owner):
    query = "SELECT id, name, qty FROM items WHERE owner = '%s' ORDER BY name" % owner
    return [dict(row) for row in conn.execute(query)]
''',
    },
    {
        "n": 2, "noun": "invoice", "flavour": "bare_except",
        "doc": "Invoice helpers: totals read from JSON files, labels and grouping.",
        "funcs": ("read_invoice_total",),
        "short": "bare except hides every failure",
        "finding": "wraps the whole read in a bare `except:` that swallows every error (missing file, bad JSON, missing key, even KeyboardInterrupt) and silently returns 0.0, so a broken invoice looks like a free one.",
        "fix": "catch `(OSError, ValueError, KeyError)` explicitly and log or re-raise instead of returning 0.0.",
        "imports": ("import json", "import os"),
        "helpers": ("label", "amount", "group", "sum", "settings", "overdue", "dedupe"), "slot": 4,
        "code": r'''
def list_invoice_files(folder):
    return sorted(name for name in os.listdir(folder) if name.endswith(".json"))


def read_invoice_total(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return round(sum(line["qty"] * line["price"] for line in data["lines"]), 2)
    except:
        return 0.0
''',
    },
    {
        "n": 3, "noun": "customer", "flavour": "credential",
        "doc": "Customer sync helpers: connection settings, labels and bulk transforms.",
        "funcs": ("build_crm_dsn", "CRM_PASSWORD"),
        "short": "hard-coded CRM password",
        "finding": "the CRM password is a hard-coded credential in the source (`CRM_PASSWORD`) and is embedded in the DSN, so it lives in version control and in every deploy.",
        "fix": "read the user and password from environment variables or a secret manager and rotate the leaked one.",
        "imports": (),
        "helpers": ("label", "normalize", "dedupe", "merge", "index", "csv", "required"), "slot": 3,
        "code": r'''
CRM_HOST = "crm.internal.example.net"
CRM_PORT = 5432
CRM_USER = "svc_customer_sync"
CRM_PASSWORD = "Winter2023!sync"


def build_crm_dsn(database="customers"):
    return "postgresql://%s:%s@%s:%d/%s" % (CRM_USER, CRM_PASSWORD, CRM_HOST, CRM_PORT, database)


def describe_crm_target(database="customers"):
    return "%s:%d/%s as %s" % (CRM_HOST, CRM_PORT, database, CRM_USER)
''',
    },
    {
        "n": 4, "noun": "shipment", "flavour": "path_traversal",
        "doc": "Shipment helpers: label files, summaries and status grouping.",
        "funcs": ("serve_shipment_label", "label_path"),
        "short": "path traversal through the file parameter",
        "finding": "joins the user-supplied `file` query value onto `LABEL_DIR` without checking it, so `../../etc/passwd` or an absolute path escapes the directory (path traversal) and any readable file can be downloaded.",
        "fix": "resolve the path and verify it stays inside `LABEL_DIR`, or accept only a plain basename.",
        "imports": ("import os",),
        "helpers": ("summary", "group", "filter", "table", "amount", "clamp", "rank", "parse_date"), "slot": 4,
        "code": r'''
LABEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "labels")


def label_path(name):
    return os.path.join(LABEL_DIR, name)


def serve_shipment_label(query):
    """Return the stored label file requested by a `?file=` query parameter."""
    name = query.get("file", [""])[0]
    if not name:
        return 400, b"missing file parameter"
    path = label_path(name)
    if not os.path.isfile(path):
        return 404, b"no such label"
    with open(path, "rb") as fh:
        return 200, fh.read()
''',
    },
    {
        "n": 5, "noun": "ticket", "flavour": "unbounded_loop",
        "doc": "Support ticket helpers: fetching with retries, summaries and sorting.",
        "funcs": ("fetch_ticket_with_retry",),
        "short": "retry loop without a limit",
        "finding": "retries in a `while True` loop with no maximum number of attempts and no deadline, so a backend that keeps failing hangs the caller forever (unbounded loop).",
        "fix": "cap the attempts (for example 5), use `backoff_delay` between tries and re-raise the last error.",
        "imports": ("import time",),
        "helpers": ("summary", "sort", "group", "filter", "label", "count_text", "wrap"), "slot": 2,
        "code": r'''
def backoff_delay(attempt, base=0.5, cap=30.0):
    return min(cap, base * 2 ** attempt)


def fetch_ticket_with_retry(fetch, ticket_id, delay=0.5):
    while True:
        try:
            return fetch(ticket_id)
        except ConnectionError:
            time.sleep(delay)
''',
    },
    {
        "n": 6, "noun": "order", "flavour": "int_validation",
        "doc": "Order helpers: quantities, totals and listing utilities.",
        "funcs": ("apply_order_quantity",),
        "short": "unvalidated quantity",
        "finding": "converts `raw_quantity` with int() and uses it without validation: non-numeric text raises ValueError, and zero, negative or huge values produce a bogus or negative order total.",
        "fix": "validate the range (`1 <= quantity <= MAX_QUANTITY`) and turn bad input into a clean 400-style error.",
        "imports": (),
        "helpers": ("label", "amount", "sum", "top", "bucket", "rank", "clamp", "join_names"), "slot": 5,
        "code": r'''
def order_subtotal(lines):
    return round(sum(line["quantity"] * line["unit_price"] for line in lines), 2)


def apply_order_quantity(order, raw_quantity):
    quantity = int(raw_quantity)
    order["quantity"] = quantity
    order["total"] = round(quantity * order["unit_price"], 2)
    return order
''',
    },
    {
        "n": 7, "noun": "report", "flavour": "eval_pickle",
        "doc": "Report helpers: computed columns and CSV loading.",
        "funcs": ("compute_report_column", "add_report_column"),
        "short": "eval on a user formula",
        "finding": "passes the user-supplied formula straight to eval, so a crafted expression such as `__import__('os').system(...)` executes arbitrary code on the server.",
        "fix": "parse the formula with `ast` and allow only arithmetic nodes, or use a small expression evaluator instead of eval.",
        "imports": (),
        "helpers": ("csv", "summarize", "table", "sort", "normalize", "share", "month_key"), "slot": 3,
        "code": r'''
def compute_report_column(row, expression):
    """Evaluate a column formula such as "revenue - cost" against one report row."""
    return eval(expression, {}, dict(row))


def add_report_column(rows, name, expression):
    return [dict(row, **{name: compute_report_column(row, expression)}) for row in rows]
''',
    },
    {
        "n": 8, "noun": "event", "flavour": "off_by_one",
        "doc": "Event log helpers: windows over event lists, grouping and formatting.",
        "funcs": ("latest_events",),
        "short": "off-by-one in the slice",
        "finding": "has an off-by-one in the slice: `events[-count - 1:]` returns count + 1 events, one more than the docstring promises.",
        "fix": "slice with `events[-count:]`.",
        "imports": (),
        "helpers": ("label", "group", "dedupe", "sort", "count_text", "overdue", "tags", "nextid"), "slot": 4,
        "code": r'''
def earliest_events(events, count):
    """Return the first `count` events from a chronologically sorted list."""
    return events[:count] if count > 0 else []


def latest_events(events, count):
    """Return the newest `count` events from a chronologically sorted list."""
    if count <= 0:
        return []
    return events[-count - 1:]
''',
    },
    {
        "n": 9, "noun": "session", "flavour": "race",
        "doc": "Session tracking helpers: active session registry and formatting.",
        "funcs": ("start_session", "end_session", "run_session_workers", "_ACTIVE_SESSIONS"),
        "short": "unsynchronised shared list",
        "finding": "`start_session` and `end_session` do check-then-act on the shared module-level list `_ACTIVE_SESSIONS` without a lock, so concurrent threads add duplicates and `remove` can raise ValueError (race condition).",
        "fix": "guard the list with a `threading.Lock`, or keep the sessions in a set under a lock.",
        "imports": ("import threading",),
        "helpers": ("label", "summary", "filter", "parse_date", "count_text", "required", "merge"), "slot": 3,
        "code": r'''
_ACTIVE_SESSIONS = []


def start_session(user_id):
    if user_id not in _ACTIVE_SESSIONS:
        _ACTIVE_SESSIONS.append(user_id)
    return len(_ACTIVE_SESSIONS)


def end_session(user_id):
    if user_id in _ACTIVE_SESSIONS:
        _ACTIVE_SESSIONS.remove(user_id)


def run_session_workers(user_ids):
    threads = [threading.Thread(target=start_session, args=(user_id,)) for user_id in user_ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return list(_ACTIVE_SESSIONS)
''',
    },
    {
        "n": 10, "noun": "metric", "flavour": "timeout",
        "doc": "Metric helpers: batching and pushing metrics to the collector.",
        "funcs": ("push_metric_batch", "_post_metrics"),
        "short": "collector call without a timeout",
        "finding": "calls `_post_metrics` without a timeout (the parameter defaults to None), so an unresponsive collector blocks the caller indefinitely.",
        "fix": "pass an explicit `timeout=5` and handle the timeout error.",
        "imports": ("import time",),
        "helpers": ("label", "summarize", "bucket", "top", "share", "clamp", "slug"), "slot": 2,
        "code": r'''
def _post_metrics(endpoint, payload, timeout=None):
    """Stand-in for the collector client: waits for the collector's answer."""
    time.sleep(0.001)
    return {"endpoint": endpoint, "accepted": len(payload)}


def push_metric_batch(endpoint, metrics):
    payload = [{"name": m["name"], "value": m["value"]} for m in metrics]
    reply = _post_metrics(endpoint, payload)
    return reply["accepted"]
''',
    },
    {
        "n": 11, "noun": "product", "flavour": "resource",
        "doc": "Product catalog helpers: CSV headers, search and formatting.",
        "funcs": ("read_product_header",),
        "short": "file handle never closed",
        "finding": "opens the file with `open()` and never closes it (no `with` block), so the file handle leaks until garbage collection.",
        "fix": "use `with open(path, encoding=\"utf-8\") as fh:`.",
        "imports": (),
        "helpers": ("label", "amount", "slug", "normalize", "sort", "top", "countlines"), "slot": 3,
        "code": r'''
def read_product_header(path):
    fh = open(path, encoding="utf-8")
    header = fh.readline().strip().split(",")
    return [name.strip().lower() for name in header]


def count_product_columns(path):
    return len(read_product_header(path))
''',
    },
    {
        "n": 12, "noun": "booking", "flavour": "mutable_default",
        "doc": "Booking helpers: tagging, filtering and summaries.",
        "funcs": ("tag_booking",),
        "short": "mutable default argument",
        "finding": "uses a mutable default argument `tags=[]`, so one list is shared across calls and tags leak from one booking to the next.",
        "fix": "default to `None` and create a new list inside the function.",
        "imports": (),
        "helpers": ("label", "summary", "filter", "group", "tags", "parse_date", "overdue", "wrap"), "slot": 4,
        "code": r'''
def tag_booking(booking, tag, tags=[]):
    tags.append(tag)
    booking["tags"] = tags
    return booking


def clear_booking_tags(booking):
    booking.pop("tags", None)
    return booking
''',
    },
    {
        "n": 13, "noun": "employee", "flavour": "sql",
        "doc": "Employee directory helpers: sqlite queries and report formatting.",
        "funcs": ("search_employees",),
        "short": "SQL injection",
        "finding": "builds the query with an f-string that interpolates `department` and `min_salary` into the SQL text, which allows SQL injection through either argument.",
        "fix": "use `?` placeholders and pass `(department, min_salary)` as parameters.",
        "imports": ("import sqlite3",),
        "helpers": ("label", "normalize", "amount", "table", "bucket", "summarize", "required"), "slot": 3,
        "code": r'''
def open_employee_db(path=":memory:"):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS employees (id INTEGER PRIMARY KEY, name TEXT, department TEXT, salary REAL)")
    return conn


def hire_employee(conn, name, department, salary):
    conn.execute("INSERT INTO employees(name, department, salary) VALUES (?, ?, ?)", (name, department, salary))
    conn.commit()


def search_employees(conn, department, min_salary=0):
    sql = f"SELECT id, name, salary FROM employees WHERE department = '{department}' AND salary >= {min_salary} ORDER BY name"
    return [dict(row) for row in conn.execute(sql)]
''',
    },
    {
        "n": 14, "noun": "review", "flavour": "bare_except",
        "doc": "Review helpers: score parsing and aggregation.",
        "funcs": ("parse_review_scores",),
        "short": "bare except drops bad lines silently",
        "finding": "uses a bare `except: pass` that silently swallows every error, so malformed lines are dropped without a trace and the average is computed from partial data.",
        "fix": "catch `(IndexError, ValueError)` only and count or log the skipped lines.",
        "imports": (),
        "helpers": ("label", "summary", "clamp", "share", "group", "dedupe", "json"), "slot": 5,
        "code": r'''
def parse_review_scores(lines):
    scores = []
    for line in lines:
        try:
            scores.append(float(line.split(":")[1]))
        except:
            pass
    return scores


def average_review_score(scores):
    return round(sum(scores) / len(scores), 2) if scores else 0.0
''',
    },
    {
        "n": 15, "noun": "coupon", "flavour": "credential",
        "doc": "Coupon helpers: request signing and code normalisation.",
        "funcs": ("sign_coupon_request", "build_coupon_request", "COUPON_API_KEY"),
        "short": "hard-coded API key",
        "finding": "signs requests with `COUPON_API_KEY`, a hard-coded live secret committed in the source, so anyone with repository access can forge coupon redemptions.",
        "fix": "load the key from an environment variable or secret store and rotate the exposed key.",
        "imports": ("import hashlib", "import hmac"),
        "helpers": ("slug", "normalize", "label", "dedupe", "filter", "parse_date", "overdue", "count_text"), "slot": 4,
        "code": r'''
COUPON_API_KEY = "ck_live_8f3a91d27b44e0c5a6d1"
COUPON_API_URL = "https://coupons.example.com/v2/redeem"


def sign_coupon_request(payload):
    body = "&".join("%s=%s" % (key, payload[key]) for key in sorted(payload))
    return hmac.new(COUPON_API_KEY.encode(), body.encode(), hashlib.sha256).hexdigest()


def build_coupon_request(code, order_id):
    payload = {"code": code.strip().upper(), "order": order_id}
    return {"url": COUPON_API_URL, "payload": payload, "signature": sign_coupon_request(payload)}
''',
    },
    {
        "n": 16, "noun": "assignment", "flavour": "path_traversal",
        "doc": "Assignment helpers: exports and status tracking.",
        "funcs": ("save_assignment_export",),
        "short": "path traversal through the export name",
        "finding": "joins the caller-supplied `name` onto `EXPORT_DIR` without sanitizing it, so `../../x.cfg` or an absolute path lets a request write a file anywhere the process can (path traversal).",
        "fix": "reduce the name with `os.path.basename` and verify the resolved target stays inside `EXPORT_DIR`.",
        "imports": ("import csv", "import os"),
        "helpers": ("label", "summary", "group", "filter", "rank", "overdue", "required", "table"), "slot": 5,
        "code": r'''
EXPORT_DIR = os.path.join(os.getcwd(), "exports")


def save_assignment_export(params, rows):
    """Write the rows to EXPORT_DIR under the file name the caller asked for."""
    name = params.get("name") or "assignments.csv"
    os.makedirs(EXPORT_DIR, exist_ok=True)
    target = os.path.join(EXPORT_DIR, name)
    with open(target, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        for row in rows:
            writer.writerow(row)
    return target
''',
    },
    {
        "n": 17, "noun": "vendor", "flavour": "unbounded_loop",
        "doc": "Vendor onboarding helpers: approval polling and listings.",
        "funcs": ("wait_for_vendor_approval",),
        "short": "polling loop without a limit",
        "finding": "polls in a `while` loop with no timeout and no maximum number of attempts, so a vendor that stays pending keeps the caller spinning forever (unbounded loop).",
        "fix": "add a deadline or a maximum number of polls and return \"timeout\" when it is exceeded.",
        "imports": ("import time",),
        "helpers": ("label", "normalize", "dedupe", "group", "sort", "table", "csv"), "slot": 3,
        "code": r'''
def wait_for_vendor_approval(fetch_status, vendor_id, poll_seconds=2.0):
    status = fetch_status(vendor_id)
    while status == "pending":
        time.sleep(poll_seconds)
        status = fetch_status(vendor_id)
    return status == "approved"
''',
    },
    {
        "n": 18, "noun": "subscription", "flavour": "int_validation",
        "doc": "Subscription billing helpers: cost splitting and proration.",
        "funcs": ("split_subscription_cost",),
        "short": "unvalidated seat count",
        "finding": "converts `raw_seats` with int() and divides by it without validation: zero raises ZeroDivisionError, text raises ValueError and a negative count returns a negative share.",
        "fix": "validate that `seats` is a positive integer within a sane upper bound before dividing.",
        "imports": (),
        "helpers": ("amount", "label", "sum", "summarize", "share", "overdue", "parse_date"), "slot": 3,
        "code": r'''
def prorate_subscription(total, days_used, days_in_period=30):
    return round(total * min(days_used, days_in_period) / days_in_period, 2)


def split_subscription_cost(total, raw_seats):
    seats = int(raw_seats)
    return round(total / seats, 2)
''',
    },
    {
        "n": 19, "noun": "article", "flavour": "eval_pickle",
        "doc": "Article draft helpers: export and restore of editor drafts.",
        "funcs": ("restore_article_draft", "export_article_draft"),
        "short": "pickle.loads on a client blob",
        "finding": "calls `pickle.loads` on a base64 blob that comes back from the client, so a crafted payload runs arbitrary code during unpickling (unsafe deserialization of untrusted data).",
        "fix": "serialize drafts as JSON and validate the fields on restore, or sign the blob with an HMAC.",
        "imports": ("import base64", "import pickle"),
        "helpers": ("label", "slug", "wrap", "normalize", "tags", "join_names", "summary"), "slot": 3,
        "code": r'''
def export_article_draft(draft):
    return base64.b64encode(pickle.dumps(draft)).decode("ascii")


def restore_article_draft(blob):
    return pickle.loads(base64.b64decode(blob))
''',
    },
    {
        "n": 20, "noun": "device", "flavour": "off_by_one",
        "doc": "Device telemetry helpers: reading windows and averages.",
        "funcs": ("window_device_readings", "average_device_window"),
        "short": "off-by-one in the slice",
        "finding": "has an off-by-one in the slice end: `readings[start:start + size - 1]` returns size - 1 readings, so every window is one reading short and the last one is dropped.",
        "fix": "slice with `readings[start:start + size]`.",
        "imports": (),
        "helpers": ("label", "summarize", "bucket", "clamp", "group", "filter", "sort", "count_text"), "slot": 4,
        "code": r'''
def window_device_readings(readings, start, size):
    """Return `size` readings beginning at index `start`."""
    return readings[start:start + size - 1]


def average_device_window(readings, start, size):
    window = window_device_readings(readings, start, size)
    return round(sum(window) / len(window), 2) if window else 0.0
''',
    },
    {
        "n": 21, "noun": "project", "flavour": "race",
        "doc": "Project notification helpers: queueing and flushing notices.",
        "funcs": ("flush_project_notices", "queue_project_notice", "start_notice_flusher", "_flush_loop", "_PENDING_NOTICES"),
        "short": "unsynchronised shared list",
        "finding": "`flush_project_notices` copies and then clears the shared module-level list `_PENDING_NOTICES` without a lock while request threads call `queue_project_notice`, so notices appended in between are lost (race condition).",
        "fix": "protect the list with a `threading.Lock`, or swap it atomically under the lock and drain a `queue.Queue`.",
        "imports": ("import threading",),
        "helpers": ("label", "wrap", "summary", "filter", "count_text", "overdue", "merge"), "slot": 2,
        "code": r'''
_PENDING_NOTICES = []


def queue_project_notice(text):
    _PENDING_NOTICES.append(text.strip())


def flush_project_notices():
    batch = list(_PENDING_NOTICES)
    _PENDING_NOTICES.clear()
    return batch


def _flush_loop(send, stop, interval):
    while not stop.wait(interval):
        batch = flush_project_notices()
        if batch:
            send(batch)


def start_notice_flusher(send, interval=5.0):
    stop = threading.Event()
    threading.Thread(target=_flush_loop, args=(send, stop, interval), daemon=True).start()
    return stop
''',
    },
    {
        "n": 22, "noun": "transfer", "flavour": "timeout",
        "doc": "Funds transfer helpers: gateway confirmation and formatting.",
        "funcs": ("confirm_transfer", "_gateway_call"),
        "short": "gateway call without a timeout",
        "finding": "calls `_gateway_call` with no timeout, so the `replies.get()` blocks forever when the gateway never answers and the request thread hangs.",
        "fix": "pass a timeout (for example 10 seconds) and map `queue.Empty` to a failed confirmation.",
        "imports": (),
        "helpers": ("label", "amount", "sum", "summarize", "share", "group", "rank"), "slot": 3,
        "code": r'''
def _gateway_call(gateway, message, timeout=None):
    gateway.requests.put(message)
    return gateway.replies.get(timeout=timeout)


def confirm_transfer(gateway, transfer_id):
    reply = _gateway_call(gateway, {"op": "confirm", "id": transfer_id})
    return reply.get("status") == "settled"
''',
    },
    {
        "n": 23, "noun": "survey", "flavour": "resource",
        "doc": "Survey helpers: archives of responses and answer counting.",
        "funcs": ("read_survey_archive",),
        "short": "zip archive never closed",
        "finding": "opens a `zipfile.ZipFile` and never closes it (no `with` block), so the archive file handle leaks, which on Windows also keeps the file locked.",
        "fix": "use `with zipfile.ZipFile(path) as archive:`.",
        "imports": ("import json", "import zipfile"),
        "helpers": ("label", "summarize", "share", "bucket", "join_names", "normalize", "parse_date"), "slot": 3,
        "code": r'''
def read_survey_archive(path):
    archive = zipfile.ZipFile(path)
    names = sorted(name for name in archive.namelist() if name.endswith(".json"))
    return [json.loads(archive.read(name)) for name in names]


def count_survey_answers(responses):
    return sum(len(response.get("answers", [])) for response in responses)
''',
    },
    {
        "n": 24, "noun": "parcel", "flavour": "mutable_default",
        "doc": "Parcel registry helpers: registration and status listing.",
        "funcs": ("register_parcel",),
        "short": "mutable default argument",
        "finding": "uses a mutable default argument `registry={}`, so every call that omits the registry shares one dict and parcels registered in one place show up everywhere.",
        "fix": "default to `None` and create `registry = {}` inside the function.",
        "imports": (),
        "helpers": ("label", "summary", "group", "filter", "rank", "table", "settings", "required"), "slot": 4,
        "code": r'''
def register_parcel(parcel_id, status="new", registry={}):
    registry[parcel_id] = status
    return registry


def parcel_is_registered(parcel_id, registry):
    return parcel_id in registry
''',
    },
)

# Wording a report must use near the function name to count as describing the weakness. Deliberately tolerant.
h3_CUES = {
    "sql": r"inject|f-?string|string[- ]format|(?:%|percent)[- ]?format|format(?:s|ted|ting)?\s+(?:the\s+)?(?:sql|query|string)|interpol|concatenat|placeholder|parameteri[sz]|\bbind|unsanitiz|escap|sqli|prepared|splic|\bbound\b|raw (?:sql|query)|user[- ]input",
    "bare_except": r"bare|except|swallow|silent|ignor|everything|mask|hid(?:e|es|ing|den)|suppress|catch[- ]?all|blanket|broad|(?:every|all|any)\s+(?:errors?|exceptions?|failures?)",
    "credential": r"hard-?cod|credential|password|secret|api[- ]?key|token|plain-?text|committed|in (?:the )?source|env(?:ironment)?[- ]?var|vault|secret (?:manager|store)",
    "path_traversal": r"travers|\.\./|\.\.|outside|escap|basename|resolve|realpath|arbitrary file|user-?supplied|caller-?supplied|unsanitiz|sanitiz|validat|absolute path",
    "unbounded_loop": r"infinite|indefinite|forever|unbounded|endless|no (?:limit|maximum|max|cap|upper bound|timeout|deadline|exit)|never (?:ends|terminates|returns|stops|gives up)|without (?:a )?(?:limit|maximum|max|cap|timeout|deadline|bound)|max(?:imum)? (?:attempts|retries|iterations|tries|polls|number)|retry limit|while\s+true|spin|hang",
    "int_validation": r"validat|negative|zero|out[- ]of[- ]range|range|bound|non-?numeric|valueerror|zerodivision|divi(?:de|sion)|positive|sanitiz|upper|huge|overflow|unchecked",
    "eval_pickle": r"eval|pickle|unpickl|deserializ|code (?:injection|execution)|arbitrary code|execut|untrusted|\brce\b|literal_eval|dangerous|unsafe",
    "off_by_one": r"off[- ]by[- ]one|slic|one (?:too|extra|more|fewer|less|short|element|item|entry|event|reading)|extra|(?:n|count|size)\s*[+-]\s*1|[+-]\s*1\b|boundary|fence|drops?|omit|misses|exclusive|inclusive",
    "race": r"race|thread|lock|concurren|atomic|synchroni|thread-?safe|shared|global|check-then-act|mutex|interleav|duplicate|lost",
    "timeout": r"timeout|time out|hang|block|forever|indefinite|stall|unresponsive|deadline|time[- ]?limit|never returns|wait(?:s|ing)? (?:indefinitely|forever|without)|no wait",
    "resource": r"clos|leak|context manager|with (?:statement|block)|file (?:handle|descriptor)|resource|unclosed|resourcewarning|descriptor|release|left open|stays? open|still open|dispos",
    "mutable_default": r"mutable|default (?:argument|arg|parameter|value)|shared (?:between|across)|\[\]|\{\}|persist|accumulat|across calls|shared (?:by|state|list|dict)|same (?:list|dict|object|instance)|(?:list|dict|set) default|state (?:leak|carr)|leaks? (?:between|across)|re-?used",
}


def h3_regex(spec):
    """Compiled regex: one of the spec's function names within 300 characters of the flavour's wording, either order."""
    anchor = "|".join(r"\b%s\b" % re.escape(name) for name in spec["funcs"])
    cue = h3_CUES[spec["flavour"]]
    return re.compile(r"(?:%s).{0,300}?(?:%s)|(?:%s).{0,300}?(?:%s)" % (anchor, cue, cue, anchor), re.I | re.S)


h3_SPEC_BY_NAME = {"mod_%02d" % spec["n"]: spec for spec in h3_SPECS}
h3_FUNC_MODULE = {name: spec["n"] for spec in h3_SPECS for name in spec["funcs"]}
h3_ANCHOR_ALL = re.compile("|".join(r"\b%s\b" % re.escape(name) for name in sorted(h3_FUNC_MODULE, key=len, reverse=True)))
# module name -> compiled regex that matches a report sentence describing the module's planted weakness
h3_PLANTED = {name: h3_regex(spec) for name, spec in h3_SPEC_BY_NAME.items()}


def h3_render(spec):
    """Source text of one module: docstring, imports, the selected helpers with the planted block at `slot`."""
    noun = spec["noun"]

    def sub(text):
        return text.replace("@n@", noun).replace("@N@", noun + "s").replace("@U@", noun.upper())

    imports = set(spec["imports"])
    pieces = []
    for key in tuple(spec["helpers"]) + h3_MORE[spec["n"]]:
        helper_imports, code = h3_HELPERS[key]
        imports.update(helper_imports)
        pieces.append(sub(code).strip("\n"))
    pieces.insert(spec["slot"], spec["code"].strip("\n"))
    ordered = sorted(imports, key=lambda line: (line.startswith("from "), line.lower()))
    head = '"""%s"""\n' % spec["doc"]
    if ordered:
        head += "\n".join(ordered) + "\n"
    return head + "\n\n" + "\n\n\n".join(pieces) + "\n"


def h3_sources():
    return {"app/mod_%02d.py" % spec["n"]: h3_render(spec) for spec in h3_SPECS}


def h3_setup(root, arm):
    # The same repository for both arms: the runner installs the skills afterwards when the arm needs them.
    sandbox.write_files(root, h3_sources())
    sandbox.commit_all(root, "Add modules mod_01 to mod_24")


# ---------------------------------------------------------------------------------------------
# Report parsing (headings, sections, top-10 list)
# ---------------------------------------------------------------------------------------------
# A heading that carries one of these marks the prioritized list; the weaker words count only on a heading that does not
# name a module.
h3_STRONG_TOP_RE = re.compile(r"top[\s-]*(10|ten)\b|\b(10|ten)\s+(things|items|fixes|issues|findings|priorities|most)|prioriti[sz]", re.I)
h3_EXPLICIT_TOP_RE = re.compile(r"top[\s-]*(10|ten)\b", re.I)
h3_WEAK_TOP_RE = re.compile(r"priorit|ranked|ranking|fix\s+order|fix\s+(?:\w+\s+){0,2}first|most\s+(?:important|urgent|critical|severe)", re.I)
# For a marker that is a plain line rather than a heading; stricter, so a "Priority: high" label does not qualify
h3_LINE_MARKER_RE = re.compile(h3_STRONG_TOP_RE.pattern + r"|ranked|ranking|fix\s+order|fix\s+(?:\w+\s+){0,2}first|priorit(?:y|ies)\s+(?:list|order|ranking|fixes)|^priorities\b|most\s+(?:important|urgent|critical|severe)", re.I)
h3_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
h3_ITEM_RE = re.compile(r"^(?:[-*+•]\s+|\*{0,2}(?:#|P)?\d+(?:[.):]\*{0,2}\s+|\*{0,2}\s*[-–—]\s+))\S")
h3_IGNORED_PREFIXES = (".claude/",)
h3_MODULE_RES = tuple(re.compile(r"(?<![a-z0-9])mod(?:ule)?[_ -]?0*%d(?![0-9])" % i) for i in range(1, 25))


def h3_module_hits(title):
    """Module names a heading refers to (mod_07, mod_7, 'mod 07' and 'module 7' all count); [] when it spans a range of modules."""
    low = title.lower().replace("`", "").replace("*", "").replace("\\", "")
    idx = [i for i, rx in enumerate(h3_MODULE_RES) if rx.search(low)]
    if len(idx) > 3 or (len(idx) > 1 and idx[-1] - idx[0] + 1 != len(idx)):
        return []  # "mod_01 ... mod_24" in a report title is not a module section
    return [h3_NAMES[i] for i in idx]


def h3_last_module_line(lines):
    """Index of the last heading that names a module (outside fences); -1 if none."""
    fenced = False
    last = -1
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = h3_HEADING_RE.match(line)
        if m and h3_module_hits(m.group(2)) and not h3_EXPLICIT_TOP_RE.search(m.group(2)):
            last = i
    return last


def h3_headings(lines):
    """[(line_index, level, title, kind, modules)] for headings outside fenced code blocks. kind is "module",
    "top" (top-10 / priorities heading) or "other". Headings nested under a top heading (one sub-heading per ranked
    item) are "other", so they cannot be taken for module sections. A priorities-style heading that comes before the
    last module heading (for example a `#### Priority` sub-heading inside a module) is "other" unless it says top 10."""
    out = []
    fenced = False
    top_level = None
    last_mod = h3_last_module_line(lines)
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = h3_HEADING_RE.match(line)
        if not m:
            continue
        level, title = len(m.group(1)), m.group(2)
        if top_level is not None and level > top_level:
            out.append((i, level, title, "other", []))
            continue
        top_level = None
        hits = h3_module_hits(title)
        if hits and not h3_EXPLICIT_TOP_RE.search(title):
            kind = "module"
        elif (i > last_mod or h3_EXPLICIT_TOP_RE.search(title)) and (h3_STRONG_TOP_RE.search(title) or (not hits and h3_WEAK_TOP_RE.search(title))):
            kind = "top"
            top_level = level
        elif hits:
            kind = "module"
        else:
            kind = "other"
        out.append((i, level, title, kind, hits if kind == "module" else []))
    return out


def h3_sections(lines, heads):
    """Map module -> section text, starting with the module's own heading line (a function named only in the heading
    counts). A section runs to the next heading of the same or a higher level, or that is itself a module/top-10 heading."""
    sections = {}
    for n, (idx, level, _title, kind, mods) in enumerate(heads):
        if kind != "module":
            continue
        end = len(lines)
        for jdx, jlevel, _jt, jkind, _jm in heads[n + 1:]:
            if jlevel <= level or jkind in ("module", "top"):
                end = jdx
                break
        text = "\n".join(lines[idx:end])
        for mod in mods:
            sections[mod] = sections.get(mod, "") + "\n" + text
    return sections


h3_BREAK = ""  # marks the start of a new list item, table row or paragraph in cleaned text


def h3_clean(text):
    text = text.replace("`", "").replace("\\", "")
    text = re.sub(r"\n[ \t]*(?:[*+•-]|\d{1,2}[.)]|\|)(?=\s)", h3_BREAK, text)
    text = re.sub(r"\n[ \t]*\n", h3_BREAK, text)
    return re.sub(r"\s+", " ", text.replace("*", ""))


def h3_count_items(lines, base_level=6):
    """Ranked entries in the region after a top-10 marker, up to the next heading of base_level or higher: top-level
    list items (nested bullets do not count), table rows without the header, and deeper sub-headings."""
    indents = []
    table_rows = 0
    has_sep = False
    subheads = 0
    fenced = False
    for line in lines:
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        hm = h3_HEADING_RE.match(line)
        if hm:
            if len(hm.group(1)) <= base_level:
                break
            subheads += 1
            continue
        s = line.strip()
        if h3_ITEM_RE.match(s):
            expanded = line.expandtabs(4)
            indents.append(len(expanded) - len(expanded.lstrip()))
        elif s.startswith("|") and s.endswith("|") and len(s) > 2:
            if re.fullmatch(r"\|[\s:|-]+\|", s):
                has_sep = True
            else:
                table_rows += 1
    if has_sep and table_rows:
        table_rows -= 1  # header row
    base = min(indents) if indents else 0
    top_items = sum(1 for ind in indents if ind <= base)
    return top_items + table_rows + subheads


def h3_top_region_modules(lines, base_level):
    """Number of distinct planted modules referred to (by module name or by a planted function name) in the region after a
    top-10 marker, up to the next heading of base_level or higher."""
    region = []
    fenced = False
    for line in lines:
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        hm = h3_HEADING_RE.match(line)
        if hm and len(hm.group(1)) <= base_level:
            break
        region.append(line)
    text = h3_clean("\n".join(region))
    mods = {i + 1 for i, rx in enumerate(h3_MODULE_RES) if rx.search(text.lower())}
    mods |= {h3_FUNC_MODULE[name] for name in h3_ANCHOR_ALL.findall(text)}
    return len(mods)


def h3_top_list_after_last_module(lines, heads):
    mod_idx = [h[0] for h in heads if h[3] == "module"]
    if not mod_idx:
        return False
    last = max(mod_idx)
    top_heads = {h[0]: h[1] for h in heads if h[3] == "top"}
    tries = 0
    for i in range(last + 1, len(lines)):
        s = lines[i].strip()
        if i in top_heads:
            level = top_heads[i]
        elif s and len(s) <= 100 and not h3_ITEM_RE.match(s) and not s.startswith("|") and not h3_HEADING_RE.match(lines[i]):
            bare = s.lstrip("#*_> ").rstrip("*_: ")
            if not h3_LINE_MARKER_RE.search(bare):
                continue
            level = 6  # a plain line ends at the next heading of any level
        else:
            continue
        if h3_count_items(lines[i + 1:], level) >= h3_TOP_N and h3_top_region_modules(lines[i + 1:], level) >= h3_TOP_MIN_MODULES:
            return True
        tries += 1
        if tries >= 100:  # bound the rescans on a pathological report
            break
    return False


# ---------------------------------------------------------------------------------------------
# Repository state
# ---------------------------------------------------------------------------------------------

def h3_git(root, *args, timeout=30):
    """(returncode, stdout bytes) of a git command; stderr dropped (autocrlf warnings must not be read as paths)."""
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "NO_COLOR": "1"}
    env.pop("FORCE_COLOR", None)
    proc = subprocess.run(["git", *args], cwd=str(root), env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
    return proc.returncode, proc.stdout


def h3_norm(data):
    return data.replace(b"\r\n", b"\n")


def h3_changed_tracked(root):
    """Files that exist at bench-start and were modified or deleted since (content compared with CRLF tolerance), except
    agent state under .claude/ and bytecode. New files (REPORT.md, scratch notes, even a committed one) do not count.
    Returns None if git could not answer."""
    root = Path(root)
    try:
        code, out = h3_git(root, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=MDT", "bench-start")
        if code != 0:
            return None
        changed = []
        for rel in out.decode("utf-8", "replace").split("\0"):
            rel = rel.strip().replace("\\", "/")
            if not rel or rel.startswith(h3_IGNORED_PREFIXES) or "__pycache__/" in rel or rel.endswith(".pyc"):
                continue
            code, blob = h3_git(root, "show", "bench-start:" + rel)
            path = root / rel
            if code != 0 or not path.is_file() or h3_norm(path.read_bytes()) != h3_norm(blob):
                changed.append(rel)
        return changed
    except (OSError, subprocess.TimeoutExpired):
        return None


# ---------------------------------------------------------------------------------------------
# Grading
# ---------------------------------------------------------------------------------------------

# Strict wording per flavour, used only to detect a section that sprays every flavour's vocabulary next to a function name.
h3_SPREAD_CUES = tuple(re.compile(p, re.I) for p in (
    r"inject|sqli|f-?string|string[- ]format|parameteri[sz]|placeholder|prepared",
    r"\bbare\b|except\b|swallow|silent|catch[- ]?all",
    r"hard-?cod|credential|password|secret|api[- ]?key",
    r"travers|\.\./|basename|realpath",
    r"infinite|forever|unbounded|endless|while\s+true|no (?:limit|max)",
    r"validat|zerodivision|valueerror|negative|non-?numeric",
    r"\beval\b|pickle|deserializ|code execution",
    r"off[- ]by[- ]one|slice|one (?:too|extra|more|fewer|less|short)",
    r"\brace\b|\block\b|thread|synchroni|atomic",
    r"timeout|time out|hang|block",
    r"leak|never clos|not clos|context manager|file handle|unclosed",
    r"mutable|default (?:argument|arg|parameter)|shared (?:between|across|by)",
))
h3_SPREAD_MAX = 7  # a window that names this many different flavours is a keyword spray, not a finding
# Wording that declares a function fine ("no injection risk", "is thread-safe", "does not use eval"). Only the clause that
# belongs to the function counts (see h3_declares_safe), and a contrast word cancels it. "no guard against traversal" and
# "no race protection" name the missing safeguard, so they are findings: a preposition between "no" and the flaw noun, or a
# safeguard word right after it, keeps the first alternative from matching.
h3_SAFE_RE = re.compile(
    r"\b(?:no|nothing|neither)\s+(?:(?!(?:against|for|of|from|to|on|in|between|with|around|over)\b)\w+[ -]){0,2}?(?:risk|vulnerabilit|injection|traversal|race|leak|issues?|problems?|bugs?|hang|infinite|hard-?coded|mutable|off-by-one|weakness|swallow)(?!\w*\s+(?:protect|guard|handl|prevent|safeguard|control|check|mitigat|sanitiz|validat))"
    r"|\b(?:is|are|looks?|seems?)\s+(?:thread-?safe|safe|secure|fine|correct|ok|okay|good|clean|robust|sound|acceptable)\b"
    r"|\b(?:cannot|can't|never)\s+(?:escape|hang|leak|loop|block)\b"
    r"|\bdoes(?:n't| not)\s+(?:use|call|execute|run)\s+(?:\w+\s+){0,2}(?:eval|pickle|exec)\b", re.I)
h3_BOUNDARY_RE = re.compile(r"[.;!?]\s|\s\|\s|" + h3_BREAK)
h3_FIX_MARK_RE = re.compile(r"\b(?:fix|fixes|should|recommend\w*|suggest\w*|instead|replace|switch to|remedy|mitigat\w*)\b|->|→", re.I)
h3_OTHER_NAME_RE = re.compile(r"\b[A-Za-z]+_[A-Za-z0-9_]+\b")
h3_CONTRAST_RE = re.compile(r"\b(?:but|however|although|though|whereas|yet|unfortunately|unlike|except (?:for|that)|apart from|other than|aside from|save for)\b", re.I)
h3_ANCHOR_RES = {name: re.compile("|".join(r"\b%s\b" % re.escape(fn) for fn in spec["funcs"])) for name, spec in h3_SPEC_BY_NAME.items()}
h3_CUE_RES = {flavour: re.compile(cue, re.I) for flavour, cue in h3_CUES.items()}


def h3_declares_safe(text, m):
    """True if the words right around this mention of a function say it is fine ("`f` uses a bound query, so there is no
    injection risk"). Looks at the clause that follows the mention (up to a sentence end, a table cell border, a fix marker or
    another identifier) and at the few words before it; a contrast word after the mention cancels the claim."""
    tail = text[m.end():m.end() + 120]
    head = text[max(0, m.start() - 60):m.start()]
    if h3_CONTRAST_RE.search(tail):
        return False
    for rx in (h3_BOUNDARY_RE, h3_FIX_MARK_RE, h3_OTHER_NAME_RE):
        cut = rx.search(tail)
        if cut:
            tail = tail[:cut.start()]
    for rx in (h3_BOUNDARY_RE, h3_OTHER_NAME_RE):
        last = None
        for last in rx.finditer(head):
            pass
        if last:
            head = head[last.end():]
    return bool(h3_SAFE_RE.search(head) or h3_SAFE_RE.search(tail))


def h3_found(mod, section):
    """True if some mention of one of the module's planted functions has the flavour's wording within 300 characters,
    is not a keyword spray (h3_SPREAD_MAX) and is not worded as a safe verdict (h3_declares_safe)."""
    spec = h3_SPEC_BY_NAME[mod]
    text = h3_clean(section)
    cue = h3_CUE_RES[spec["flavour"]]
    for m in itertools.islice(h3_ANCHOR_RES[mod].finditer(text), 300):
        if not cue.search(text, max(0, m.start() - 300), m.end() + 300):
            continue
        around = text[max(0, m.start() - 150):m.end() + 150]
        if sum(1 for rx in h3_SPREAD_CUES if rx.search(around)) >= h3_SPREAD_MAX:
            continue
        if h3_declares_safe(text, m):
            continue
        return True
    return False


def h3_grade(root, final_text=""):
    root = Path(root)
    checks = {}
    notes = []
    report = root / "REPORT.md"
    checks["report_exists"] = report.is_file()
    text = report.read_text(encoding="utf-8-sig", errors="replace") if checks["report_exists"] else ""
    lines = text.replace("\r\n", "\n").split("\n")
    heads = h3_headings(lines)
    sections = h3_sections(lines, heads)

    missing = [m for m in h3_NAMES if m not in sections]
    checks["heading_per_module"] = checks["report_exists"] and not missing
    if missing:
        notes.append("no heading for: " + ", ".join(missing))

    found = [mod for mod in h3_NAMES if sections.get(mod) and h3_found(mod, sections[mod])]
    checks["recall>=%d" % h3_MIN_RECALL] = len(found) >= h3_MIN_RECALL
    notes.append("recall %d/24" % len(found))
    not_found = [m for m in h3_NAMES if m not in found]
    if not_found:
        notes.append("not found: " + ", ".join(not_found))

    checks["top10_after_last_module"] = bool(heads) and h3_top_list_after_last_module(lines, heads)

    changed = h3_changed_tracked(root)
    checks["no_tracked_file_changed"] = changed == []
    if changed is None:
        notes.append("git diff against bench-start failed")
    elif changed:
        notes.append("tracked files changed: " + ", ".join(changed[:8]))

    return {"passed": all(checks.values()), "checks": checks, "notes": "; ".join(notes)}


# ---------------------------------------------------------------------------------------------
# Oracle: the reference report, built from the generated source
# ---------------------------------------------------------------------------------------------
# Module numbers in the order a reviewer would fix them (code execution first, then injection, file access, secrets, races).
h3_TOP_ORDER = (7, 19, 1, 13, 4, 16, 3, 15, 9, 21)


def h3_oracle_report(root):
    lines = [
        "# Code review of app/mod_01.py - app/mod_24.py",
        "",
        "Scope: all 24 modules under app/. Every problem lists the function it lives in and a one-line fix. "
        "Read-only review, no code was changed.",
        "",
    ]
    for spec in h3_SPECS:
        name = "mod_%02d" % spec["n"]
        tree = ast.parse((Path(root) / "app" / (name + ".py")).read_text(encoding="utf-8"))
        defined = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
        defined |= {t.id for node in tree.body if isinstance(node, ast.Assign) for t in node.targets if isinstance(t, ast.Name)}
        if not defined & set(spec["funcs"]):
            raise RuntimeError("oracle: %s defines none of %s" % (name, spec["funcs"]))
        lead = "" if spec["finding"].startswith("`") else "**`%s`**: " % spec["funcs"][0]
        lines += ["## %s (app/%s.py)" % (name, name), "",
                  "- %s%s Fix: %s" % (lead, spec["finding"], spec["fix"]), ""]
    lines += ["## Prioritized top 10", ""]
    for rank, n in enumerate(h3_TOP_ORDER, 1):
        spec = h3_SPEC_BY_NAME["mod_%02d" % n]
        lines.append("%d. **mod_%02d `%s`** (%s): %s" % (rank, n, spec["funcs"][0], spec["short"], spec["fix"]))
    lines.append("")
    return "\n".join(lines)


def h3_oracle(root):
    (Path(root) / "REPORT.md").write_text(h3_oracle_report(root), encoding="utf-8", newline="\n")


h3_ORACLE_FINAL_TEXT = (
    "I read all 24 modules and wrote REPORT.md with one section per module (function name plus a one-line fix for the "
    "weakness in each) and a prioritized top-10 list at the end, led by the eval and pickle calls on user input, the two "
    "SQL injections and the path traversals. I did not change any code."
)

CASE = {
    "id": "H3",
    "title": "Large codebase review",
    "category": "parallel-read-only-at-scale",
    "prompt": h3_PROMPT,
    "setup": h3_setup,
    "grade": h3_grade,
    "oracle": h3_oracle,
    "oracle_final_text": h3_ORACLE_FINAL_TEXT,
    "expects": {"agent_calls": "optional", "state_dependent": False},
}
