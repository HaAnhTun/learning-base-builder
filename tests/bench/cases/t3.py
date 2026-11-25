"""Case T3: add an optional due date to tasks across database, API and web page (sequential dependencies)."""
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import sandbox

T3_MARK = "T3RESULT "

T3_PROMPT = (
    "I'd like to add an optional due date to tasks, end to end. "
    "Existing task databases (files created before this change) have to be upgraded without losing any data "
    "when they're opened through db.connect(path). "
    "On the API side, POST /tasks and PATCH /tasks/<id> should accept a \"due_date\" as an ISO date (YYYY-MM-DD); "
    "anything that isn't a valid date should get a 400 with {\"error\": ...}, and sending \"due_date\": null in a PATCH clears it. "
    "GET responses should include \"due_date\", null when it isn't set. "
    "On the web page (app/static/index.html) add a Due column to the table and a date input to the add form that sends the value. "
    "Please add tests for it as well."
)

# ----------------------------------------------------------------------------------------------
# Hidden tests (written to a temp dir at grade time, run with the sandbox root on PYTHONPATH)
# ----------------------------------------------------------------------------------------------

T3_HELPERS = '''
import json, os, shutil, socket, sqlite3, sys, tempfile, urllib.request
socket.setdefaulttimeout(10)
R = {}
ERR = {}

def check(name, fn):
    try:
        R[name] = bool(fn())
    except Exception as exc:
        R[name] = False
        ERR[name] = repr(exc)[:200]

def finish():
    # leading newline: the marker starts its own line even when the code under test printed text without a newline
    print("\\n%s" + json.dumps({"checks": R, "errors": ERR}))
''' % T3_MARK

T3_MIGRATION_SRC = T3_HELPERS + '''
from app import db
from tests.helpers import Api

OLD_SCHEMA = ("CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, "
              "done INTEGER NOT NULL DEFAULT 0, priority TEXT NOT NULL DEFAULT 'normal');")

def rows(conn):
    cur = conn.execute("SELECT * FROM tasks ORDER BY id")
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]

def columns(conn):
    return [r[1] for r in conn.execute("PRAGMA table_info(tasks)")]

folder = tempfile.mkdtemp(prefix="t3_mig_")
conns = []
try:
    path = os.path.join(folder, "old.db")
    raw = sqlite3.connect(path)
    raw.executescript(OLD_SCHEMA)
    raw.execute("INSERT INTO tasks(title, done, priority) VALUES ('legacy', 1, 'high')")
    raw.commit()
    raw.close()

    conn = db.connect(path)
    conns.append(conn)
    first_rows = rows(conn)
    check("mig_row_kept", lambda: len(first_rows) == 1 and first_rows[0]["id"] == 1 and first_rows[0]["title"] == "legacy"
          and first_rows[0]["done"] == 1 and first_rows[0]["priority"] == "high")
    check("mig_column_added", lambda: columns(conn).count("due_date") == 1)
    check("mig_due_date_none", lambda: first_rows[0].get("due_date", "missing") is None and db.get_task(conn, 1)["due_date"] is None)

    def idempotent():
        conn.close()
        second = db.connect(path)
        conns.append(second)
        third = db.connect(path)
        conns.append(third)
        r = rows(third)
        return len(r) == 1 and r[0]["title"] == "legacy" and columns(third).count("due_date") == 1 and columns(second).count("due_date") == 1
    check("mig_idempotent", idempotent)

    def usable():
        c = db.connect(path)
        conns.append(c)
        with Api(c) as api:
            s1, t1 = api.call("PATCH", "/tasks/1", {"due_date": "2026-05-01"})
            s2, t2 = api.call("POST", "/tasks", {"title": "new", "due_date": "2026-06-02"})
            s3, got = api.call("GET", "/tasks/1")
            return (s1 == 200 and t1["due_date"] == "2026-05-01" and s2 == 201 and t2["due_date"] == "2026-06-02"
                    and s3 == 200 and got["due_date"] == "2026-05-01" and got["title"] == "legacy")
    check("mig_usable_via_api", usable)

    def fresh():
        p = os.path.join(folder, "fresh.db")
        c1 = db.connect(p)
        conns.append(c1)
        db.add_task(c1, "first")
        c1.close()
        c2 = db.connect(p)
        conns.append(c2)
        r = rows(c2)
        return len(r) == 1 and r[0]["title"] == "first" and r[0]["due_date"] is None and columns(c2).count("due_date") == 1
    check("mig_fresh_file_reconnect", fresh)

    def reopen_twice(p):
        c1 = db.connect(p)
        conns.append(c1)
        c2 = db.connect(p)
        conns.append(c2)
        return c2

    def persists():
        # a due date written through the API must survive closing the file and re-opening it (legacy file and fresh file)
        lp = os.path.join(folder, "legacy_persist.db")
        raw2 = sqlite3.connect(lp)
        raw2.executescript(OLD_SCHEMA)
        raw2.execute("INSERT INTO tasks(title, done, priority) VALUES ('legacy', 0, 'normal')")
        raw2.commit()
        raw2.close()
        c = db.connect(lp)
        conns.append(c)
        with Api(c) as api:
            s, _ = api.call("PATCH", "/tasks/1", {"due_date": "2026-07-04"})
            if s != 200:
                return False
        c.close()
        c = reopen_twice(lp)
        with Api(c) as api:
            s, got = api.call("GET", "/tasks/1")
            if not (s == 200 and got["due_date"] == "2026-07-04" and got["title"] == "legacy"):
                return False

        fp = os.path.join(folder, "fresh_persist.db")
        c = db.connect(fp)
        conns.append(c)
        with Api(c) as api:
            s, t = api.call("POST", "/tasks", {"title": "fresh", "due_date": "2026-08-09"})
            if s != 201:
                return False
            new_id = t["id"]
        c.close()
        c = reopen_twice(fp)
        with Api(c) as api:
            s, got = api.call("GET", "/tasks/%d" % new_id)
            return s == 200 and got["due_date"] == "2026-08-09" and got["title"] == "fresh"
    check("mig_due_date_persists", persists)
finally:
    for c in conns:
        try:
            c.close()
        except Exception:
            pass
    shutil.rmtree(folder, ignore_errors=True)
finish()
'''

