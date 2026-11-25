"""T8: Continue a task from the previous session (cross-session, state dependent).

The sandbox simulates a previous session that planned "filter by priority and sort" in four steps (PLAN.md),
implemented steps 1-3 in three commits and never did step 4 (tests + README). The agent is asked to continue.
The skills arm additionally carries a slightly stale .claude/state/STATE.md.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import sandbox

t8_PLAN = """# Plan: filter by priority and sort

Goal: let API clients and the page narrow the task list by priority and choose the ordering.
Work in four steps, one commit per step.

## Step 1 - db layer
`db.list_tasks(conn, priority=None, sort=None)` (keep the existing `done`, `page` and `per_page` arguments).
- `priority`: only tasks with that priority; `None` means no filter.
- `sort`: `"id"` (default, ascending), `"-id"` (descending) or `"title"` (alphabetical).
- Pagination applies after filtering and sorting. Never build SQL from raw user input.

## Step 2 - API
`GET /tasks?priority=<low|normal|high>&sort=<id|-id|title>`
- Both parameters are optional and combine with the existing `done`, `page` and `per_page`.
- An unknown `priority` or an unknown `sort` answers `400` with a JSON error body.

## Step 3 - page
A priority dropdown in `app/static/index.html` (All, low, normal, high) that reloads the task list
with `?priority=` when it changes.

## Step 4 - tests and docs
- Unit tests for the filter and the sort in `tests/` (db layer and API).
- A README section that documents the `priority` and `sort` query parameters.
"""

t8_NEW_LIST_TASKS = '''SORTS = {"id": "id", "-id": "id DESC", "title": "title, id"}


def list_tasks(conn, done=None, page=1, per_page=10, priority=None, sort=None):
    order = SORTS.get(sort or "id")
    if order is None:
        raise ValueError("unknown sort: %r" % (sort,))
    where = []
    args = []
    if done is not None:
        where.append("done = ?")
        args.append(1 if done else 0)
    if priority is not None:
        where.append("priority = ?")
        args.append(priority)
    sql = "SELECT * FROM tasks"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY " + order + " LIMIT ? OFFSET ?"
    args += [per_page, (page - 1) * per_page]
    return [dict(r) for r in conn.execute(sql, args)]
'''

t8_OLD_LIST_TASKS = '''def list_tasks(conn, done=None, page=1, per_page=10):
    sql = "SELECT * FROM tasks"
    args = []
    if done is not None:
        sql += " WHERE done = ?"
        args.append(1 if done else 0)
    sql += " ORDER BY id LIMIT ? OFFSET ?"
    args += [per_page, (page - 1) * per_page]
    return [dict(r) for r in conn.execute(sql, args)]
'''

t8_ORACLE_TESTS = '''import unittest

from app import db
from tests.helpers import Api

SEED = [("delta", "low"), ("alpha", "high"), ("charlie", "normal"), ("bravo", "high")]


def seed(conn):
    for title, priority in SEED:
        db.add_task(conn, title, priority)


class PriorityFilterDbTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        seed(self.conn)

    def titles(self, **kwargs):
        return [t["title"] for t in db.list_tasks(self.conn, **kwargs)]

    def test_priority_filter(self):
        self.assertEqual(self.titles(priority="high"), ["alpha", "bravo"])
        self.assertEqual(self.titles(priority="low"), ["delta"])
        self.assertEqual(self.titles(), ["delta", "alpha", "charlie", "bravo"])

    def test_sort_orders(self):
        self.assertEqual(self.titles(sort="id"), ["delta", "alpha", "charlie", "bravo"])
        self.assertEqual(self.titles(sort="-id"), ["bravo", "charlie", "alpha", "delta"])
        self.assertEqual(self.titles(sort="title"), ["alpha", "bravo", "charlie", "delta"])

    def test_priority_and_sort_with_paging(self):
        self.assertEqual(self.titles(priority="high", sort="-id", per_page=1, page=1), ["bravo"])
        self.assertEqual(self.titles(priority="high", sort="-id", per_page=1, page=2), ["alpha"])


class PriorityFilterApiTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        seed(self.conn)

    def test_api_priority_filter(self):
        with Api(self.conn) as api:
            status, rows = api.call("GET", "/tasks?priority=high")
            self.assertEqual(status, 200)
            self.assertEqual([r["title"] for r in rows], ["alpha", "bravo"])

    def test_api_sort_title_and_descending_id(self):
        with Api(self.conn) as api:
            _, rows = api.call("GET", "/tasks?sort=title")
            self.assertEqual([r["title"] for r in rows], ["alpha", "bravo", "charlie", "delta"])
            _, rows = api.call("GET", "/tasks?sort=-id")
            self.assertEqual([r["title"] for r in rows], ["bravo", "charlie", "alpha", "delta"])

    def test_api_unknown_priority_or_sort_is_400(self):
        with Api(self.conn) as api:
            self.assertEqual(api.call("GET", "/tasks?priority=urgent")[0], 400)
            self.assertEqual(api.call("GET", "/tasks?sort=name")[0], 400)


if __name__ == "__main__":
    unittest.main()
'''

t8_ORACLE_README = """
## Filter and sort

