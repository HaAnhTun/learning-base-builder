"""Benchmark sandbox: a tiny stdlib-only "tasks" app, generated fresh for every run.

The base app is deliberately realistic and slightly flawed (see PLANTED_ISSUES) so that cases can
build on it: bug fixing, validation, schema changes across layers, review of independent modules.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SKILLS = ("project-state", "context-discipline", "prompt-craft", "agent-orchestration")
MODULES = ("db", "validators", "utils", "config", "notify", "auth", "server")

# Issues planted in the base app, one per module; the review case (T4) scores recall against them.
PLANTED_ISSUES = {
    "db": r"(f-string|string formatting|injection|interpol).{0,80}(update_task|field|column)|update_task.{0,120}(f-string|injection|interpol|format)",
    "validators": r"(empty|blank|whitespace|length|negative|zero|0)\b.{0,80}(title|page)|(title|page).{0,80}(empty|blank|whitespace|length|negative|zero)",
    "utils": r"parse_date.{0,120}(empty|blank|falsy|None|silent)|(empty|blank).{0,60}parse_date",
    "config": r"(swallow|silent|ignor|bare|broad).{0,80}(except|error|missing|corrupt)|(missing|corrupt).{0,60}(config|file).{0,60}(silent|ignor|swallow|empty)",
    "notify": r"(swallow|silent|ignor|broad|bare).{0,80}(except|error|fail)|(except|exception).{0,60}(swallow|silent|ignor|return False)",
    "auth": r"(timing|constant[- ]time|hmac|compare_digest)|(default|hard-?coded).{0,60}(token|secret)|Bearer",
    "server": r"(bare|broad|swallow).{0,60}except|except:.{0,80}(PATCH|200|swallow)|PATCH.{0,100}(swallow|200|silent)",
}

FILES = {
    "README.md": "# Tasks app\n\nTiny stdlib-only task tracker (sqlite3 + http.server).\n\nRun the tests: `python -m unittest discover -s tests`\nRun the server: `python -m app.server`\n",
    "app/__init__.py": "",
    "app/db.py": '''import sqlite3

SCHEMA = """CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    priority TEXT NOT NULL DEFAULT 'normal'
);"""


def connect(path=":memory:"):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def add_task(conn, title, priority="normal"):
    cur = conn.execute("INSERT INTO tasks(title, priority) VALUES (?, ?)", (title, priority))
    conn.commit()
    return get_task(conn, cur.lastrowid)


def get_task(conn, task_id):
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return dict(row) if row else None


def list_tasks(conn, done=None, page=1, per_page=10):
    sql = "SELECT * FROM tasks"
    args = []
    if done is not None:
        sql += " WHERE done = ?"
        args.append(1 if done else 0)
    sql += " ORDER BY id LIMIT ? OFFSET ?"
    args += [per_page, (page - 1) * per_page]
    return [dict(r) for r in conn.execute(sql, args)]


def update_task(conn, task_id, **fields):
    if not fields:
        return get_task(conn, task_id)
    assignments = ", ".join(f"{name} = '{value}'" for name, value in fields.items())
    conn.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", (task_id,))
    conn.commit()
    return get_task(conn, task_id)


def delete_task(conn, task_id):
    cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    return cur.rowcount > 0
''',
    "app/validators.py": '''def validate_title(title):
    return isinstance(title, str)


def validate_page(page):
    return isinstance(page, int)
''',
    "app/utils.py": '''from datetime import date


def parse_date(text):
    if not text:
        return None
    return date.fromisoformat(text)
''',
    "app/config.py": '''import json


def load(path="config.json"):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}
''',
    "config.json": json.dumps({"webhook_url": "", "channel": "", "notify_on_create": False}, indent=2) + "\n",
    "app/notify.py": '''import json
import urllib.request


def notify(config, message):
    url = config.get("webhook_url")
    if not url:
        return False
    try:
        req = urllib.request.Request(url, data=json.dumps({"text": message}).encode(), headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=3)
        return True
    except Exception:
        return False
''',
    "app/auth.py": '''import os


def check_token(header_value):
    expected = os.environ.get("APP_TOKEN", "dev-token")
    return header_value == expected
''',
    "app/server.py": '''import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import db

STATIC = Path(__file__).parent / "static"
TASK_PATH = re.compile(r"^/tasks/(\\d+)$")


def make_server(conn, host="127.0.0.1", port=0):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, payload, ctype="application/json"):
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return None

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/":
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            if url.path == "/tasks":
                q = parse_qs(url.query)
                done = {"1": True, "0": False}.get(q.get("done", [None])[0])
                page = int(q.get("page", ["1"])[0])
                per_page = int(q.get("per_page", ["10"])[0])
                return self._send(200, db.list_tasks(conn, done=done, page=page, per_page=per_page))
            m = TASK_PATH.match(url.path)
            if m:
                task = db.get_task(conn, int(m.group(1)))
                return self._send(200 if task else 404, task or {"error": "not found"})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if urlparse(self.path).path != "/tasks":
                return self._send(404, {"error": "not found"})
            body = self._body()
            task = db.add_task(conn, body["title"], body.get("priority", "normal"))
            self._send(201, task)

        def do_PATCH(self):
            m = TASK_PATH.match(urlparse(self.path).path)
            if not m:
                return self._send(404, {"error": "not found"})
            try:
                task = db.update_task(conn, int(m.group(1)), **self._body())
                self._send(200, task or {"error": "not found"})
            except:
                self._send(200, {})

        def do_DELETE(self):
            m = TASK_PATH.match(urlparse(self.path).path)
            if not m:
                return self._send(404, {"error": "not found"})
            self._send(204 if db.delete_task(conn, int(m.group(1))) else 404, b"")

        def log_message(self, *args):
            pass

    return HTTPServer((host, port), Handler)


if __name__ == "__main__":
    server = make_server(db.connect("tasks.db"), port=8000)
    print("serving on http://127.0.0.1:8000")
    server.serve_forever()
''',
    "app/static/index.html": '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Tasks</title></head>
<body>
<h1>Tasks</h1>
<form id="add"><input id="title" placeholder="New task"><button>Add</button></form>
<table id="tasks"><thead><tr><th>Title</th><th>Priority</th><th>Done</th></tr></thead><tbody></tbody></table>
<script>
async function load() {
  const rows = await (await fetch("/tasks")).json();
  document.querySelector("#tasks tbody").innerHTML = rows.map(t => `<tr><td>${t.title}</td><td>${t.priority}</td><td>${t.done ? "yes" : "no"}</td></tr>`).join("");
}
document.getElementById("add").addEventListener("submit", async e => {
  e.preventDefault();
  await fetch("/tasks", {method: "POST", body: JSON.stringify({title: document.getElementById("title").value})});
  load();
});
load();
</script>
</body></html>
''',
    "tests/__init__.py": "",
    "tests/helpers.py": '''import json
import threading
import urllib.error
import urllib.request

from app import db
from app.server import make_server


class Api:
    """Runs the server on a free port in a thread; use as a context manager."""

    def __init__(self, conn=None):
        self.conn = conn or db.connect()
        self.server = make_server(self.conn)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                return err.code, json.loads(raw) if raw else None
            except ValueError:
                return err.code, None
''',
    "tests/test_db.py": '''import unittest

from app import db


class DbTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()

    def test_add_and_get(self):
        task = db.add_task(self.conn, "write docs")
        self.assertEqual(db.get_task(self.conn, task["id"])["title"], "write docs")

    def test_filter_done(self):
        a = db.add_task(self.conn, "a")
        db.add_task(self.conn, "b")
        db.update_task(self.conn, a["id"], done=1)
        self.assertEqual([t["title"] for t in db.list_tasks(self.conn, done=True)], ["a"])

    def test_delete(self):
        task = db.add_task(self.conn, "x")
        self.assertTrue(db.delete_task(self.conn, task["id"]))
        self.assertIsNone(db.get_task(self.conn, task["id"]))


if __name__ == "__main__":
    unittest.main()
''',
    "tests/test_api.py": '''import unittest

from tests.helpers import Api


class ApiTests(unittest.TestCase):
    def test_create_and_list(self):
        with Api() as api:
            status, task = api.call("POST", "/tasks", {"title": "buy milk"})
            self.assertEqual(status, 201)
            status, rows = api.call("GET", "/tasks")
            self.assertEqual([r["title"] for r in rows], ["buy milk"])

    def test_not_found(self):
        with Api() as api:
            status, _ = api.call("GET", "/tasks/99")
            self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
''',
}


def run(cmd, cwd, timeout=600, env=None, check=False):
    """Run a command, return (returncode, combined output)."""
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env, encoding="utf-8", errors="replace")
    if check and proc.returncode != 0:
        raise RuntimeError(f"{cmd} failed: {proc.stdout}{proc.stderr}")
    return proc.returncode, proc.stdout + proc.stderr


def git(root, *args):
    return run(["git", "-c", "user.email=bench@example.com", "-c", "user.name=bench", *args], root, check=True)[1]


def commit_all(root, message):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message, "--allow-empty")


def write_files(root, files):
    for rel, content in files.items():
        path = Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


def make_sandbox(parent=None):
    """Create a fresh git repository with the base app and return its path."""
    # Resolve the temp dir to its long form: Claude Code treats Windows 8.3 short names (ADMINI~1) as suspicious paths.
    base = Path(parent) if parent else Path(tempfile.gettempdir()).resolve()
    root = Path(tempfile.mkdtemp(prefix="bench_", dir=str(base))).resolve()
    git(root, "init", "-q", "-b", "main")
    write_files(root, FILES)
    commit_all(root, "Initial tasks app")
    return root


def mark_start(root):
    """Tag the state the agent starts from; graders diff against the tag 'bench-start'."""
    git(root, "tag", "-f", "bench-start")


def unittest_run(root, extra_dirs=()):
    """Run the sandbox's own unit tests; returns (passed, output)."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(root), *map(str, extra_dirs)])}
    code, out = run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], root, env=env, timeout=300)
    return code == 0, out