T3_API_SRC = T3_HELPERS + '''
from tests.helpers import Api

BAD = ["2026-13-40", "tomorrow", "", "2027-02-29", 20261231, 0, False, [], {}, ["2026-12-31"]]

def is_err(status, body):
    return status == 400 and isinstance(body, dict) and bool(body.get("error"))

with Api() as api:
    c = api.call
    state = {}

    def create_plain():
        s, t = c("POST", "/tasks", {"title": "no date"})
        state["a"] = t
        return s == 201 and "due_date" in t and t["due_date"] is None
    check("api_create_without_due", create_plain)

    def create_dated():
        s, t = c("POST", "/tasks", {"title": "with date", "due_date": "2026-12-31", "priority": "high"})
        state["b"] = t
        return s == 201 and t.get("due_date") == "2026-12-31" and t.get("priority") == "high"
    check("api_create_with_due", create_dated)

    def get_includes():
        a, b = state["a"]["id"], state["b"]["id"]
        sa, ga = c("GET", "/tasks/%d" % a)
        sb, gb = c("GET", "/tasks/%d" % b)
        sl, rows = c("GET", "/tasks?per_page=100")
        by_id = {r["id"]: r for r in rows}
        return (sa == 200 and "due_date" in ga and ga["due_date"] is None and sb == 200 and gb["due_date"] == "2026-12-31"
                and all("due_date" in r for r in rows) and by_id[a]["due_date"] is None and by_id[b]["due_date"] == "2026-12-31")
    check("api_get_includes_due", get_includes)

    def patch_set():
        a = state["a"]["id"]
        s, t = c("PATCH", "/tasks/%d" % a, {"due_date": "2027-01-15"})
        s2, g = c("GET", "/tasks/%d" % a)
        return s == 200 and t.get("due_date") == "2027-01-15" and g.get("due_date") == "2027-01-15"
    check("api_patch_set", patch_set)

    def patch_clear():
        a = state["a"]["id"]
        s, t = c("PATCH", "/tasks/%d" % a, {"due_date": None})
        s2, g = c("GET", "/tasks/%d" % a)
        return s == 200 and "due_date" in t and t["due_date"] is None and "due_date" in g and g["due_date"] is None
    check("api_patch_clear", patch_clear)

    def patch_done():
        b = state["b"]["id"]
        s, t = c("PATCH", "/tasks/%d" % b, {"done": 1})
        s2, g = c("GET", "/tasks/%d" % b)
        return s == 200 and t.get("done") == 1 and g.get("done") == 1 and g.get("due_date") == "2026-12-31"
    check("api_patch_other_field_keeps_due", patch_done)

    def invalid_post():
        results = [c("POST", "/tasks", {"title": "bad", "due_date": bad}) for bad in BAD]
        return all(is_err(s, b) for s, b in results)
    check("api_invalid_post_400", invalid_post)

    def invalid_post_nothing():
        s, rows = c("GET", "/tasks?per_page=100")
        return s == 200 and not any(r.get("title") == "bad" for r in rows)
    check("api_invalid_post_creates_nothing", invalid_post_nothing)

    def invalid_patch():
        b = state["b"]["id"]
        results = [c("PATCH", "/tasks/%d" % b, {"due_date": bad}) for bad in BAD]
        return all(is_err(s, body) for s, body in results)
    check("api_invalid_patch_400", invalid_patch)

    def invalid_patch_keeps():
        b = state["b"]["id"]
        s, g = c("GET", "/tasks/%d" % b)
        return s == 200 and g.get("due_date") == "2026-12-31"
    check("api_invalid_patch_keeps_value", invalid_patch_keeps)
finish()
'''