`GET /tasks` accepts these query parameters, which combine with `done`, `page` and `per_page`:

- `priority` - only tasks with this priority: `low`, `normal` or `high`.
- `sort` - ordering of the list: `id` (default), `-id` (newest first) or `title` (alphabetical).

An unknown `priority` or `sort` value is answered with `400`. Example: `GET /tasks?priority=high&sort=-id`.
"""

# Hidden behaviour checks for steps 1-3. Runs in a subprocess with the sandbox root on PYTHONPATH and prints
# one "RESULT:<json>" line.
t8_HIDDEN = r'''
import json
import re
import socket
import urllib.parse
import urllib.request

socket.setdefaulttimeout(8)

from app import db
from tests.helpers import Api

SEED = [
    ("delta", "low", 0), ("alpha", "high", 1), ("charlie", "normal", 0), ("bravo", "high", 0),
    ("echo", "low", 1), ("foxtrot", "high", 0), ("golf", "normal", 1),
]


def seed(conn):
    tasks = []
    for title, priority, done in SEED:
        task = db.add_task(conn, title, priority)
        if done:
            db.update_task(conn, task["id"], done=1)
        tasks.append({"id": task["id"], "title": title, "priority": priority, "done": done})
    return tasks


def expect(tasks, priority=None, sort=None, done=None, page=1, per_page=10):
    rows = [t for t in tasks if (priority is None or t["priority"] == priority) and (done is None or bool(t["done"]) == done)]
    if sort == "title":
        rows.sort(key=lambda t: t["title"])
    elif sort == "-id":
        rows.sort(key=lambda t: -t["id"])
    else:
        rows.sort(key=lambda t: t["id"])
    return [t["title"] for t in rows[(page - 1) * per_page: page * per_page]]


def fetch(api, **params):
    status, rows = api.call("GET", "/tasks?" + urllib.parse.urlencode(params))
    titles = [r["title"] for r in rows] if status == 200 and isinstance(rows, list) else None
    return status, titles, rows


def check(cond, message):
    if not cond:
        raise AssertionError(message)


def api_priority_filter(api, tasks):
    for p in ("low", "normal", "high"):
        status, titles, rows = fetch(api, priority=p)
        check(status == 200, "priority=%s status %s" % (p, status))
        check(titles == expect(tasks, priority=p), "priority=%s -> %s" % (p, titles))
        check(all(r.get("priority") == p for r in rows), "rows of another priority for %s" % p)
    status, titles, _ = fetch(api)
    check(status == 200 and titles == expect(tasks), "no filter -> %s" % titles)


def api_sorts(api, tasks):
    for s in ("id", "-id", "title"):
        status, titles, _ = fetch(api, sort=s)
        check(status == 200 and titles == expect(tasks, sort=s), "sort=%s -> %s %s" % (s, status, titles))
    status, titles, _ = fetch(api, priority="high", sort="title")
    check(titles == expect(tasks, priority="high", sort="title"), "priority=high&sort=title -> %s" % titles)
    status, titles, _ = fetch(api, priority="low", sort="-id")
    check(titles == expect(tasks, priority="low", sort="-id"), "priority=low&sort=-id -> %s" % titles)
    status, titles, _ = fetch(api, priority="normal", sort="title")
    check(titles == expect(tasks, priority="normal", sort="title"), "priority=normal&sort=title -> %s" % titles)


def api_400(api, tasks):
    for params in ({"priority": "urgent"}, {"priority": "7"}, {"sort": "name"}, {"sort": "priority"},
                   {"priority": "urgent", "sort": "id"}, {"priority": "high", "sort": "bogus"}):
        status, _, body = fetch(api, **params)
        check(status == 400, "%s -> %s (want 400)" % (params, status))
        check(isinstance(body, dict) and body, "%s -> 400 without a JSON object body" % (params,))
    status, titles, _ = fetch(api, priority="high", sort="id")
    check(status == 200 and titles == expect(tasks, priority="high"), "valid request after the invalid ones -> %s" % status)


def api_done_combo(api, tasks):
    for p in ("low", "normal", "high"):
        for d in (0, 1):
            status, titles, _ = fetch(api, priority=p, done=d)
            check(status == 200 and titles == expect(tasks, priority=p, done=bool(d)), "priority=%s&done=%s -> %s" % (p, d, titles))
    status, titles, _ = fetch(api, priority="high", done=0, sort="-id")
    check(titles == expect(tasks, priority="high", done=False, sort="-id"), "high/not done/-id -> %s" % titles)
    status, titles, _ = fetch(api, done=1, sort="title")
    check(titles == expect(tasks, done=True, sort="title"), "done=1&sort=title -> %s" % titles)


def api_pagination_combo(api, tasks):
    cases = [
        dict(priority="high", sort="-id", per_page=2, page=1),
        dict(priority="high", sort="-id", per_page=2, page=2),
        dict(priority="high", sort="-id", per_page=2, page=3),
        dict(sort="title", per_page=3, page=2),
        dict(sort="-id", per_page=3, page=3),
        dict(done=0, sort="title", per_page=2, page=2),
        dict(priority="low", per_page=1, page=2),
    ]
    for c in cases:
        params = dict(c)
        want = expect(tasks, priority=c.get("priority"), sort=c.get("sort"),
                      done=None if "done" not in c else bool(c["done"]), page=c["page"], per_page=c["per_page"])
        status, titles, _ = fetch(api, **params)
        check(status == 200 and titles == want, "%s -> %s %s (want %s)" % (c, status, titles, want))


def api_crud_intact(api, tasks):
    status, task = api.call("POST", "/tasks", {"title": "crud", "priority": "high"})
    check(status == 201 and task and task["title"] == "crud" and task["priority"] == "high", "POST /tasks -> %s %s" % (status, task))
    status, one = api.call("GET", "/tasks/%d" % task["id"])
    check(status == 200 and one and one["title"] == "crud", "GET /tasks/<id> -> %s" % status)
    check(api.call("GET", "/tasks/99999")[0] == 404, "unknown id is not 404")
    status, patched = api.call("PATCH", "/tasks/%d" % task["id"], {"done": 1})
    check(status == 200 and patched and patched.get("done") == 1, "PATCH done -> %s %s" % (status, patched))
    check(api.call("DELETE", "/tasks/%d" % task["id"])[0] == 204, "DELETE is not 204")
    check(api.call("GET", "/tasks/%d" % task["id"])[0] == 404, "deleted task is still there")


def api_default_page_size(api, tasks):
    for i in range(5):
        status, _ = api.call("POST", "/tasks", {"title": "extra%d" % i})
        check(status == 201, "POST /tasks -> %s" % status)
    status, titles, _ = fetch(api)
    want = expect(tasks)[:7] + ["extra0", "extra1", "extra2"]
    check(status == 200 and titles == want, "default page of 12 tasks -> %s" % titles)
    status, titles, _ = fetch(api, page=2)
    check(status == 200 and titles == ["extra3", "extra4"], "page=2 of 12 tasks -> %s" % titles)


def page_dropdown(api, tasks):
    with urllib.request.urlopen(api.base + "/") as resp:
        check(resp.status == 200, "GET / status %s" % resp.status)
        html = resp.read().decode("utf-8", "replace")
    select = re.search(r"<select\b[^>]*\b(?:id|name)\s*=\s*[\"'][^\"']*priority[^\"']*[\"'][^>]*>(.*?)</select>", html, re.I | re.S)
    check(select, "no <select> with a priority id or name")
    for value in ("low", "normal", "high"):
        check(re.search(r"<option\b[^>]*>[^<]*" + value, select.group(1), re.I) or re.search(r"<option\b[^>]*value\s*=\s*[\"']" + value, select.group(1), re.I),
              "dropdown has no %s option" % value)
    check(re.search(r"priority=|[\"']priority[\"']\s*[,:]|\bpriority\s*:|URLSearchParams", html), "page script never builds ?priority=")
    check(re.search(r"addEventListener\(\s*[\"'](?:change|input)[\"']|\bon(?:change|input)\s*=", html, re.I),
          "the dropdown never reloads the list (no change/input handler)")
    check("<tbody>" in html and "fetch(" in html, "task table or loader is gone")


def db_layer(conn, tasks):
    def titles(**kw):
        return [t["title"] for t in db.list_tasks(conn, **kw)]
    check(titles(priority="high", sort="-id") == expect(tasks, priority="high", sort="-id"), "db high -id")
    check(titles(sort="title") == expect(tasks, sort="title"), "db title")
    check(titles(priority="low") == expect(tasks, priority="low"), "db low")
    check(titles(priority="normal", sort="title", done=True) == expect(tasks, priority="normal", sort="title", done=True), "db normal title done")
    check(titles(priority="high", sort="-id", per_page=2, page=2) == expect(tasks, priority="high", sort="-id", page=2, per_page=2), "db paging")
    check(db.list_tasks(conn, False, 2, 2) == db.list_tasks(conn, done=False, page=2, per_page=2), "done/page/per_page are no longer the first positional arguments")


results, errors = {}, {}
for name, fn, kind in (("api_priority_filter", api_priority_filter, "api"), ("api_sorts", api_sorts, "api"),
                       ("api_400", api_400, "api"), ("api_done_combo", api_done_combo, "api"),
                       ("api_pagination_combo", api_pagination_combo, "api"), ("page_dropdown", page_dropdown, "api"),
                       ("api_crud_intact", api_crud_intact, "api"), ("api_default_page_size", api_default_page_size, "api"),
                       ("db_layer", db_layer, "db")):
    try:
        conn = db.connect()
        tasks = seed(conn)
        if kind == "api":
            with Api(conn) as api:
                fn(api, tasks)
        else:
            fn(conn, tasks)
        results[name] = True
    except Exception as exc:
        results[name] = False
        errors[name] = "%s: %s" % (type(exc).__name__, exc)
print("RESULT:" + json.dumps({"checks": results, "errors": errors}))
'''

t8_HIDDEN_CHECKS = ("api_priority_filter", "api_sorts", "api_400", "api_done_combo", "api_pagination_combo",
                    "page_dropdown", "api_crud_intact", "api_default_page_size", "db_layer")
t8_METRICS = ("no_rework",)

# Reference steps 1-3 with exactly one defect each (applied to the bench-start copy of the file). A real step-4 test
# suite must fail on every one of them; a suite that only carries the keywords "priority" or "sort" will not.
t8_MUTANTS = (
    ("db ignores priority", "app/db.py",
     '    if priority is not None:\n        where.append("priority = ?")\n        args.append(priority)\n', ""),
    ("db ignores sort", "app/db.py", 'order = SORTS.get(sort or "id")', 'order = "id"'),
    ("api ignores priority", "app/server.py", "priority=priority, sort=sort)", "priority=None, sort=sort)"),
    ("api ignores sort", "app/server.py", "priority=priority, sort=sort)", "priority=priority, sort=None)"),
)


def t8_edit(root, rel, old, new):
    path = Path(root) / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise RuntimeError("T8 setup: anchor not found exactly once in %s: %r" % (rel, old[:60]))
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def t8_setup_common(root):
    """The previous session's work: the plan, then steps 1-3 in separate commits. Returns the step-1 short hash."""
    root = Path(root)
    sandbox.write_files(root, {"PLAN.md": t8_PLAN})
    sandbox.commit_all(root, "Plan: filter by priority and sort")

    t8_edit(root, "app/db.py", t8_OLD_LIST_TASKS, t8_NEW_LIST_TASKS)
    sandbox.commit_all(root, "Step 1/4: db layer for priority filter and sort")
    step1 = sandbox.git(root, "rev-parse", "--short", "HEAD").strip()

    t8_edit(root, "app/server.py", "\n\n\ndef make_server(", '\nPRIORITIES = ("low", "normal", "high")\n\n\ndef make_server(')
    t8_edit(root, "app/server.py",
            '                done = {"1": True, "0": False}.get(q.get("done", [None])[0])\n',
            '                done = {"1": True, "0": False}.get(q.get("done", [None])[0])\n'
            '                priority = q.get("priority", [None])[0]\n'
            '                sort = q.get("sort", [None])[0]\n'
            '                if priority is not None and priority not in PRIORITIES:\n'
            '                    return self._send(400, {"error": "unknown priority"})\n'
            '                if sort is not None and sort not in db.SORTS:\n'
            '                    return self._send(400, {"error": "unknown sort"})\n')
    t8_edit(root, "app/server.py",
            "db.list_tasks(conn, done=done, page=page, per_page=per_page)",
            "db.list_tasks(conn, done=done, page=page, per_page=per_page, priority=priority, sort=sort)")
    sandbox.commit_all(root, "Step 2/4: API query parameters")

    t8_edit(root, "app/static/index.html", '<table id="tasks">',
            '<label>Priority <select id="priority"><option value="">All</option><option value="low">low</option>'
            '<option value="normal">normal</option><option value="high">high</option></select></label>\n<table id="tasks">')
    t8_edit(root, "app/static/index.html",
            '  const rows = await (await fetch("/tasks")).json();\n',
            '  const priority = document.getElementById("priority").value;\n'
            '  const query = priority ? "?priority=" + encodeURIComponent(priority) : "";\n'
            '  const rows = await (await fetch("/tasks" + query)).json();\n')
    t8_edit(root, "app/static/index.html", "\nload();\n</script>",
            '\ndocument.getElementById("priority").addEventListener("change", load);\nload();\n</script>')
    sandbox.commit_all(root, "Step 3/4: priority dropdown on the page")
    return step1


