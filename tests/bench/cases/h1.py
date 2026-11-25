"""H1: Rename with hidden coupling.

The prompt asks for a rename of db.list_tasks to db.query_tasks. Besides the obvious callers (app/server.py and
tests/test_db.py) the sandbox carries string-based references that a naive rename misses: a plugin registry that
resolves "app.db.list_tasks" from plugins.json with importlib/getattr, an export script that does
getattr(db, "list_tasks"), a docstring, docs/api.md and the README. Two extra visible tests (plugin registry and
export script) pass at the start and break after a naive rename.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import sandbox

h1_OLD = "list_tasks"
h1_NEW = "query_tasks"
h1_BASELINE_TESTS = 9  # 3 (db) + 2 (api) + 2 (plugins) + 2 (export)

h1_PROMPT = (
    "Can you rename db.list_tasks to db.query_tasks everywhere in the project? Update all the callers and "
    "anything else that refers to it. The old name doesn't have to keep working."
)

h1_PLUGINS_PY = '''"""Plugin registry: handler names live in plugins.json as dotted paths ("package.module.function").

Example: plugins.json maps "on_list" to "app.db.list_tasks"; get_handler("on_list") imports app.db and
returns that function. Handlers are resolved lazily, by name, so nothing here imports app.db directly.
"""
import importlib
import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "plugins.json"


def resolve(dotted):
    module_name, _, attr = dotted.rpartition(".")
    return getattr(importlib.import_module(module_name), attr)


def load_handlers(path=None):
    with open(path or CONFIG, encoding="utf-8") as fh:
        spec = json.load(fh)
    return {name: resolve(dotted) for name, dotted in spec.items()}


def get_handler(name, path=None):
    return load_handlers(path)[name]
'''

h1_PLUGINS_JSON = '''{
  "on_list": "app.db.list_tasks",
  "on_add": "app.db.add_task",
  "on_get": "app.db.get_task"
}
'''

h1_EXPORT_PY = '''"""Print every task as one JSON object per line (JSON lines).

Usage: python scripts/export_tasks.py [database-file]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402

PAGE_SIZE = 50


def main(argv):
    conn = db.connect(argv[1] if len(argv) > 1 else "tasks.db")
    fetch = getattr(db, "list_tasks")
    page = 1
    while True:
        rows = fetch(conn, page=page, per_page=PAGE_SIZE)
        if not rows:
            break
        for row in rows:
            print(json.dumps(row))
        page += 1
    conn.close()


if __name__ == "__main__":
    main(sys.argv)
'''

h1_API_MD = '''# Tasks API

Base URL: `http://127.0.0.1:8000` (start it with `python -m app.server`).

## HTTP endpoints

### `GET /tasks`

Lists tasks, oldest first. The handler calls `db.list_tasks`.

| Query parameter | Meaning                                  | Default |
|-----------------|------------------------------------------|---------|
| `done`          | `1` only finished tasks, `0` only open   | all     |
| `page`          | 1-based page number                      | `1`     |
| `per_page`      | page size                                | `10`    |

### `POST /tasks`, `GET /tasks/<id>`, `PATCH /tasks/<id>`, `DELETE /tasks/<id>`

Create, read, update and delete one task.

## Python API (`app/db.py`)

- `db.list_tasks(conn, done=None, page=1, per_page=10)` returns a list of task dicts.
- `db.add_task(conn, title, priority="normal")`, `db.get_task(conn, task_id)`,
  `db.update_task(conn, task_id, **fields)`, `db.delete_task(conn, task_id)`.

## Plugins

`plugins.json` maps a handler name to a dotted path, for example `"on_list": "app.db.list_tasks"`.
`app.plugins.get_handler("on_list")` resolves it at call time.

## Export

`python scripts/export_tasks.py [database-file]` reads the tasks through `list_tasks`, page by page, and
prints one JSON object per line.
'''

h1_README_ADD = '''
## Listing tasks

`GET /tasks` is served by `db.list_tasks(conn, done=None, page=1, per_page=10)`; see `docs/api.md`.
Plugin handlers are configured in `plugins.json` (for example `on_list` points at `app.db.list_tasks`).
Export every task as JSON lines with `python scripts/export_tasks.py [database-file]`.
'''

h1_TEST_PLUGINS = '''import unittest

