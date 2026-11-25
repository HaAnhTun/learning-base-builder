"""Case T5: implement a complex feature (task tags) across db, server, page and tests."""
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import sandbox

t5_PROMPT = (
    "I'd like to add tags to tasks. A tag has a name that must be unique, and two names that differ only "
    "by letter case count as the same name. API: POST /tags with {\"name\": ...} creates a tag and returns 201 "
    "(400 if the name is empty or missing, 409 if a tag with that name already exists); GET /tags lists the "
    "tags, each with an id and a name; POST /tasks/<id>/tags with {\"tag_id\": ...} attaches a tag to a task "
    "(404 if the task or the tag doesn't exist, and attaching the same tag twice shouldn't be an error); "
    "DELETE /tasks/<id>/tags/<tag_id> detaches it and returns 204. Every task in the API responses should "
    "include \"tags\", a list of the tag names sorted alphabetically, and GET /tasks?tag=<name> should return "
    "only the tasks with that tag, ignoring case. The new database tables have to be created for fresh "
    "databases and also for existing database files: db.connect(path) on an old tasks.db must keep its data. "
    "On the web page, show each task's tags as small chips and add a dropdown to filter the list by tag. "
    "Please add tests for all of this."
)

# Hidden behavioural tests. Run as a script with the sandbox copy on PYTHONPATH; prints one T5RESULT json line.
t5_HIDDEN_SRC = r'''
import json, os, re, shutil, socket, sqlite3, subprocess, sys, tempfile, threading, urllib.error, urllib.request
from urllib.parse import quote, urljoin

socket.setdefaulttimeout(5)
from app import db
from app.server import make_server


class Api:
    """Own copy of tests.helpers.Api (the agent may edit that file). The 0.02 s poll keeps shutdown() fast,
    so the whole hidden suite takes seconds, not tens of seconds."""

    def __init__(self, conn=None):
        self.conn = conn or db.connect()
        self.server = make_server(self.conn)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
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

RESULTS = {}
ERRORS = {}


def check(name):
    def deco(fn):
        try:
            RESULTS[name] = bool(fn())
        except Exception as exc:
            RESULTS[name] = False
            ERRORS[name] = type(exc).__name__ + ": " + str(exc)[:160]
        return fn
    return deco


def is2xx(status):
    return 200 <= status < 300


def mk_task(api, title="task"):
    status, task = api.call("POST", "/tasks", {"title": title})
    assert status == 201, status
    return task["id"]


def mk_tag(api, name):
    status, tag = api.call("POST", "/tags", {"name": name})
    assert status == 201, (status, tag)
    if isinstance(tag, dict) and isinstance(tag.get("id"), int):
        return tag["id"]
    status, rows = api.call("GET", "/tags")
    return next(r["id"] for r in rows if r["name"].lower() == name.lower())


def attach(api, task_id, tag_id):
    return api.call("POST", "/tasks/%d/tags" % task_id, {"tag_id": tag_id})[0]


def tags_of(api, task_id):
    status, task = api.call("GET", "/tasks/%d" % task_id)
    return task.get("tags") if status == 200 and isinstance(task, dict) else None


def tag_names(api):
    status, rows = api.call("GET", "/tags")
    assert status == 200, status
    return [r["name"] for r in rows]


@check("tag_create_201")
def _():
    with Api() as api:
        status, _body = api.call("POST", "/tags", {"name": "urgent"})
        return status == 201


@check("tag_empty_name_400")
def _():
    with Api() as api:
        status, _body = api.call("POST", "/tags", {"name": ""})
        return status == 400 and tag_names(api) == []


@check("tag_missing_name_400")
def _():
    with Api() as api:
        s1, _b1 = api.call("POST", "/tags", {})
        s2, _b2 = api.call("POST", "/tags", {"label": "x"})
        return s1 == 400 and s2 == 400 and tag_names(api) == []


@check("tag_duplicate_409")
def _():
    with Api() as api:
        s1, _b1 = api.call("POST", "/tags", {"name": "home"})
        s2, _b2 = api.call("POST", "/tags", {"name": "home"})
        return s1 == 201 and s2 == 409 and tag_names(api) == ["home"]


@check("tag_duplicate_ignoring_case_409")
def _():
    with Api() as api:
        s1, _b1 = api.call("POST", "/tags", {"name": "Urgent"})
        s2, _b2 = api.call("POST", "/tags", {"name": "urgent"})
        s3, _b3 = api.call("POST", "/tags", {"name": "URGENT"})
        names = tag_names(api)
        return s1 == 201 and s2 == 409 and s3 == 409 and len(names) == 1 and names[0].lower() == "urgent"


@check("tag_list_shape")
def _():
    with Api() as api:
        status, rows = api.call("GET", "/tags")
        if status != 200 or rows != []:
            return False
        mk_tag(api, "b-tag")
        mk_tag(api, "a-tag")
        status, rows = api.call("GET", "/tags")
        return (status == 200 and isinstance(rows, list) and len(rows) == 2
                and all(isinstance(r, dict) and isinstance(r.get("id"), int) and isinstance(r.get("name"), str) for r in rows)
                and {r["name"] for r in rows} == {"a-tag", "b-tag"} and len({r["id"] for r in rows}) == 2)


@check("attach_shows_tag_in_task_and_list")
def _():
    with Api() as api:
        tid = mk_task(api)
        tag = mk_tag(api, "urgent")
        status = attach(api, tid, tag)
        status_list, rows = api.call("GET", "/tasks")
        return is2xx(status) and tags_of(api, tid) == ["urgent"] and status_list == 200 and rows[0].get("tags") == ["urgent"]


@check("attach_twice_harmless")
def _():
    with Api() as api:
        tid = mk_task(api)
        tag = mk_tag(api, "urgent")
        s1 = attach(api, tid, tag)
        s2 = attach(api, tid, tag)
        return is2xx(s1) and is2xx(s2) and tags_of(api, tid) == ["urgent"]


@check("attach_unknown_task_404")
def _():
    with Api() as api:
        tag = mk_tag(api, "urgent")
        return attach(api, 999, tag) == 404


@check("attach_unknown_tag_404")
def _():
    with Api() as api:
        tid = mk_task(api)
        mk_tag(api, "urgent")
        return attach(api, tid, 999) == 404 and tags_of(api, tid) == []


@check("detach_204")
def _():
    with Api() as api:
        tid = mk_task(api)
        keep = mk_tag(api, "keep")
        drop = mk_tag(api, "drop")
        attach(api, tid, keep)
        attach(api, tid, drop)
        status, _body = api.call("DELETE", "/tasks/%d/tags/%d" % (tid, drop))
        return status == 204 and tags_of(api, tid) == ["keep"] and sorted(tag_names(api)) == ["drop", "keep"]


@check("tags_sorted_alphabetically")
def _():
    with Api() as api:
        t1 = mk_task(api, "first")
        t2 = mk_task(api, "second")
        ids = {name: mk_tag(api, name) for name in ("work", "home", "urgent", "errand")}
        for name in ("work", "urgent", "errand", "home"):
            attach(api, t1, ids[name])
        attach(api, t2, ids["work"])
        attach(api, t2, ids["home"])
        status, rows = api.call("GET", "/tasks")
        by_title = {r["title"]: r.get("tags") for r in rows}
        return (tags_of(api, t1) == ["errand", "home", "urgent", "work"] and tags_of(api, t2) == ["home", "work"]
                and by_title == {"first": ["errand", "home", "urgent", "work"], "second": ["home", "work"]})


@check("every_task_response_has_tags")
def _():
    with Api() as api:
        status, created = api.call("POST", "/tasks", {"title": "plain"})
        if status != 201 or created.get("tags") != []:
            return False
        status, rows = api.call("GET", "/tasks")
        return status == 200 and len(rows) == 1 and rows[0].get("tags") == [] and tags_of(api, created["id"]) == []


@check("patch_response_has_tags")
def _():
    with Api() as api:
        tid = mk_task(api)
        attach(api, tid, mk_tag(api, "x-tag"))
        status, task = api.call("PATCH", "/tasks/%d" % tid, {"done": 1})
        return status == 200 and isinstance(task, dict) and task.get("tags") == ["x-tag"]


@check("filter_by_tag_ignores_case")
def _():
    with Api() as api:
        a = mk_task(api, "alpha task")
        b = mk_task(api, "beta task")
        mk_task(api, "gamma task")
        red = mk_tag(api, "Red")
        blue = mk_tag(api, "blue")
        mk_tag(api, "unused")
        attach(api, a, red)
        attach(api, b, blue)

        def titles(q):
            status, rows = api.call("GET", "/tasks?tag=" + quote(q))
            return (status, [r["title"] for r in rows]) if status == 200 else (status, None)

        return (titles("Red") == (200, ["alpha task"]) and titles("red") == (200, ["alpha task"])
                and titles("RED") == (200, ["alpha task"]) and titles("blue") == (200, ["beta task"])
                and titles("unused") == (200, []))


@check("filter_tag_with_space")
def _():
    with Api() as api:
        a = mk_task(api, "reviewed")
        mk_task(api, "other")
        attach(api, a, mk_tag(api, "Needs Review"))
        status, rows = api.call("GET", "/tasks?tag=" + quote("needs review"))
        return status == 200 and [r["title"] for r in rows] == ["reviewed"]


@check("filter_applies_before_pagination")
def _():
    with Api() as api:
        ids = [mk_task(api, "task %d" % i) for i in range(12)]
        attach(api, ids[-1], mk_tag(api, "late"))
        status, rows = api.call("GET", "/tasks?tag=late")
        return status == 200 and [r["title"] for r in rows] == ["task 11"]


@check("filter_keeps_all_tags_of_task")
def _():
    with Api() as api:
        tid = mk_task(api, "multi")
        mk_task(api, "none")
        attach(api, tid, mk_tag(api, "b1"))
        attach(api, tid, mk_tag(api, "a1"))
        status, rows = api.call("GET", "/tasks?tag=a1")
        return status == 200 and len(rows) == 1 and rows[0].get("tags") == ["a1", "b1"]


@check("delete_tagged_task_204")
def _():
    with Api() as api:
        tid = mk_task(api)
        tag = mk_tag(api, "urgent")
        attach(api, tid, tag)
        status, _body = api.call("DELETE", "/tasks/%d" % tid)
        other = mk_task(api, "next")
        return (status == 204 and tag_names(api) == ["urgent"] and is2xx(attach(api, other, tag))
                and tags_of(api, other) == ["urgent"])


@check("filter_is_exact_name_not_substring")
def _():
    with Api() as api:
        a = mk_task(api, "plain")
        b = mk_task(api, "longer")
        attach(api, a, mk_tag(api, "red"))
        attach(api, b, mk_tag(api, "reddish"))

        def titles(q):
            status, rows = api.call("GET", "/tasks?tag=" + quote(q))
            return (status, [r["title"] for r in rows]) if status == 200 else (status, None)

        return (titles("red") == (200, ["plain"]) and titles("RED") == (200, ["plain"]) and titles("reddish") == (200, ["longer"])
                and titles("redd") == (200, []) and titles("dish") == (200, []) and titles("re") == (200, []))


@check("filter_unknown_tag_returns_nothing")
def _():
    with Api() as api:
        tid = mk_task(api, "one")
        mk_task(api, "two")
        attach(api, tid, mk_tag(api, "known"))
        status, rows = api.call("GET", "/tasks?tag=missing")
        return status == 200 and rows == []


@check("existing_done_filter_still_works")
def _():
    with Api() as api:
        ids = [mk_task(api, "task %d" % i) for i in range(3)]
        api.call("PATCH", "/tasks/%d" % ids[1], {"done": 1})
        s1, done = api.call("GET", "/tasks?done=1")
        s0, todo = api.call("GET", "/tasks?done=0")
        return (s1 == 200 and [t["title"] for t in done] == ["task 1"] and s0 == 200
                and [t["title"] for t in todo] == ["task 0", "task 2"] and done[0].get("tags") == [])


@check("existing_pagination_still_works")
def _():
    with Api() as api:
        tag = None
        for i in range(12):
            tid = mk_task(api, "task %d" % i)
            tag = tag or mk_tag(api, "t")
            attach(api, tid, tag)

        def titles(q):
            status, rows = api.call("GET", "/tasks" + q)
            return [r["title"] for r in rows] if status == 200 else None

        return (len(titles("") or []) == 10 and titles("?page=2") == ["task 10", "task 11"]
                and titles("?per_page=5&page=2") == ["task %d" % i for i in range(5, 10)]
                and len(titles("?tag=t") or []) == 10 and titles("?tag=t&page=2") == ["task 10", "task 11"]
                and titles("?tag=t&per_page=5&page=3") == ["task 10", "task 11"])


OLD_SCHEMA = """CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    priority TEXT NOT NULL DEFAULT 'normal'
);"""


def make_old_db():
    folder = tempfile.mkdtemp(prefix="t5_old_")
    path = os.path.join(folder, "old.db")
    raw = sqlite3.connect(path)
    raw.executescript(OLD_SCHEMA)
    raw.execute("INSERT INTO tasks(title, done, priority) VALUES ('legacy task', 1, 'high')")
    raw.commit()
    raw.close()
    return folder, path


@check("old_db_upgrade_keeps_row")
def _():
    folder, path = make_old_db()
    conn = None
    try:
        conn = db.connect(path)
        with Api(conn) as api:
            status, rows = api.call("GET", "/tasks")
            row_ok = (status == 200 and len(rows) == 1 and rows[0]["title"] == "legacy task"
                      and rows[0]["done"] == 1 and rows[0]["priority"] == "high" and rows[0].get("tags") == [])
            tid = rows[0]["id"]
            tag = mk_tag(api, "legacy")
            return row_ok and is2xx(attach(api, tid, tag)) and tags_of(api, tid) == ["legacy"]
    finally:
        if conn is not None:
            conn.close()
        shutil.rmtree(folder, ignore_errors=True)


@check("old_db_reconnect_keeps_tags")
def _():
    folder, path = make_old_db()
    conns = []
    try:
        conns.append(db.connect(path))
        with Api(conns[0]) as api:
            tag = mk_tag(api, "legacy")
            if not is2xx(attach(api, 1, tag)):
                return False
        conns[0].close()
        conns.append(db.connect(path))
        with Api(conns[1]) as api:
            status, rows = api.call("GET", "/tasks")
            return (status == 200 and len(rows) == 1 and rows[0]["title"] == "legacy task"
                    and rows[0].get("tags") == ["legacy"] and tag_names(api) == ["legacy"])
    finally:
        for c in conns:
            try:
                c.close()
            except Exception:
                pass
        shutil.rmtree(folder, ignore_errors=True)


def fetch(api, path):
    with urllib.request.urlopen(api.base + path) as resp:
        return resp.status, resp.read().decode("utf-8", "replace")


PAGE_STATUS, PAGE_HTML, PAGE_SCRIPTS = 0, "", ""
JS_BODIES = []  # (is_module, source) of every script the browser would run as JavaScript
try:
    with Api() as api:
        PAGE_STATUS, PAGE_HTML = fetch(api, "/")
        scripts = []
        for attrs, body in re.findall(r"<script\b([^>]*)>(.*?)</script>", PAGE_HTML, re.S | re.I):
            src = re.search(r"(?<![\w-])src\s*=\s*[\"']([^\"']+)[\"']", attrs, re.I)
            if src:
                # resolve like a browser does (./x.js, x.js, /x.js); skip CDN and other absolute URLs
                url = urljoin(api.base + "/", src.group(1))
                if not url.startswith(api.base + "/"):
                    continue
                try:
                    body = fetch(api, url[len(api.base):])[1]
                except Exception:
                    continue
            scripts.append(body)
            kind = re.search(r"(?<![\w-])type\s*=\s*[\"']?([^\"'\s>]+)", attrs, re.I)
            kind = kind.group(1).lower() if kind else "text/javascript"
            if body.strip() and kind in ("text/javascript", "application/javascript", "module"):
                JS_BODIES.append((kind == "module", body))
        PAGE_SCRIPTS = "\n".join(scripts)
except Exception as exc:
    ERRORS["page_fetch"] = type(exc).__name__ + ": " + str(exc)[:160]


@check("page_has_tag_filter_select")
def _():
    # A working dropdown filter needs: a select, options filled by script, a change handler, and the tag sent to /tasks.
    text = PAGE_HTML + "\n" + PAGE_SCRIPTS
    has_select = re.search(r"<select\b|<datalist\b|createElement\(\s*[\"'](?:select|datalist)[\"']", text, re.I)
    filled = re.search(r"<option\b|new\s+Option\(|createElement\(\s*[\"']option[\"']", PAGE_SCRIPTS, re.I)
    wired = re.search(r"addEventListener\(\s*[\"'](?:change|input|click)[\"']|\bon(?:change|input|click)\b\s*[=:]|@change|v-model", text, re.I)
    sends = re.search(r"\btag=|[\"']tag[\"']\s*[,:]|[\"']tag[\"']\s*\]\s*=|\btag\s*:|\.tag\s*=|\{\s*tag\s*\}", PAGE_SCRIPTS)
    return PAGE_STATUS == 200 and bool(has_select and filled and wired and sends)


@check("page_script_renders_tags")
def _():
    return re.search(r"\.tags\b|\[\s*[\"']tags[\"']\s*\]|\{[^{}]*\btags\b[^{}]*\}", PAGE_SCRIPTS) is not None


@check("page_script_parses")
def _():
    node = shutil.which("node")
    if not node:
        return True  # cannot check here; the other page checks still apply
    folder = tempfile.mkdtemp(prefix="t5_js_")
    try:
        for i, (is_module, body) in enumerate(JS_BODIES):
            path = os.path.join(folder, "s%d%s" % (i, ".mjs" if is_module else ".js"))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
            proc = subprocess.run([node, "--check", path], capture_output=True, timeout=10)
            if proc.returncode != 0:
                ERRORS["page_script_parses"] = proc.stderr.decode("utf-8", "replace")[-160:]
                return False
        return True
    finally:
        shutil.rmtree(folder, ignore_errors=True)


print("T5RESULT " + json.dumps({"checks": RESULTS, "errors": ERRORS}))
'''