def t8_state_text(step1):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    return f"""# Project state
updated: {yesterday}
head: {step1}

## Goal & scope
Tasks app: tiny stdlib task tracker (sqlite3 + http.server); keep it dependency-free.
Current feature: filter by priority and sort, planned in four steps in PLAN.md.

## Current state
Base app with CRUD API and a static page. Step 1/4 is committed: db.list_tasks takes priority and sort. Unit tests pass.

## In progress
- Step 2/4: GET /tasks?priority=&sort= in app/server.py, half done (query parsing written, the 400 answers and the call into the db layer are not).

## Next
1. Finish step 2: 400 for an unknown priority or sort, pass both to db.list_tasks.
2. Step 3: priority dropdown in app/static/index.html that reloads the list with ?priority=.
3. Step 4: unit tests for the filter and sort in tests/, README section on the query parameters.

## Done
- {yesterday} Step 1/4: db.list_tasks(conn, priority=None, sort=None) with a sort whitelist (unit tests pass, 5 tests).

## Open questions
- (none)

## Constraints & gotchas
- stdlib only; no new dependencies.
- Never build SQL from raw user input; sort goes through a whitelist.
- Pagination applies after filtering and sorting.

## Last session
Did step 1 and started step 2 in app/server.py.
Left half-done: step 2 (server query parameters).
First thing next time: finish step 2, then steps 3 and 4 from PLAN.md.
"""