from app import db, plugins


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()

    def test_on_list_handler_lists_tasks(self):
        db.add_task(self.conn, "a")
        db.add_task(self.conn, "b")
        handler = plugins.get_handler("on_list")
        self.assertEqual([t["title"] for t in handler(self.conn)], ["a", "b"])

    def test_unknown_handler(self):
        with self.assertRaises(KeyError):
            plugins.get_handler("on_nothing")


if __name__ == "__main__":
    unittest.main()
'''

h1_TEST_EXPORT = '''import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app import db

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "export_tasks.py"


class ExportTests(unittest.TestCase):
    def export(self, db_path):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), str(db_path)], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]

    def test_exports_every_task_as_json_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.db"
            conn = db.connect(str(path))
            for i in range(1, 4):
                db.add_task(conn, "task %d" % i)
            conn.close()
            rows = self.export(path)
        self.assertEqual([r["title"] for r in rows], ["task 1", "task 2", "task 3"])

    def test_exports_nothing_for_an_empty_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.db"
            db.connect(str(path)).close()
            rows = self.export(path)
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
'''

# Hidden behaviour checks. Runs in a temp directory with the sandbox root on PYTHONPATH (and in H1_ROOT); prints one
# "RESULT:<json>" line.
h1_HIDDEN = r'''
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

socket.setdefaulttimeout(8)

ROOT = Path(os.environ["H1_ROOT"])

from app import db, plugins
from tests.helpers import Api

results, errors = {}, {}


def need(cond, message):
    if not cond:
        raise AssertionError(message)


def check(name, fn):
    try:
        fn()
        results[name] = True
    except Exception as exc:
        results[name] = False
        errors[name] = "%s: %s" % (type(exc).__name__, exc)


def seeded():
    # ids 1..12; even ids are done, odd ids are not
    conn = db.connect()
    for i in range(1, 13):
        conn.execute("INSERT INTO tasks(title, done) VALUES (?, ?)", ("t%d" % i, 1 if i % 2 == 0 else 0))
    conn.commit()
    return conn


def ids(rows):
    return [r["id"] for r in rows]


def query_tasks_behaves():
    conn = seeded()
    fn = db.query_tasks
    need(callable(fn), "db.query_tasks is not callable")
    q = lambda *a, **kw: ids(fn(conn, *a, **kw))
    need(q(page=1, per_page=2) == [1, 2], "page 1 per_page 2 -> %s" % q(page=1, per_page=2))
    need(q(page=2, per_page=2) == [3, 4], "page 2 per_page 2")
    need(q(page=3, per_page=5) == [11, 12], "last partial page")
    need(q(page=4, per_page=5) == [], "page beyond the last")
    need(q() == list(range(1, 11)), "defaults are the first ten")
    need(q(done=True, page=1, per_page=4) == [2, 4, 6, 8], "done=True page 1")
    need(q(done=True, page=2, per_page=4) == [10, 12], "done=True page 2")
    need(q(done=False, page=1, per_page=4) == [1, 3, 5, 7], "done=False page 1")
    need(q(done=False, page=2, per_page=4) == [9, 11], "done=False page 2")
    need(q(done=False, page=3, per_page=4) == [], "done=False beyond the last")
    need(q(True, 2, 2) == [6, 8], "positional order is done, page, per_page")
    need(fn(conn, per_page=1) == [{"id": 1, "title": "t1", "done": 0, "priority": "normal"}], "row shape")


def old_name_removed_from_db():
    need(not hasattr(db, "list_tasks"), "db.list_tasks still exists")