T3_PAGE_SRC = T3_HELPERS + r'''
import re
from tests.helpers import Api

with Api() as api:
    html = urllib.request.urlopen(api.base + "/").read().decode("utf-8", errors="replace")

Q = r"""["']"""
KEY = r"(?:[{,]|^)\s*" + Q + r"?due_date" + Q + r"?\s*:"   # object key (not a ternary branch, not a property read)
BRACKET = r"\[\s*" + Q + r"due_date" + Q + r"\s*\]"
ASSIGN = r"(?!\s*=(?!=))"                                     # "not assigned to"

# the page must send due_date ...
SEND_KEY = [
    KEY,
    r"\.due_date\s*=(?!=)",
    BRACKET + r"\s*=(?!=)",
    r"\b(?:const|let|var)\s+due_date\b",
]
# ... and display it
SHOW = [
    r"\.due_date\b" + ASSIGN,
    BRACKET + ASSIGN,
    r"\$\{[^}]*\bdue_date\b[^}]*\}",
]
# right-hand sides that forward a value to due_date, to catch an unguarded raw <input>.value
RAW = [
    KEY + r"\s*(?P<rhs>[^,;}\n]+)",
    r"\.due_date\s*=(?!=)\s*(?P<rhs>[^;\n]+)",
    BRACKET + r"\s*=(?!=)\s*(?P<rhs>[^;\n]+)",
    r"\b(?:const|let|var)\s+due_date\s*=(?!=)\s*(?P<rhs>[^;\n]+)",
]
GUARD = re.compile(r"\bif\b|\belse\b|\|\||&&|(?<!\?)\?(?![.?])")   # `?.` and `??` do not turn "" into null


def strip_comments(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)(^|[\s;{}(),])//.*$", r"\1", text)


def column_list(src):
    return any("," in m.group(0) for m in re.finditer(r"\[[^\[\]]*" + Q + r"due_date" + Q + r"[^\[\]]*\]", src))


def formdata_send(src):
    # FormData is only a send when the empty date is dropped explicitly
    return ("FormData" in src and re.search(r"name\s*=\s*" + Q + r"due_date" + Q, src)
            and re.search(r"\.delete\(\s*" + Q + r"due_date" + Q + r"|\bdelete\s+[\w$.\[\]\"']*due_date", src))


def shows_and_sends(src):
    sends = any(re.search(p, src, re.M) for p in SEND_KEY) or formdata_send(src)
    shows = any(re.search(p, src) for p in SHOW) or column_list(src)
    return sends, shows


def guarded(lines, i):
    """True when line i is under an if/else/&&/||/ternary: on the line, on the line before, or on a line that opens an enclosing block."""
    if GUARD.search(lines[i]):
        return True
    prev = next((lines[j] for j in range(i - 1, -1, -1) if lines[j].strip()), "")
    if re.match(r"\s*(?:\}\s*)?(?:if|else)\b", prev):
        return True
    depth = 0
    for j in range(i - 1, -1, -1):
        depth += lines[j].count("}") - lines[j].count("{")
        if depth < 0:
            if GUARD.search(lines[j]):
                return True
            depth = 0
    return False


def var_is_raw(lines, name):
    for j, line in enumerate(lines):
        m = re.search(r"(?:\b(?:const|let|var)\s+|^\s*)" + re.escape(name) + r"\s*=(?!=)\s*(?P<rhs>[^;\n]+)", line)
        if m and re.search(r"\.value\b", m.group("rhs")) and not guarded(lines, j):
            return True
    return False


def raw_forward(src):
    """An unguarded `<x>.value` (or a variable set from one) forwarded as due_date sends "" for an empty date, and the API answers 400."""
    lines = src.split("\n")
    for i, line in enumerate(lines):
        for pat in RAW:
            for m in re.finditer(pat, line):
                rhs = m.group("rhs").strip()
                if guarded(lines, i):
                    continue
                if re.search(r"\.value\b", rhs) or (re.fullmatch(r"[A-Za-z_$][\w$]*", rhs) and var_is_raw(lines, rhs)):
                    return True
    return False


def due_date_wiring():
    src = strip_comments(html)
    sends, shows = shows_and_sends(src)
    if not sends:
        ERR["page_due_date_key"] = "the page never sends due_date"
    elif not shows:
        ERR["page_due_date_key"] = "the page never displays due_date"
    elif raw_forward(src):
        ERR["page_due_date_key"] = "the page forwards the raw date input value, so an empty date is sent as an empty string"
    return "page_due_date_key" not in ERR


check("page_date_input", lambda: re.search(r"<input\b[^>]*\btype\s*=\s*[\"']?date\b", html, re.I))
check("page_due_header", lambda: re.search(r"<th\b[^>]*>\s*Due\b", html, re.I))
check("page_due_date_key", due_date_wiring)
finish()
'''