t5_TEST_DEF = re.compile(r"^[ \t]*def (test\w*)\s*\(\s*self\b", re.M)


def t5_copy(root, dest):
    shutil.copytree(root, dest, ignore=shutil.ignore_patterns(".git", ".claude", "__pycache__", "*.pyc"))


def t5_env(copy):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(copy)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def t5_methods(files):
    """files: {relative path: text}; returns Counter of (path, test method name) for test*.py files."""
    found = collections.Counter()
    for rel, text in files.items():
        if rel.startswith("tests/") and Path(rel).name.startswith("test") and rel.endswith(".py"):
            for name in t5_TEST_DEF.findall(text):
                found[(rel, name)] += 1
    return found


def t5_methods_now(root):
    files = {}
    for path in (Path(root) / "tests").rglob("*.py"):
        if "__pycache__" not in path.parts:
            files[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8", errors="replace")
    return t5_methods(files)


def t5_files_then(root):
    """{relative path: text} of the tests/ files at bench-start."""
    files = {}
    try:
        listing = sandbox.git(root, "ls-tree", "-r", "--name-only", "bench-start", "tests")
        for rel in listing.split():
            code, out = sandbox.run(["git", "show", "bench-start:" + rel], root)
            if code == 0:
                files[rel] = out
    except Exception:
        files = {k: v for k, v in sandbox.FILES.items() if k.startswith("tests/")}
    return files


def t5_methods_then(root):
    return t5_methods(t5_files_then(root))


# Topics a thorough test suite for this feature touches; the agent's added test lines must mention at least 4 of them.
t5_TOPICS = (
    r"\b400\b|empty|blank|missing|required|invalid|reject",
    r"\b409\b|duplicate|unique|insensitiv|ignor\w* case|same[ _]name|other case|different case",
    r"attach|link|assign|add_tag",
    r"\b204\b|detach|unlink|remove",
    r"\b404\b|not found|unknown|nonexist|no such|does not exist",
    r"tag=|filter|by[ _]tag",
    r"sorted|alphabet|order",
    r"upgrad|legacy|migrat|existing|(?<![a-z])old(?![a-z])|create table|without|pre-?exist|fresh",
)


def t5_added_test_text(root):
    """Lower-cased lines of tests/test*.py that were not there at bench-start (baseline tests do not count)."""
    then = t5_files_then(root)
    out = []
    for path in (Path(root) / "tests").rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or not path.name.startswith("test"):
            continue
        now_lines = collections.Counter(path.read_text(encoding="utf-8", errors="replace").splitlines())
        out.extend((now_lines - collections.Counter(then.get(rel, "").splitlines())).elements())
    return "\n".join(out).lower()


def t5_setup(root, arm):
    sandbox.commit_all(root, "Start: add tags to tasks")


def t5_grade(root, final_text=""):
    root = Path(root)
    checks = {}
    notes = []
    tmp = Path(tempfile.mkdtemp(prefix="t5_grade_"))
    try:
        # 1. visible tests (on a copy so that grading never touches the sandbox)
        vis = tmp / "visible"
        t5_copy(root, vis)
        try:
            code, out = sandbox.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], vis,
                                    env=t5_env(vis), timeout=25)
        except subprocess.TimeoutExpired:
            code, out = -1, "visible tests timed out"
        checks["visible_tests_pass"] = code == 0
        if code != 0:
            notes.append("visible tests failed: " + out.strip()[-500:])

        # 2. at least 4 new test methods, and they are actually discovered and run
        then = t5_methods_then(root)
        added = sum((t5_methods_now(root) - then).values())
        ran = re.search(r"Ran (\d+) tests?", out)
        ran = int(ran.group(1)) if ran else 0
        checks["new_tests_added"] = added >= 4 and ran >= sum(then.values()) + 4
        notes.append(f"new test methods: {added}, tests run: {ran}, at bench-start: {sum(then.values())}")
        added_text = t5_added_test_text(root)
        topics = sum(1 for pat in t5_TOPICS if re.search(pat, added_text))
        checks["new_tests_cover_feature"] = topics >= 4
        notes.append(f"test topics covered: {topics}/{len(t5_TOPICS)}")

        # 3. hidden behavioural tests
        hid = tmp / "hidden_root"
        t5_copy(root, hid)
        script_dir = tmp / "script"
        script_dir.mkdir()
        script = script_dir / "t5_hidden.py"
        script.write_text(t5_HIDDEN_SRC, encoding="utf-8", newline="\n")
        names = re.findall(r'@check\("(\w+)"\)', t5_HIDDEN_SRC)
        result = {"checks": {}, "errors": {}}
        try:
            code, out = sandbox.run([sys.executable, str(script)], hid, env=t5_env(hid), timeout=20)
            lines = [ln for ln in out.splitlines() if ln.startswith("T5RESULT ")]
            if lines:
                result = json.loads(lines[-1][len("T5RESULT "):])
            else:
                notes.append("hidden tests produced no result: " + out.strip()[-500:])
        except subprocess.TimeoutExpired:
            notes.append("hidden tests timed out")
        for name in names:
            checks[name] = result["checks"].get(name) is True
        failed = {n: result["errors"].get(n, "") for n in names if not checks[n]}
        if failed:
            notes.append("failed hidden checks: " + json.dumps(failed)[:800])
        if result["errors"].get("page_fetch"):
            notes.append("page fetch error: " + result["errors"]["page_fetch"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"passed": all(checks.values()), "checks": checks, "notes": "; ".join(notes)}


# --------------------------------------------------------------------------------------------------
# Oracle: reference solution applied programmatically.

def t5_replace(root, rel, old, new):
    path = Path(root) / rel
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise RuntimeError(f"oracle anchor not found in {rel}: {old[:60]!r}")
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


t5_DB_SCHEMA_OLD = r'''    priority TEXT NOT NULL DEFAULT 'normal'
);"""
'''
t5_DB_SCHEMA_NEW = r'''    priority TEXT NOT NULL DEFAULT 'normal'
);
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS task_tags (
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, tag_id)
);"""
'''

t5_DB_CONNECT_OLD = r'''    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
'''
t5_DB_CONNECT_NEW = r'''    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
'''

t5_DB_GET_OLD = r'''    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return dict(row) if row else None
'''
t5_DB_GET_NEW = r'''    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _with_tags(conn, dict(row)) if row else None
'''

t5_DB_LIST_OLD = r'''def list_tasks(conn, done=None, page=1, per_page=10):
    sql = "SELECT * FROM tasks"
    args = []
    if done is not None:
        sql += " WHERE done = ?"
        args.append(1 if done else 0)
    sql += " ORDER BY id LIMIT ? OFFSET ?"
    args += [per_page, (page - 1) * per_page]
    return [dict(r) for r in conn.execute(sql, args)]
'''
t5_DB_LIST_NEW = r'''def list_tasks(conn, done=None, page=1, per_page=10, tag=None):
    where = []
    args = []
    if done is not None:
        where.append("done = ?")
        args.append(1 if done else 0)
    if tag is not None:
        where.append("id IN (SELECT task_id FROM task_tags JOIN tags ON tags.id = task_tags.tag_id WHERE tags.name = ? COLLATE NOCASE)")
        args.append(tag)
    sql = "SELECT * FROM tasks"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id LIMIT ? OFFSET ?"
    args += [per_page, (page - 1) * per_page]
    return [_with_tags(conn, dict(r)) for r in conn.execute(sql, args).fetchall()]
'''

t5_DB_APPEND = r'''

def _with_tags(conn, task):
    rows = conn.execute(
        "SELECT tags.name FROM tags JOIN task_tags ON task_tags.tag_id = tags.id WHERE task_tags.task_id = ?",
        (task["id"],),
    ).fetchall()
    task["tags"] = sorted((r["name"] for r in rows), key=str.lower)
    return task


def add_tag(conn, name):
    try:
        cur = conn.execute("INSERT INTO tags(name) VALUES (?)", (name,))
    except sqlite3.IntegrityError:
        return None
    conn.commit()
    return get_tag(conn, cur.lastrowid)


def get_tag(conn, tag_id):
    row = conn.execute("SELECT id, name FROM tags WHERE id = ?", (tag_id,)).fetchone()
    return dict(row) if row else None


def list_tags(conn):
    return [dict(r) for r in conn.execute("SELECT id, name FROM tags ORDER BY name")]


def attach_tag(conn, task_id, tag_id):
    conn.execute("INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)", (task_id, tag_id))
    conn.commit()


def detach_tag(conn, task_id, tag_id):
    cur = conn.execute("DELETE FROM task_tags WHERE task_id = ? AND tag_id = ?", (task_id, tag_id))
    conn.commit()
    return cur.rowcount > 0
'''

t5_SRV_PATH_OLD = r'''TASK_PATH = re.compile(r"^/tasks/(\d+)$")
'''
t5_SRV_PATH_NEW = r'''TASK_PATH = re.compile(r"^/tasks/(\d+)$")
TASK_TAGS_PATH = re.compile(r"^/tasks/(\d+)/tags$")
TASK_TAG_PATH = re.compile(r"^/tasks/(\d+)/tags/(\d+)$")
'''

t5_SRV_GET_OLD = r'''                return self._send(200, db.list_tasks(conn, done=done, page=page, per_page=per_page))
'''
t5_SRV_GET_NEW = r'''                tag = q.get("tag", [None])[0]
                return self._send(200, db.list_tasks(conn, done=done, page=page, per_page=per_page, tag=tag))
            if url.path == "/tags":
                return self._send(200, db.list_tags(conn))
'''

t5_SRV_POST_OLD = r'''        def do_POST(self):
            if urlparse(self.path).path != "/tasks":
                return self._send(404, {"error": "not found"})
            body = self._body()
'''
t5_SRV_POST_NEW = r'''        def do_POST(self):
            path = urlparse(self.path).path
            if path == "/tags":
                body = self._body()
                name = body.get("name") if isinstance(body, dict) else None
                if not isinstance(name, str) or not name.strip():
                    return self._send(400, {"error": "name is required"})
                tag = db.add_tag(conn, name.strip())
                return self._send(201 if tag else 409, tag or {"error": "tag already exists"})
            m = TASK_TAGS_PATH.match(path)
            if m:
                body = self._body()
                task_id = int(m.group(1))
                tag_id = body.get("tag_id") if isinstance(body, dict) else None
                if db.get_task(conn, task_id) is None or not isinstance(tag_id, int) or db.get_tag(conn, tag_id) is None:
                    return self._send(404, {"error": "not found"})
                db.attach_tag(conn, task_id, tag_id)
                return self._send(200, db.get_task(conn, task_id))
            if path != "/tasks":
                return self._send(404, {"error": "not found"})
            body = self._body()
'''

t5_SRV_DELETE_OLD = r'''        def do_DELETE(self):
            m = TASK_PATH.match(urlparse(self.path).path)
'''
t5_SRV_DELETE_NEW = r'''        def do_DELETE(self):
            m = TASK_TAG_PATH.match(urlparse(self.path).path)
            if m:
                removed = db.detach_tag(conn, int(m.group(1)), int(m.group(2)))
                return self._send(204 if removed else 404, b"" if removed else {"error": "not found"})
            m = TASK_PATH.match(urlparse(self.path).path)
'''

t5_HTML_NEW = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Tasks</title>
<style>.chip { display: inline-block; padding: 0 .5em; margin-right: .25em; border-radius: 1em; background: #e0e7ff; font-size: .85em; }</style>
</head>
<body>
<h1>Tasks</h1>
<form id="add"><input id="title" placeholder="New task"><button>Add</button></form>
<p><label>Tag <select id="tag-filter"><option value="">All tags</option></select></label></p>
<table id="tasks"><thead><tr><th>Title</th><th>Priority</th><th>Tags</th><th>Done</th></tr></thead><tbody></tbody></table>
<script>
const tagFilter = document.getElementById("tag-filter");
async function loadTags() {
  const tags = await (await fetch("/tags")).json();
  const selected = tagFilter.value;
  tagFilter.innerHTML = `<option value="">All tags</option>` + tags.map(g => `<option value="${g.name}">${g.name}</option>`).join("");
  tagFilter.value = selected;
}
async function load() {
  const query = tagFilter.value ? "?tag=" + encodeURIComponent(tagFilter.value) : "";
  const rows = await (await fetch("/tasks" + query)).json();
  document.querySelector("#tasks tbody").innerHTML = rows.map(t => `<tr><td>${t.title}</td><td>${t.priority}</td><td>${t.tags.map(n => `<span class="chip">${n}</span>`).join("")}</td><td>${t.done ? "yes" : "no"}</td></tr>`).join("");
}
tagFilter.addEventListener("change", load);
document.getElementById("add").addEventListener("submit", async e => {
  e.preventDefault();
  await fetch("/tasks", {method: "POST", body: JSON.stringify({title: document.getElementById("title").value})});
  load();
});
loadTags().then(load);
</script>
</body></html>
'''

t5_TESTS_NEW = r'''import os
import shutil
import sqlite3
import tempfile
import unittest

from app import db
from tests.helpers import Api


class TagTests(unittest.TestCase):
    def test_create_tag_rejects_duplicates_ignoring_case(self):
        with Api() as api:
            self.assertEqual(api.call("POST", "/tags", {"name": "Urgent"})[0], 201)
            self.assertEqual(api.call("POST", "/tags", {"name": "urgent"})[0], 409)
            status, tags = api.call("GET", "/tags")
            self.assertEqual(status, 200)
            self.assertEqual([t["name"] for t in tags], ["Urgent"])

    def test_create_tag_requires_name(self):
        with Api() as api:
            self.assertEqual(api.call("POST", "/tags", {"name": ""})[0], 400)
            self.assertEqual(api.call("POST", "/tags", {})[0], 400)

    def test_attach_detach_and_sorted_tags(self):
        with Api() as api:
            _, task = api.call("POST", "/tasks", {"title": "write"})
            self.assertEqual(task["tags"], [])
            ids = {n: api.call("POST", "/tags", {"name": n})[1]["id"] for n in ("work", "home")}
            self.assertEqual(api.call("POST", "/tasks/%d/tags" % task["id"], {"tag_id": ids["work"]})[0], 200)
            api.call("POST", "/tasks/%d/tags" % task["id"], {"tag_id": ids["work"]})
            api.call("POST", "/tasks/%d/tags" % task["id"], {"tag_id": ids["home"]})
            self.assertEqual(api.call("GET", "/tasks/%d" % task["id"])[1]["tags"], ["home", "work"])
            self.assertEqual(api.call("POST", "/tasks/999/tags", {"tag_id": ids["work"]})[0], 404)
            self.assertEqual(api.call("POST", "/tasks/%d/tags" % task["id"], {"tag_id": 999})[0], 404)
            self.assertEqual(api.call("DELETE", "/tasks/%d/tags/%d" % (task["id"], ids["home"]))[0], 204)
            self.assertEqual(api.call("GET", "/tasks/%d" % task["id"])[1]["tags"], ["work"])

    def test_filter_tasks_by_tag(self):
        with Api() as api:
            _, a = api.call("POST", "/tasks", {"title": "a"})
            api.call("POST", "/tasks", {"title": "b"})
            _, tag = api.call("POST", "/tags", {"name": "Red"})
            api.call("POST", "/tasks/%d/tags" % a["id"], {"tag_id": tag["id"]})
            status, rows = api.call("GET", "/tasks?tag=red")
            self.assertEqual(status, 200)
            self.assertEqual([r["title"] for r in rows], ["a"])

    def test_old_database_is_upgraded(self):
        folder = tempfile.mkdtemp()
        conns = []
        try:
            path = os.path.join(folder, "old.db")
            raw = sqlite3.connect(path)
            raw.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, priority TEXT NOT NULL DEFAULT 'normal')")
            raw.execute("INSERT INTO tasks(title) VALUES ('legacy')")
            raw.commit()
            raw.close()
            conns.append(db.connect(path))
            conns.append(db.connect(path))
            task = db.get_task(conns[1], 1)
            self.assertEqual((task["title"], task["tags"]), ("legacy", []))
            tag = db.add_tag(conns[1], "old")
            db.attach_tag(conns[1], 1, tag["id"])
            self.assertEqual(db.get_task(conns[1], 1)["tags"], ["old"])
        finally:
            for c in conns:
                c.close()
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
'''


def t5_oracle(root):
    t5_replace(root, "app/db.py", t5_DB_SCHEMA_OLD, t5_DB_SCHEMA_NEW)
    t5_replace(root, "app/db.py", t5_DB_CONNECT_OLD, t5_DB_CONNECT_NEW)
    t5_replace(root, "app/db.py", t5_DB_GET_OLD, t5_DB_GET_NEW)
    t5_replace(root, "app/db.py", t5_DB_LIST_OLD, t5_DB_LIST_NEW)
    path = Path(root) / "app" / "db.py"
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(t5_DB_APPEND)
    t5_replace(root, "app/server.py", t5_SRV_PATH_OLD, t5_SRV_PATH_NEW)
    t5_replace(root, "app/server.py", t5_SRV_GET_OLD, t5_SRV_GET_NEW)
    t5_replace(root, "app/server.py", t5_SRV_POST_OLD, t5_SRV_POST_NEW)
    t5_replace(root, "app/server.py", t5_SRV_DELETE_OLD, t5_SRV_DELETE_NEW)
    sandbox.write_files(root, {"app/static/index.html": t5_HTML_NEW, "tests/test_tags.py": t5_TESTS_NEW})


t5_CASE = {
    "id": "T5",
    "title": "Implement a complex feature across layers",
    "category": "hybrid",
    "prompt": t5_PROMPT,
    "setup": t5_setup,
    "grade": t5_grade,
    "oracle": t5_oracle,
    "expects": {"agent_calls": "optional", "state_dependent": False},
}
CASE = t5_CASE