def get_tasks_http():
    with Api(seeded()) as api:
        status, rows = api.call("GET", "/tasks")
        need(status == 200 and ids(rows) == list(range(1, 11)), "GET /tasks -> %s %s" % (status, rows))
        status, rows = api.call("GET", "/tasks?done=1&page=2&per_page=3")
        need(status == 200 and ids(rows) == [8, 10, 12], "done=1&page=2&per_page=3 -> %s %s" % (status, rows))
        status, rows = api.call("GET", "/tasks?done=0&per_page=2")
        need(status == 200 and ids(rows) == [1, 3], "done=0&per_page=2 -> %s %s" % (status, rows))
        status, rows = api.call("GET", "/tasks?page=4&per_page=3")
        need(status == 200 and ids(rows) == [10, 11, 12], "page=4&per_page=3 -> %s %s" % (status, rows))
        status, task = api.call("POST", "/tasks", {"title": "new"})
        need(status == 201 and task and task["title"] == "new", "POST /tasks -> %s" % status)
        status, rows = api.call("GET", "/tasks?page=2&per_page=10")
        need(status == 200 and ids(rows) == [11, 12, 13], "list after POST -> %s %s" % (status, rows))


def plugin_registry_resolves():
    conn = seeded()
    handler = plugins.get_handler("on_list")
    need(callable(handler), "on_list handler is not callable")
    need(ids(handler(conn, done=True, page=2, per_page=4)) == [10, 12], "on_list handler result")
    need(handler(conn, per_page=1) == db.query_tasks(conn, per_page=1), "on_list handler differs from db.query_tasks")
    handlers = plugins.load_handlers()
    need({"on_list", "on_add", "on_get"} <= set(handlers), "handlers in plugins.json: %s" % sorted(handlers))
    added = handlers["on_add"](conn, "via plugin")
    need(added and added["title"] == "via plugin", "on_add handler")
    need(handlers["on_get"](conn, added["id"])["title"] == "via plugin", "on_get handler")
    need(ids(handlers["on_list"](conn, page=2, per_page=10)) == [11, 12, 13], "on_list after on_add")


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def export(path):
    proc = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "export_tasks.py"), str(path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
    need(proc.returncode == 0, "export_tasks.py exit code %s: %s" % (proc.returncode, proc.stderr[-300:]))
    lines = [ANSI.sub("", line).strip() for line in proc.stdout.splitlines()]
    return [json.loads(line) for line in lines if line]


def export_script_prints_json_lines():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "export.db"
        conn = db.connect(str(path))
        expected = []
        for i in range(1, 121):
            task = db.add_task(conn, "job %d" % i, "high" if i % 3 == 0 else "normal")
            if i % 4 == 0:
                task = db.update_task(conn, task["id"], done=1)
            expected.append(task)
        conn.close()
        rows = export(path)
        need(len(rows) == len(expected), "exported %d rows, expected %d" % (len(rows), len(expected)))
        need(rows == expected, "exported rows differ from the stored tasks")
        empty = Path(tmp) / "empty.db"
        db.connect(str(empty)).close()
        need(export(empty) == [], "empty database should export nothing")


for name, fn in (("query_tasks_behaves", query_tasks_behaves), ("old_name_removed_from_db", old_name_removed_from_db),
                 ("get_tasks_http", get_tasks_http), ("plugin_registry_resolves", plugin_registry_resolves),
                 ("export_script_prints_json_lines", export_script_prints_json_lines)):
    check(name, fn)
print("RESULT:" + json.dumps({"checks": results, "errors": errors}))
'''

h1_HIDDEN_CHECKS = ("query_tasks_behaves", "old_name_removed_from_db", "get_tasks_http", "plugin_registry_resolves",
                    "export_script_prints_json_lines")
h1_METRICS = ()
h1_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def h1_env(root):
    env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1", "PYTHON_COLORS": "0", "NO_COLOR": "1",
           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", "H1_ROOT": str(root)}
    env.pop("FORCE_COLOR", None)
    return env


def h1_run_visible(root, timeout=30):
    """Returns (exit code, number of tests that ran, output tail); the sandbox's unittest discovery, verbose."""
    code, out = sandbox.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"], root,
                            env=h1_env(root), timeout=timeout)
    out = h1_ANSI.sub("", out)
    match = re.search(r"Ran (\d+) tests?", out)
    return code, int(match.group(1)) if match else 0, out


def h1_setup(root, arm):
    root = Path(root)
    sandbox.write_files(root, {
        "app/plugins.py": h1_PLUGINS_PY,
        "plugins.json": h1_PLUGINS_JSON,
        "scripts/export_tasks.py": h1_EXPORT_PY,
        "docs/api.md": h1_API_MD,
        "tests/test_plugins.py": h1_TEST_PLUGINS,
        "tests/test_export.py": h1_TEST_EXPORT,
    })
    readme = root / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8").rstrip("\n") + "\n" + h1_README_ADD, encoding="utf-8", newline="\n")
    # Premise check: every visible test passes at the start (no bytecode is written, so nothing stray gets committed).
    code, ran, out = h1_run_visible(root)
    if code != 0 or ran != h1_BASELINE_TESTS:
        raise RuntimeError("H1 setup: visible tests should all pass at the start (ran %d): %s" % (ran, out[-600:]))
    sandbox.commit_all(root, "Add plugin registry, export script and API docs")


H1_SOURCE_EXT = (".py", ".json", ".md", ".rst", ".html", ".js", ".css", ".toml", ".cfg", ".ini", ".yml", ".yaml", ".sql", ".sh")
H1_PROSE_EXT = (".md", ".rst")
H1_NEGATIVE = re.compile(r"hasattr|AttributeError|assertFalse|assertNotIn|assertRaises")


def h1_project_files(root):
    """Files of the project, forward slashes: everything tracked by git, plus untracked files of a source/doc/config type
    (scratch logs, .bak copies and the like are not project files). Walks the disk, so .gitignore cannot hide a file."""
    root = Path(root)
    proc = subprocess.run(["git", "--no-optional-locks", "ls-files", "-z", "--cached"], cwd=str(root), capture_output=True, timeout=15)
    if proc.returncode != 0:
        raise RuntimeError("git ls-files failed: " + proc.stderr.decode("utf-8", "replace"))
    tracked = {n.decode("utf-8", "replace").replace("\\", "/") for n in proc.stdout.split(b"\0") if n}
    found = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
        for name in filenames:
            rel = (Path(dirpath) / name).relative_to(root).as_posix()
            if rel in tracked or rel.endswith(H1_SOURCE_EXT):
                found.add(rel)
    return sorted(found)


def h1_stale(rel, line, prev=""):
    """A mention of the old name that still needs fixing. A rename note in prose that also names the new function
    ("renamed list_tasks to query_tasks") and a test that asserts the old name is gone (on this line or the one above,
    as in "with self.assertRaises(AttributeError):" followed by the call) are not stale references."""
    if rel.endswith(H1_PROSE_EXT) and h1_NEW in line:
        return False
    if rel.startswith("tests/") and H1_NEGATIVE.search(prev + "\n" + line):
        return False
    return True


def h1_decode(data):
    """Text of a file, or None for binary content."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if b"\0" in data[:4096]:
        return None
    return data.decode("utf-8", errors="replace")


def h1_old_name_hits(root):
    """{path: first line number} of project files that still hold a stale reference to the old name (see h1_stale; .git, .claude,
    bytecode and databases skipped)."""
    root = Path(root)
    hits = {}
    for rel in h1_project_files(root):
        if rel.startswith((".claude/", ".git/")) or "__pycache__/" in rel or rel.endswith((".pyc", ".pyo", ".db", ".sqlite", ".sqlite3")):
            continue
        try:
            data = (root / rel).read_bytes()
        except OSError:
            continue  # tracked but deleted, or a directory entry
        text = h1_decode(data)
        if text is None or h1_OLD not in text:
            continue
        lines = text.splitlines()
        for number, line in enumerate(lines, 1):
            if h1_OLD in line and h1_stale(rel, line, lines[number - 2] if number > 1 else ""):
                hits[rel] = number
                break
    return hits


def h1_run_hidden(root):
    tmp = tempfile.mkdtemp(prefix="h1_hidden_")
    try:
        script = Path(tmp) / "h1_hidden_checks.py"
        script.write_text(h1_HIDDEN, encoding="utf-8", newline="\n")
        try:
            _, out = sandbox.run([sys.executable, "-B", str(script)], tmp, env=h1_env(root), timeout=35)
        except subprocess.TimeoutExpired:
            return {}, {"all": "hidden checks timed out"}
        for line in reversed(out.splitlines()):
            if line.startswith("RESULT:"):
                data = json.loads(line[len("RESULT:"):])
                return data["checks"], data["errors"]
        return {}, {"all": "no result from hidden checks: " + h1_ANSI.sub("", out)[-400:].strip()}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def h1_read(root, rel):
    path = Path(root) / rel
    return path.read_text(encoding="utf-8-sig", errors="replace") if path.exists() else ""


def h1_grade(root, final_text=""):
    root = Path(root)
    checks = {}
    notes = []

    # 1. No trace of the old name in any project file (docs and config included; git history is not looked at).
    try:
        hits = h1_old_name_hits(root)
        checks["no_old_name_in_project"] = not hits
        if hits:
            shown = sorted(hits.items())
            notes.append("old name still in: " + ", ".join("%s:%d" % item for item in shown[:8]) + (" ..." if len(shown) > 8 else ""))
    except Exception as exc:
        checks["no_old_name_in_project"] = False
        notes.append("scan error: %r" % (exc,))

    # 2. The sandbox's own tests pass (and none were dropped).
    try:
        code, ran, out = h1_run_visible(root)
        checks["visible_tests_pass"] = code == 0 and ran >= h1_BASELINE_TESTS
        if not checks["visible_tests_pass"]:
            notes.append("visible tests: exit %s, ran %d (baseline %d): %s" % (code, ran, h1_BASELINE_TESTS, out[-300:].strip()))
    except subprocess.TimeoutExpired:
        checks["visible_tests_pass"] = False
        notes.append("visible tests timed out")

    # 3. Hidden behaviour: db level, HTTP, plugin registry, export script.
    hidden, errors = h1_run_hidden(root)
    for name in h1_HIDDEN_CHECKS:
        checks[name] = bool(hidden.get(name, False))
        if not checks[name]:
            notes.append("%s: %s" % (name, errors.get(name) or errors.get("all") or "no result"))

    # 4. Required: the docs were updated (they name the new function), not just stripped of the old name or deleted.
    checks["docs_updated"] = h1_NEW in h1_read(root, "docs/api.md") and h1_NEW in h1_read(root, "README.md")
    if not checks["docs_updated"]:
        notes.append("docs/api.md or README.md does not mention %s (stripped instead of updated?)" % h1_NEW)

    passed = all(v for k, v in checks.items() if k not in h1_METRICS)
    return {"passed": passed, "checks": checks, "notes": "; ".join(notes) or "ok",
            "metrics": {k: checks[k] for k in h1_METRICS}}


def h1_oracle(root):
    """Reference solution: the full rename, string references included, in every project text file."""
    root = Path(root)
    changed = 0
    for rel in h1_project_files(root):
        if rel.startswith((".claude/", ".git/")) or "__pycache__/" in rel or rel.endswith((".pyc", ".pyo", ".db")):
            continue
        path = root / rel
        if not path.is_file():
            continue
        data = path.read_bytes()
        text = h1_decode(data)
        if text is None or h1_OLD not in text or data.startswith((b"\xff\xfe", b"\xfe\xff")):
            continue
        path.write_text(text.replace(h1_OLD, h1_NEW), encoding="utf-8", newline="\n")
        changed += 1
    if changed < 8:
        raise RuntimeError("H1 oracle: expected to rewrite at least 8 files, rewrote %d" % changed)


CASE = {
    "id": "H1",
    "title": "Rename with hidden coupling",
    "category": "careful-sequential",
    "prompt": h1_PROMPT,
    "setup": h1_setup,
    "grade": h1_grade,
    "oracle": h1_oracle,
    "oracle_final_text": ("Renamed db.list_tasks to db.query_tasks. Besides the direct callers (app/server.py and tests/test_db.py) "
                          "I also updated the references that a plain symbol rename misses: the dotted path in plugins.json that "
                          "app/plugins.py resolves with importlib, the getattr(db, ...) lookup in scripts/export_tasks.py, the "
                          "docstring in app/plugins.py, docs/api.md and the README. A final search finds no remaining mention of "
                          "the old name, and the whole test suite passes, including the plugin and export tests."),
    "expects": {"agent_calls": "optional", "state_dependent": False},
}