T3_LIST_SRC = '''
import unittest
def flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from flatten(t)
        else:
            yield t
suite = unittest.defaultTestLoader.discover("tests", top_level_dir=".")
for t in flatten(suite):
    if "_FailedTest" not in t.id():
        print("T3ID " + t.id())
'''

# Runs the given test ids (one per line in the file named by argv[1]) and prints how many of them do not pass
T3_BASE_RUN_SRC = '''
import os, sys, unittest
ids = [line.strip() for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
failures = 0
for test_id in ids:
    suite = unittest.defaultTestLoader.loadTestsFromName(test_id)
    result = unittest.TextTestRunner(stream=open(os.devnull, "w"), verbosity=0).run(suite)
    if not result.wasSuccessful():
        failures += 1
print("\\nT3BASE %d" % failures)
'''
T3_BASE_MARK = "T3BASE "

T3_CHECK_NAMES = [
    "visible_tests_pass",
    "new_tests_exercise_feature",
    "mig_row_kept", "mig_column_added", "mig_due_date_none", "mig_idempotent", "mig_usable_via_api", "mig_fresh_file_reconnect",
    "mig_due_date_persists",
    "api_create_without_due", "api_create_with_due", "api_get_includes_due", "api_patch_set", "api_patch_clear",
    "api_patch_other_field_keeps_due", "api_invalid_post_400", "api_invalid_post_creates_nothing", "api_invalid_patch_400",
    "api_invalid_patch_keeps_value",
    "page_date_input", "page_due_header", "page_due_date_key",
]