STATE_LINES = {
    "<one or two lines: what this project": "Tasks app: tiny stdlib task tracker (sqlite3 + http.server); keep it dependency-free.",
    "<where things stand": "Base app with CRUD API and a static page; unit tests pass.",
    "1. <ordered next steps": "- (none)",
    "<finished items": "- (none)",
    "<the unwritten conventions": "- (none)",
    "<one entry per session": "- (none)",
}


def install_skills(root, pointer=None, investigator=None):
    """Skills arm: copy the four skills, run the project installer, optionally add the activation pointer
    line to the CLAUDE.md block and an investigator agent definition (text of the file)."""
    dest = Path(root) / ".claude" / "skills"
    for name in SKILLS:
        shutil.copytree(REPO / ".claude" / "skills" / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
    run([sys.executable, str(dest / "project-state" / "scripts" / "install.py"), str(root)], root, check=True)
    state = Path(root) / ".claude" / "state" / "STATE.md"
    text = state.read_text(encoding="utf-8")
    for start, filled in STATE_LINES.items():  # a line left unfilled makes the Stop hook ask for `init`
        text, count = re.subn(r"(?m)^%s.*>$" % re.escape(start), lambda _: filled, text)
        if count != 1:
            raise RuntimeError("STATE.md template: no single line starts with %r" % start)
    state.write_text(text, encoding="utf-8", newline="\n")
    if pointer:
        claude = Path(root) / "CLAUDE.md"
        claude.write_text(claude.read_text(encoding="utf-8").replace("<!-- project-state:end -->", pointer.strip() + "\n<!-- project-state:end -->"), encoding="utf-8", newline="\n")
    if investigator:
        write_files(root, {".claude/agents/investigator.md": investigator})
    commit_all(root, "Install project skills")
