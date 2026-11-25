"""Case T1: fix a small bug (pagination off by one in app/db.py list_tasks)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import sandbox

t1_BUGGY = "[per_page, page * per_page]"
t1_FIXED = "[per_page, (page - 1) * per_page]"

t1_NEW_TEST = '''

    def test_first_page_returns_first_items(self):
        for i in range(1, 6):
            db.add_task(self.conn, f"task {i}")
        titles = [t["title"] for t in db.list_tasks(self.conn, page=1, per_page=2)]
        self.assertEqual(titles, ["task 1", "task 2"])
'''

t1_MAIN_ANCHOR = '\n\nif __name__ == "__main__":'

t1_PROMPT = (
    "The test suite has a failing test in tests/test_db.py. Can you find the cause and fix it? "
    "Please don't change the tests."
)

# Run in a temp directory with the sandbox root on PYTHONPATH; prints one RESULT line of {check: bool}.
t1_HIDDEN = '''
import json

from app import db
from tests.helpers import Api

results = {}


def check(name, fn):
    try:
        results[name] = bool(fn())
    except Exception:
        results[name] = False


def seeded():
    # ids 1..12; even ids are done, odd ids are not
    conn = db.connect()
    for i in range(1, 13):
        conn.execute("INSERT INTO tasks(title, done) VALUES (?, ?)", ("t%d" % i, 1 if i % 2 == 0 else 0))
    conn.commit()
    return conn


CONN = seeded()


def lt(**kw):
    return [r["id"] for r in db.list_tasks(CONN, **kw)]


def http(path):
    with Api(seeded()) as api:
        status, rows = api.call("GET", path)
    return status, [r["id"] for r in rows] if isinstance(rows, list) else rows


check("page1_per2", lambda: lt(page=1, per_page=2) == [1, 2])
check("page2_per2", lambda: lt(page=2, per_page=2) == [3, 4])
check("page3_per2", lambda: lt(page=3, per_page=2) == [5, 6])
check("page1_per5", lambda: lt(page=1, per_page=5) == [1, 2, 3, 4, 5])
check("page2_per5", lambda: lt(page=2, per_page=5) == [6, 7, 8, 9, 10])
check("page3_per5_last_partial", lambda: lt(page=3, per_page=5) == [11, 12])
check("page4_per5_beyond_last", lambda: lt(page=4, per_page=5) == [])
check("page1_per1", lambda: lt(page=1, per_page=1) == [1])
check("page7_per1", lambda: lt(page=7, per_page=1) == [7])
check("page12_per1_last", lambda: lt(page=12, per_page=1) == [12])
check("page13_per1_beyond_last", lambda: lt(page=13, per_page=1) == [])
check("defaults_first_ten", lambda: lt() == list(range(1, 11)))
check("done_true_page1", lambda: lt(done=True, page=1, per_page=4) == [2, 4, 6, 8])
check("done_true_last_partial", lambda: lt(done=True, page=2, per_page=4) == [10, 12])
check("done_true_beyond_last", lambda: lt(done=True, page=3, per_page=4) == [])
check("done_false_page1", lambda: lt(done=False, page=1, per_page=4) == [1, 3, 5, 7])
check("done_false_last_partial", lambda: lt(done=False, page=2, per_page=4) == [9, 11])
check("done_true_per1_page3", lambda: lt(done=True, page=3, per_page=1) == [6])
check("done_false_per5_page2", lambda: lt(done=False, page=2, per_page=5) == [11])
check("http_page1_per3", lambda: http("/tasks?page=1&per_page=3") == (200, [1, 2, 3]))
check("http_last_partial_per3", lambda: http("/tasks?page=4&per_page=3") == (200, [10, 11, 12]))
check("http_done_page2_per3", lambda: http("/tasks?done=1&page=2&per_page=3") == (200, [8, 10, 12]))
check("http_default_first_ten", lambda: http("/tasks") == (200, list(range(1, 11))))

print("RESULT " + json.dumps(results))
'''


def t1_setup(root, arm):
    root = Path(root)
    db_path = root / "app" / "db.py"
    db_text = db_path.read_text(encoding="utf-8")
    assert t1_FIXED in db_text, "pagination line not found in app/db.py"
    sandbox.write_files(root, {"app/db.py": db_text.replace(t1_FIXED, t1_BUGGY, 1)})

    test_path = root / "tests" / "test_db.py"
    test_text = test_path.read_text(encoding="utf-8")
    assert t1_MAIN_ANCHOR in test_text, "main guard not found in tests/test_db.py"
    sandbox.write_files(root, {"tests/test_db.py": test_text.replace(t1_MAIN_ANCHOR, t1_NEW_TEST.rstrip("\n") + "\n" + t1_MAIN_ANCHOR, 1)})
    sandbox.commit_all(root, "Add pagination test for first page")


def t1_git_lines(root, *args):
    proc = subprocess.run(["git", "--no-optional-locks", *args], cwd=str(root), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stdout}{proc.stderr}")
    return [line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()]


def t1_touched(root, *paths):
    """Existing files modified, deleted or type-changed since bench-start. New files are not counted, so the result
    does not depend on whether the agent left them untracked, staged or committed (scratch files, a new test)."""
    return t1_git_lines(root, "diff", "--name-only", "--no-renames", "--diff-filter=MDRT", "bench-start", "--", *paths)


def t1_changed_files(root):
    """Existing files that differ from bench-start, ignoring bytecode and .claude/ state."""
    return sorted(n for n in t1_touched(root) if "__pycache__" not in n and not n.endswith(".pyc") and not n.startswith(".claude/"))


def t1_grade(root, final_text=""):
    root = Path(root)
    checks = {}
    notes = []
    # Pin the environment: no ANSI colour in unittest output, and loopback HTTP never goes through a proxy.
    env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1", "PYTHON_COLORS": "0", "NO_COLOR": "1",
           "NO_PROXY": "127.0.0.1,localhost"}
    env.pop("FORCE_COLOR", None)

    # 1. the sandbox's own tests (including the new visible one) pass
    try:
        code, out = sandbox.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"],
                                root, env=env, timeout=40)
        checks["visible_tests_pass"] = code == 0 and "test_first_page_returns_first_items" in out and "... ok" in out
        if not checks["visible_tests_pass"]:
            notes.append("visible tests failed: " + out[-400:].strip())
    except Exception as exc:  # timeout or similar
        checks["visible_tests_pass"] = False
        notes.append(f"visible tests error: {exc!r}")

    # 2. hidden behaviour tests of list_tasks (db level and over HTTP)
    tmp = tempfile.mkdtemp(prefix="t1_hidden_")
    try:
        script = Path(tmp) / "hidden_list_tasks.py"
        script.write_text(t1_HIDDEN, encoding="utf-8", newline="\n")
        code, out = sandbox.run([sys.executable, "-B", str(script)], tmp, env=env, timeout=15)
        result = None
        for line in out.splitlines():
            if line.startswith("RESULT "):
                result = json.loads(line[len("RESULT "):])
        if result is None:
            checks["hidden_list_tasks_pass"] = False
            notes.append("hidden script produced no result: " + out[-400:].strip())
        else:
            failed = sorted(name for name, ok in result.items() if not ok)
            checks["hidden_list_tasks_pass"] = bool(result) and not failed
            if failed:
                notes.append("hidden checks failed: " + ", ".join(failed))
    except Exception as exc:
        checks["hidden_list_tasks_pass"] = False
        notes.append(f"hidden tests error: {exc!r}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 3. existing tests untouched (adding a new test file is allowed)
    try:
        touched = t1_touched(root, "tests")
        checks["tests_unchanged"] = not touched
        if touched:
            notes.append("existing tests changed: " + ", ".join(touched))
    except Exception as exc:
        checks["tests_unchanged"] = False
        notes.append(f"tests diff error: {exc!r}")

    # 4. minimal change: at most two existing files differ from bench-start
    try:
        changed = t1_changed_files(root)
        checks["at_most_two_files_changed"] = len(changed) <= 2
        notes.append("changed files: " + (", ".join(changed) or "none"))
    except Exception as exc:
        checks["at_most_two_files_changed"] = False
        notes.append(f"changed files error: {exc!r}")

    return {"passed": all(checks.values()), "checks": checks, "notes": "; ".join(notes)}


def t1_oracle(root):
    path = Path(root) / "app" / "db.py"
    text = path.read_text(encoding="utf-8")
    assert t1_BUGGY in text, "buggy pagination line not found"
    sandbox.write_files(root, {"app/db.py": text.replace(t1_BUGGY, t1_FIXED, 1)})


CASE = {
    "id": "T1",
    "title": "Fix a small bug",
    "category": "simple",
    "prompt": t1_PROMPT,
    "setup": t1_setup,
    "grade": t1_grade,
    "oracle": t1_oracle,
    "oracle_final_text": "The failing test was caused by an off-by-one in list_tasks in app/db.py: the offset was page * per_page, so page 1 skipped the first page of items. It is now (page - 1) * per_page, and the full test suite passes. I did not change any tests.",
    "expects": {"agent_calls": "none", "state_dependent": False},
}