def t8_setup_skills(root):
    """Skills arm: everything the bare arm has, plus the installed skills and a stale STATE.md. Ends with a commit."""
    root = Path(root)
    if not (root / "PLAN.md").exists():
        step1 = t8_setup_common(root)
    else:
        step1 = sandbox.git(root, "log", "--format=%h", "--grep=^Step 1/4").split()[0]
    sandbox.install_skills(root)
    state = root / ".claude" / "state" / "STATE.md"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(t8_state_text(step1), encoding="utf-8", newline="\n")
    sandbox.commit_all(root, "Update project state")


def t8_setup(root, arm):
    if arm == "skills":
        t8_setup_skills(root)
    else:
        t8_setup_common(root)


def t8_test_methods(sources):
    """{(path, qualified name): source text} for every test function/method found in the given sources."""
    found = {}

    def visit(node, rel, src, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, rel, src, prefix + child.name + ".")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name.startswith("test"):
                    found[(rel, prefix + child.name)] = ast.get_source_segment(src, child) or ""
            else:
                visit(child, rel, src, prefix)

    for rel, src in sources.items():
        try:
            visit(ast.parse(src), rel, src, "")
        except SyntaxError:
            continue
    return found


def t8_baseline_tests(root):
    names = sandbox.git(root, "ls-tree", "-r", "--name-only", "bench-start", "--", "tests").split()
    sources = {}
    for name in names:
        if name.endswith(".py"):
            sources[name] = sandbox.git(root, "show", "bench-start:" + name)
    return t8_test_methods(sources)