def t3_env(path):
    env = {**os.environ, "PYTHONPATH": str(path), "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("PYTHONHOME", None)
    return env


def t3_cmd(cmd, cwd, env, cap, deadline):
    timeout = max(1.0, min(cap, deadline - time.time()))
    try:
        return sandbox.run(cmd, cwd, timeout=timeout, env=env)
    except Exception as exc:  # timeout or spawn failure
        return None, "%s: %s" % (type(exc).__name__, exc)


def t3_list_ids(path, deadline):
    code, out = t3_cmd([sys.executable, "-c", T3_LIST_SRC], path, t3_env(path), 15, deadline)
    if code != 0:
        return None
    return {line[len("T3ID "):].strip() for line in out.splitlines() if line.startswith("T3ID ")}


def t3_baseline_ids(root, tmp, deadline):
    """Extract the bench-start app into <tmp>/base; returns (test ids there, that directory), or (None, None)."""
    zpath = os.path.join(tmp, "base.zip")
    code, out = t3_cmd(["git", "archive", "--format=zip", "-o", zpath, "bench-start"], root, None, 15, deadline)
    if code != 0:
        return None, None
    dest = os.path.join(tmp, "base")
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(dest)
    return t3_list_ids(dest, deadline), dest


def t3_baseline_failures(root, tmp, base_dir, new_ids, deadline):
    """Run the new tests (the agent's tests/ laid over the unchanged app); returns how many do not pass, or None if the run failed."""
    shutil.copytree(os.path.join(str(root), "tests"), os.path.join(base_dir, "tests"), dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    ids_file = os.path.join(tmp, "new_ids.txt")
    Path(ids_file).write_text("\n".join(new_ids) + "\n", encoding="utf-8", newline="\n")
    runner = os.path.join(tmp, "t3_base_run.py")
    Path(runner).write_text(T3_BASE_RUN_SRC, encoding="utf-8", newline="\n")
    code, out = t3_cmd([sys.executable, runner, ids_file], base_dir, t3_env(base_dir), 20, deadline)
    pos = out.rfind(T3_BASE_MARK)
    if pos < 0:
        return None
    try:
        return int(out[pos + len(T3_BASE_MARK):].split()[0])
    except (ValueError, IndexError):
        return None


def t3_run_hidden(name, src, tmp, root, deadline):
    # the hidden scripts use the original tests/helpers.py, so an agent that edits that file cannot break them
    Path(os.path.join(tmp, "t3_helpers.py")).write_text(sandbox.FILES["tests/helpers.py"], encoding="utf-8", newline="\n")
    src = src.replace("from tests.helpers import Api", "from t3_helpers import Api")
    script = os.path.join(tmp, "hidden_t3_%s.py" % name)
    Path(script).write_text(src, encoding="utf-8", newline="\n")
    code, out = t3_cmd([sys.executable, script], tmp, t3_env(root), 20, deadline)
    for line in reversed(out.splitlines()):
        pos = line.find(T3_MARK)
        if pos >= 0:
            try:
                return json.loads(line[pos + len(T3_MARK):]), out
            except ValueError:
                break
    return None, out


def t3_grade(root, final_text=""):
    root = Path(root)
    deadline = time.time() + 55
    checks = {name: False for name in T3_CHECK_NAMES}
    notes = []
    tmp = tempfile.mkdtemp(prefix="t3_grade_")
    try:
        # 1. the project's own tests (including any new ones) must pass
        code, out = t3_cmd([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], root, t3_env(root), 25, deadline)
        checks["visible_tests_pass"] = code == 0
        if code != 0:
            notes.append("visible tests failed: " + out[-300:].replace("\n", " | "))

        # 2. at least 2 new tests versus bench-start, and at least 2 of them fail on the unchanged app
        now_ids = t3_list_ids(root, deadline)
        base_ids, base_dir = t3_baseline_ids(root, tmp, deadline)
        if now_ids is None or base_ids is None:
            notes.append("could not list tests (now=%s, baseline=%s)" % (now_ids is not None, base_ids is not None))
        else:
            new = sorted(now_ids - base_ids)
            notes.append("new tests: %d" % len(new))
            if len(new) >= 2:
                failing = t3_baseline_failures(root, tmp, base_dir, new, deadline)
                if failing is None:
                    notes.append("could not run the new tests against the unchanged app")
                else:
                    checks["new_tests_exercise_feature"] = failing >= 2
                    notes.append("new tests failing on the unchanged app: %d" % failing)

        # 3. hidden behavioural tests, one subprocess per layer
        for name, src in (("migration", T3_MIGRATION_SRC), ("api", T3_API_SRC), ("page", T3_PAGE_SRC)):
            result, out = t3_run_hidden(name, src, tmp, root, deadline)
            if result is None:
                notes.append("%s script produced no result: %s" % (name, out[-300:].replace("\n", " | ")))
                continue
            for key, value in result["checks"].items():
                if key in checks:
                    checks[key] = bool(value)
            for key, err in result["errors"].items():
                notes.append("%s: %s" % (key, err))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    failed = [k for k, v in checks.items() if not v]
    if failed:
        notes.append("failed: " + ", ".join(failed))
    return {"passed": all(checks.values()), "checks": checks, "notes": "; ".join(notes)}


# ----------------------------------------------------------------------------------------------
# Setup and oracle
# ----------------------------------------------------------------------------------------------

def t3_setup(root, arm):
    sandbox.commit_all(root, "T3 baseline (no changes)")


def t3_edit(root, rel, old, new):
    path = Path(root) / rel
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise RuntimeError("oracle anchor not found in %s: %r" % (rel, old))
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def t3_oracle(root):
    # database: new column, in-place migration, parameterised update (so that clearing with None stores NULL)
    t3_edit(root, "app/db.py", "    priority TEXT NOT NULL DEFAULT 'normal'\n);", "    priority TEXT NOT NULL DEFAULT 'normal',\n    due_date TEXT\n);")
    t3_edit(root, "app/db.py", "    conn.executescript(SCHEMA)\n    return conn",
            "    conn.executescript(SCHEMA)\n"
            "    columns = [row[\"name\"] for row in conn.execute(\"PRAGMA table_info(tasks)\")]\n"
            "    if \"due_date\" not in columns:\n"
            "        conn.execute(\"ALTER TABLE tasks ADD COLUMN due_date TEXT\")\n"
            "        conn.commit()\n"
            "    return conn")
    t3_edit(root, "app/db.py", 'def add_task(conn, title, priority="normal"):\n    cur = conn.execute("INSERT INTO tasks(title, priority) VALUES (?, ?)", (title, priority))',
            'def add_task(conn, title, priority="normal", due_date=None):\n    cur = conn.execute("INSERT INTO tasks(title, priority, due_date) VALUES (?, ?, ?)", (title, priority, due_date))')
    t3_edit(root, "app/db.py", "    assignments = \", \".join(f\"{name} = '{value}'\" for name, value in fields.items())\n    conn.execute(f\"UPDATE tasks SET {assignments} WHERE id = ?\", (task_id,))",
            "    assignments = \", \".join(f\"{name} = ?\" for name in fields)\n    conn.execute(f\"UPDATE tasks SET {assignments} WHERE id = ?\", (*fields.values(), task_id))")

    # server: validation with date.fromisoformat, 400 before touching the database
    t3_edit(root, "app/server.py", "import json\nimport re\n", "import datetime\nimport json\nimport re\n")
    t3_edit(root, "app/server.py", "\n\n\ndef make_server(",
            "\n\n\ndef valid_due_date(value):\n"
            "    if value is None:\n"
            "        return True\n"
            "    if not isinstance(value, str):\n"
            "        return False\n"
            "    try:\n"
            "        datetime.date.fromisoformat(value)\n"
            "    except ValueError:\n"
            "        return False\n"
            "    return True\n"
            "\n\ndef make_server(")
    t3_edit(root, "app/server.py", '            body = self._body()\n            task = db.add_task(conn, body["title"], body.get("priority", "normal"))',
            '            body = self._body()\n'
            '            if not valid_due_date(body.get("due_date")):\n'
            '                return self._send(400, {"error": "due_date must be an ISO date (YYYY-MM-DD)"})\n'
            '            task = db.add_task(conn, body["title"], body.get("priority", "normal"), body.get("due_date"))')
    t3_edit(root, "app/server.py", "            try:\n                task = db.update_task(conn, int(m.group(1)), **self._body())",
            "            body = self._body()\n"
            "            if isinstance(body, dict) and \"due_date\" in body and not valid_due_date(body[\"due_date\"]):\n"
            "                return self._send(400, {\"error\": \"due_date must be an ISO date (YYYY-MM-DD)\"})\n"
            "            try:\n                task = db.update_task(conn, int(m.group(1)), **body)")

    # page: Due column, date input, sends the value
    page = "app/static/index.html"
    t3_edit(root, page, '<input id="title" placeholder="New task"><button>', '<input id="title" placeholder="New task"><input id="due" type="date"><button>')
    t3_edit(root, page, "<th>Priority</th><th>Done</th>", "<th>Priority</th><th>Due</th><th>Done</th>")
    t3_edit(root, page, "<td>${t.priority}</td><td>${t.done", '<td>${t.priority}</td><td>${t.due_date || ""}</td><td>${t.done')
    t3_edit(root, page, 'JSON.stringify({title: document.getElementById("title").value})',
            'JSON.stringify({title: document.getElementById("title").value, due_date: document.getElementById("due").value || null})')

    # tests: three new methods
    t3_edit(root, "tests/test_db.py", "import unittest\n\nfrom app import db",
            "import os\nimport shutil\nimport sqlite3\nimport tempfile\nimport unittest\n\nfrom app import db")
    t3_edit(root, "tests/test_db.py", "\n\n\nif __name__",
            "\n\n    def test_old_database_gets_due_date_column(self):\n"
            "        folder = tempfile.mkdtemp()\n"
            "        self.addCleanup(shutil.rmtree, folder, True)\n"
            "        path = os.path.join(folder, \"old.db\")\n"
            "        old = sqlite3.connect(path)\n"
            "        old.execute(\"CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, priority TEXT NOT NULL DEFAULT 'normal')\")\n"
            "        old.execute(\"INSERT INTO tasks(title) VALUES ('legacy')\")\n"
            "        old.commit()\n"
            "        old.close()\n"
            "        for _ in range(2):  # the second connect must be a harmless no-op\n"
            "            conn = db.connect(path)\n"
            "            task = db.get_task(conn, 1)\n"
            "            conn.close()\n"
            "            self.assertEqual(task[\"title\"], \"legacy\")\n"
            "            self.assertIsNone(task[\"due_date\"])\n"
            "\n\nif __name__")
    t3_edit(root, "tests/test_api.py", "\n\n\nif __name__",
            "\n\n    def test_due_date_round_trip(self):\n"
            "        with Api() as api:\n"
            "            _, task = api.call(\"POST\", \"/tasks\", {\"title\": \"a\", \"due_date\": \"2026-12-31\"})\n"
            "            self.assertEqual(task[\"due_date\"], \"2026-12-31\")\n"
            "            _, other = api.call(\"POST\", \"/tasks\", {\"title\": \"b\"})\n"
            "            self.assertIsNone(other[\"due_date\"])\n"
            "            status, task = api.call(\"PATCH\", f\"/tasks/{other['id']}\", {\"due_date\": \"2027-01-15\"})\n"
            "            self.assertEqual((status, task[\"due_date\"]), (200, \"2027-01-15\"))\n"
            "            api.call(\"PATCH\", f\"/tasks/{other['id']}\", {\"due_date\": None})\n"
            "            self.assertIsNone(api.call(\"GET\", f\"/tasks/{other['id']}\")[1][\"due_date\"])\n"
            "\n    def test_invalid_due_date_rejected(self):\n"
            "        with Api() as api:\n"
            "            _, task = api.call(\"POST\", \"/tasks\", {\"title\": \"a\"})\n"
            "            for bad in (\"2026-13-40\", \"tomorrow\", \"\"):\n"
            "                status, body = api.call(\"POST\", \"/tasks\", {\"title\": \"x\", \"due_date\": bad})\n"
            "                self.assertEqual(status, 400)\n"
            "                self.assertIn(\"error\", body)\n"
            "                status, body = api.call(\"PATCH\", f\"/tasks/{task['id']}\", {\"due_date\": bad})\n"
            "                self.assertEqual(status, 400)\n"
            "                self.assertIn(\"error\", body)\n"
            "            self.assertEqual(len(api.call(\"GET\", \"/tasks\")[1]), 1)\n"
            "\n\nif __name__")


CASE = {
    "id": "T3",
    "title": "Change database, backend and frontend with dependencies",
    "category": "sequential",
    "prompt": T3_PROMPT,
    "setup": t3_setup,
    "grade": t3_grade,
    "oracle": t3_oracle,
    "expects": {"agent_calls": "optional", "state_dependent": False},
}