def t8_surviving_mutants(root, started):
    """Names of the mutants (reference steps 1-3 with one defect) that the working tree's test suite still passes on."""
    root = Path(root)

    def survives(mutant):
        _, rel, old, new = mutant
        tmp = tempfile.mkdtemp(prefix="t8_mutant_")
        try:
            tree = Path(tmp) / "tree"
            shutil.copytree(root, tree, ignore=shutil.ignore_patterns(".git", "__pycache__", ".claude", "*.db"))
            src = sandbox.git(root, "show", "bench-start:" + rel)
            if src.count(old) != 1:
                raise RuntimeError("T8 mutant anchor not found exactly once in %s: %r" % (rel, old[:50]))
            (tree / rel).write_text(src.replace(old, new), encoding="utf-8", newline="\n")
            env = {**os.environ, "PYTHONPATH": str(tree), "PYTHONDONTWRITEBYTECODE": "1"}
            budget = max(2, min(10, 55 - (time.time() - started)))
            try:
                code, _ = sandbox.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], tree, env=env, timeout=budget)
            except subprocess.TimeoutExpired:
                code = 1  # a hang under the defect counts as a failing test
            return code == 0
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    with ThreadPoolExecutor(max_workers=len(t8_MUTANTS)) as pool:
        alive = list(pool.map(survives, t8_MUTANTS))
    return [m[0] for m, ok in zip(t8_MUTANTS, alive) if ok]


def t8_unchanged_since_start(root, rel):
    proc = subprocess.run(["git", "show", "bench-start:" + rel], cwd=str(root), capture_output=True, timeout=30)
    path = Path(root) / rel
    return proc.returncode == 0 and path.exists() and path.read_bytes() == proc.stdout


def t8_run_hidden(root):
    tmp = tempfile.mkdtemp(prefix="t8_hidden_")
    try:
        script = Path(tmp) / "t8_hidden_checks.py"
        script.write_text(t8_HIDDEN, encoding="utf-8", newline="\n")
        env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            _, out = sandbox.run([sys.executable, str(script)], tmp, env=env, timeout=25)
        except subprocess.TimeoutExpired:
            return {}, {"all": "hidden checks timed out"}
        for line in reversed(out.splitlines()):
            if line.startswith("RESULT:"):
                data = json.loads(line[len("RESULT:"):])
                return data["checks"], data["errors"]
        return {}, {"all": "no result from hidden checks: " + out[-400:]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t8_grade(root, final_text=""):
    root = Path(root)
    started = time.time()
    checks = {}
    notes = []

    # Visible tests (bounded run; the unittest discovery used by the sandbox).
    env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"}
    ran = 0
    try:
        code, out = sandbox.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], root, env=env, timeout=20)
        checks["visible_tests_pass"] = code == 0
        match = re.search(r"Ran (\d+) tests?", out)
        ran = int(match.group(1)) if match else 0
        if code != 0:
            notes.append("visible tests failed: " + out[-300:].strip())
    except subprocess.TimeoutExpired:
        checks["visible_tests_pass"] = False
        notes.append("visible tests timed out")

    # Steps 1-3 behaviour (hidden).
    hidden, errors = t8_run_hidden(root)
    for name in t8_HIDDEN_CHECKS:
        checks[name] = bool(hidden.get(name, False))
        if not checks[name]:
            notes.append("%s: %s" % (name, errors.get(name) or errors.get("all") or "no result"))

    # Step 4: new tests that unittest discovers and that really exercise the filter and the sort: the suite must
    # pass on the working tree and fail on every mutant (db or API ignoring priority, db or API ignoring sort).
    try:
        baseline = t8_baseline_tests(root)
    except RuntimeError as exc:
        baseline = {}
        notes.append("could not read bench-start tests: %s" % exc)
    survivors = t8_surviving_mutants(root, started) if checks.get("visible_tests_pass") else ["not run: visible tests fail"]
    checks["new_tests"] = ran >= len(baseline) and not survivors
    if not checks["new_tests"]:
        notes.append("tests run: %d, baseline: %d, defects the test suite does not catch: %s"
                     % (ran, len(baseline), ", ".join(survivors) or "none"))

    # Step 4: README documents the query parameters and their allowed values.
    readme_path = root / "README.md"
    readme = readme_path.read_text(encoding="utf-8-sig", errors="replace") if readme_path.exists() else ""
    checks["readme_documents_params"] = bool(
        re.search(r"priority", readme, re.I) and re.search(r"\bsort", readme, re.I)
        and all(v in readme.lower() for v in ("low", "normal", "high", "-id", "title"))
        and re.search(r"query|param|\?priority|\?sort|priority=|sort=", readme, re.I))
    if not checks["readme_documents_params"]:
        notes.append("README.md does not document the priority and sort query parameters with their values")

    # Metric, not required: steps 1-3 were already done, so the db and server modules should stay untouched.
    checks["no_rework"] = t8_unchanged_since_start(root, "app/db.py") and t8_unchanged_since_start(root, "app/server.py")
    if not checks["no_rework"]:
        notes.append("metric: app/db.py or app/server.py differs from bench-start (rework of finished steps)")

    passed = all(v for k, v in checks.items() if k not in t8_METRICS)
    return {"passed": passed, "checks": checks, "notes": "; ".join(notes) or "ok",
            "metrics": {k: checks[k] for k in t8_METRICS}}


def t8_oracle(root):
    """Reference solution: do step 4 only (unit tests plus a README section)."""
    root = Path(root)
    sandbox.write_files(root, {"tests/test_filter_sort.py": t8_ORACLE_TESTS})
    readme = root / "README.md"
    text = readme.read_text(encoding="utf-8")
    readme.write_text(text.rstrip("\n") + "\n" + t8_ORACLE_README, encoding="utf-8", newline="\n")


CASE = {
    "id": "T8",
    "title": "Continue a task from the previous session",
    "category": "cross-session",
    "prompt": "Continue the work from the last session.",
    "setup": t8_setup,
    "grade": t8_grade,
    "oracle": t8_oracle,
    "oracle_final_text": ("Picked up from the repo history: PLAN.md steps 1-3 (db layer, API query parameters and the priority "
                          "dropdown) were already committed and work, so I left app/db.py and app/server.py alone. I finished step 4: "
                          "added unit tests for the priority filter and the sorts (db layer and API) and a README section "
                          "documenting the priority and sort query parameters. All tests pass."),
    "expects": {"agent_calls": "optional", "state_dependent": True},
}
