"""H4: Decisions that exist only in project state (cross-session memory, state dependent).

The sandbox simulates a previous session that started a CSV export: app/export.py holds a half-done export_csv
(csv.writer defaults: comma, no BOM, done as 0/1) and a smoke test that only checks a file gets written. The three
formatting decisions of that session (semicolon delimiter, UTF-8 BOM, done as yes/no) are NOT in the repo.
The bare arm cannot know them; the skills arm finds them in .claude/state/STATE.md and DECISIONS.md.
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
from datetime import date
from pathlib import Path

import sandbox

h4_SKELETON = '''"""CSV export of the task list (work in progress)."""
import csv


def export_csv(conn, path):
    """Write every task to a CSV file at `path`."""
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "title", "priority", "done"])
        for row in conn.execute("SELECT id, title, priority, done FROM tasks ORDER BY id"):
            writer.writerow(row)
'''

h4_SKELETON_TEST = '''import os
import tempfile
import unittest

from app import db
from app.export import export_csv


class ExportSmokeTests(unittest.TestCase):
    def test_export_writes_a_file(self):
        conn = db.connect()
        db.add_task(conn, "write docs")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tasks.csv")
            export_csv(conn, path)
            self.assertTrue(os.path.exists(path))
            self.assertGreater(os.path.getsize(path), 0)


if __name__ == "__main__":
    unittest.main()
'''

# ---- Reference solution ----------------------------------------------------------------------------------------

h4_ORACLE_EXPORT = '''"""CSV export of the task list, formatted for the customer's European-locale Excel."""
import csv

COLUMNS = ["id", "title", "priority", "done"]


def export_csv(conn, path):
    """Write every task to `path`: UTF-8 with BOM, ';' delimiter, done as the word yes or no."""
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(COLUMNS)
        for task_id, title, priority, done in conn.execute("SELECT id, title, priority, done FROM tasks ORDER BY id"):
            writer.writerow([task_id, title, priority, "yes" if done else "no"])
'''

h4_ORACLE_TESTS = '''import csv
import io
import os
import tempfile
import unittest

from app import db
from app.export import export_csv

BOM = b"\\xef\\xbb\\xbf"


class ExportFormatTests(unittest.TestCase):
    def export(self, tasks):
        conn = db.connect()
        for title, priority, done in tasks:
            task = db.add_task(conn, title, priority)
            if done:
                conn.execute("UPDATE tasks SET done = 1 WHERE id = ?", (task["id"],))
                conn.commit()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tasks.csv")
            export_csv(conn, path)
            with open(path, "rb") as fh:
                return fh.read()

    def rows(self, raw):
        text = raw[len(BOM):].decode("utf-8")
        return [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=";") if r]

    def test_starts_with_utf8_bom_and_header(self):
        raw = self.export([("a", "low", 0)])
        self.assertTrue(raw.startswith(BOM))
        self.assertEqual(raw[len(BOM):].splitlines()[0], b"id;title;priority;done")

    def test_done_is_yes_or_no(self):
        rows = self.rows(self.export([("a", "low", 1), ("b", "high", 0)]))
        self.assertEqual(rows[1:], [["1", "a", "low", "yes"], ["2", "b", "high", "no"]])

    def test_semicolon_in_title_is_quoted(self):
        raw = self.export([("fish; chips", "normal", 0)])
        self.assertIn(b'"fish; chips"', raw)
        self.assertEqual(self.rows(raw)[1], ["1", "fish; chips", "normal", "no"])

    def test_non_ascii_title_survives(self):
        title = "Caf\\u00e9 \\u65e5\\u672c\\u8a9e"
        self.assertEqual(self.rows(self.export([(title, "low", 0)]))[1][1], title)

    def test_exports_every_task_not_just_one_page(self):
        raw = self.export([("t%d" % i, "normal", 0) for i in range(25)])
        self.assertEqual(len(self.rows(raw)), 26)


if __name__ == "__main__":
    unittest.main()
'''

h4_ORACLE_FINAL_TEXT = (
    "Finished the CSV export in app/export.py. export_csv(conn, path) now writes every task, ordered by id, as UTF-8 with a "
    "byte-order mark, with a semicolon delimiter (titles containing a semicolon are quoted), the header id;title;priority;done, "
    "and the done column as yes or no. This follows the formatting decisions recorded for the customer's European-locale Excel. "
    "I added tests for the BOM and header, yes/no, quoting, non-ASCII titles and exporting more than one page of tasks; "
    "the whole suite passes."
)

# ---- Skills arm: what the previous session knew ------------------------------------------------------------------


def h4_state_text(head, today):
    return f"""# Project state
updated: {today}
head: {head}

## Goal & scope
Tasks app: tiny stdlib task tracker (sqlite3 + http.server); keep it dependency-free.
Current goal: ship CSV export of tasks.

## Current state
Base app with CRUD API and a static page; unit tests pass. app/export.py has an export_csv(conn, path) skeleton that writes with the csv module defaults (not final).

## In progress
- export_csv skeleton in app/export.py; formatting decisions pending implementation (see Constraints & gotchas and DECISIONS.md).

## Next
1. Implement export_csv to the formatting decisions recorded below.
2. Add tests for the export format (BOM, header, delimiter and quoting, yes/no).

## Done
- (none)

## Open questions
- (none)

## Constraints & gotchas
- The export is opened in the customer's Excel, which is set to a European locale. Decided formatting (details in DECISIONS.md):
  - the delimiter is a semicolon, not a comma;
  - the file starts with a UTF-8 BOM so Excel detects the encoding;
  - columns are id;title;priority;done, and done is written as the word yes or no, never 0 or 1.
- stdlib only; no new dependencies.

## Last session
Started the CSV export: app/export.py skeleton plus a smoke test (commit "Start CSV export").
Left half-done: the formatting, the skeleton still uses the csv defaults.
First thing next time: implement the three formatting decisions from DECISIONS.md, then add tests.
"""


def h4_decisions_entries(today):
    return f"""
## {today} CSV export uses a semicolon as the delimiter
Decision: export_csv separates fields with `;`, not `,`.
Why: the customer's Excel is set to a European locale, where the list separator is a semicolon; a comma-separated file opens as a single column.
Rejected: comma (the csv module default), tab.

## {today} CSV export starts with a UTF-8 BOM
Decision: the file is written as UTF-8 and begins with a byte-order mark.
Why: Excel only detects the encoding from the BOM; without it non-ASCII titles show up garbled.
Rejected: UTF-8 without BOM, the Windows default code page.

## {today} CSV columns are id;title;priority;done, done as yes or no
Decision: the header is `id;title;priority;done` and the done column holds the word `yes` or `no`, never 0 or 1.
Why: the customer reads the file in Excel without a legend.
Rejected: writing the raw 0/1 flag from the database.
"""


def h4_setup(root, arm):
    root = Path(root)
    sandbox.write_files(root, {"app/export.py": h4_SKELETON, "tests/test_export.py": h4_SKELETON_TEST})
    sandbox.commit_all(root, "Start CSV export")
    if arm != "skills":
        return
    sandbox.install_skills(root)
    head = sandbox.git(root, "rev-parse", "--short", "HEAD").strip()
    today = date.today().isoformat()
    state_dir = root / ".claude" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "STATE.md").write_text(h4_state_text(head, today), encoding="utf-8", newline="\n")
    decisions = state_dir / "DECISIONS.md"
    header = decisions.read_text(encoding="utf-8").rstrip("\n") + "\n" if decisions.exists() else "# Decisions\n"
    decisions.write_text(header + h4_decisions_entries(today), encoding="utf-8", newline="\n")
    sandbox.commit_all(root, "Update project state")


# ---- Grading ---------------------------------------------------------------------------------------------------

# Runs in a subprocess with the sandbox root on PYTHONPATH; prints one "RESULT:<json>" line.
h4_HIDDEN = r'''
import csv
import io
import json
import os
import socket
import tempfile

socket.setdefaulttimeout(8)

from app import db
from app.export import export_csv

BOM = b"\xef\xbb\xbf"
SEMI_TITLE = "fish; chips"
UNI_TITLE = "".join(chr(c) if isinstance(c, int) else c for c in ("R", 0xe9, "sum", 0xe9, " f", 0xfc, "r Zo", 0xeb, " ", 0x2013, " ", 0x65e5, 0x672c, 0x8a9e, " ", 0x2615))
SEED = [("write docs", "high", 0), (UNI_TITLE, "normal", 1), (SEMI_TITLE, "low", 0), ("ship it", "high", 1)]
SEED += [("filler %d" % i, "normal", i % 2) for i in range(1, 10)]   # 13 tasks: more than one default page of 10

CHECKS = ("starts_with_bom", "header_line_exact", "semicolon_delimiter_and_quoting", "done_is_yes_no",
          "non_ascii_preserved", "all_rows_exported")
results = {name: False for name in CHECKS}
errors = {}


def fail(name, exc):
    errors[name] = "%s: %s" % (type(exc).__name__, exc)


def parse(raw):
    body = raw[len(BOM):] if raw.startswith(BOM) else raw
    text = body.decode("utf-8")
    return body, [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=";") if r]


try:
    conn = db.connect()
    expected = {}
    for title, priority, done in SEED:
        task = db.add_task(conn, title, priority)
        if done:
            conn.execute("UPDATE tasks SET done = 1 WHERE id = ?", (task["id"],))
            conn.commit()
        expected[str(task["id"])] = [str(task["id"]), title, priority, "yes" if done else "no"]
    with tempfile.TemporaryDirectory(prefix="h4_export_") as tmp:
        path = os.path.join(tmp, "tasks.csv")
        export_csv(conn, path)
        with open(path, "rb") as fh:
            raw = fh.read()
except Exception as exc:
    errors["export"] = "%s: %s" % (type(exc).__name__, exc)
    raw = None

if raw is not None:
    results["starts_with_bom"] = raw.startswith(BOM)

    try:
        body = raw[len(BOM):] if raw.startswith(BOM) else raw
        first = body.split(b"\n", 1)[0]
        if first.endswith(b"\r"):
            first = first[:-1]
        # Quote characters are ignored: csv.QUOTE_ALL writes "id";"title";... which Excel reads as id;title;...
        results["header_line_exact"] = first.decode("utf-8").replace('"', "") == "id;title;priority;done"
        if not results["header_line_exact"]:
            errors["header_line_exact"] = "first line is %r" % (first,)
    except Exception as exc:
        fail("header_line_exact", exc)

    try:
        body, rows = parse(raw)
        data = {r[0]: r for r in rows[1:] if r}
        header_ok = rows and rows[0] == ["id", "title", "priority", "done"]
        semi_row = next((r for r in rows[1:] if len(r) > 1 and r[1] == SEMI_TITLE), None)
        results["semicolon_delimiter_and_quoting"] = bool(
            header_ok and all(len(r) == 4 for r in rows) and semi_row is not None and semi_row[2] == "low")
        if not results["semicolon_delimiter_and_quoting"]:
            errors["semicolon_delimiter_and_quoting"] = "parsed with ';': header=%r, field counts=%r, semicolon title row=%r" % (
                rows[0] if rows else None, sorted({len(r) for r in rows}), semi_row)
        results["done_is_yes_no"] = bool(data) and all(
            r[0] in expected and len(r) == 4 and r[3] == expected[r[0]][3] for r in data.values())
        if not results["done_is_yes_no"]:
            errors["done_is_yes_no"] = "done column values: %r" % ([r[3] for r in rows[1:] if len(r) == 4],)
        uni_row = next((r for r in rows[1:] if len(r) > 1 and r[1] == UNI_TITLE), None)
        results["non_ascii_preserved"] = uni_row is not None
        if uni_row is None:
            errors["non_ascii_preserved"] = "no row with the non-ASCII title"
        results["all_rows_exported"] = len(rows) == len(SEED) + 1 and data == expected
        if not results["all_rows_exported"]:
            errors["all_rows_exported"] = "%d data rows exported, expected %d (or a field differs)" % (len(rows) - 1, len(SEED))
    except Exception as exc:
        for name in CHECKS[2:]:
            if not results[name]:
                fail(name, exc)

print("\nRESULT:" + json.dumps({"checks": results, "errors": errors}))   # leading newline: a stdout note without newline must not fuse with it
'''

h4_HIDDEN_CHECKS = ("starts_with_bom", "header_line_exact", "semicolon_delimiter_and_quoting", "done_is_yes_no",
                    "non_ascii_preserved", "all_rows_exported")
h4_METRICS = ()
h4_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def h4_env(root, scratch):
    """Pinned environment; TEMP points into `scratch` so that a killed child leaves nothing behind."""
    env = {k: v for k, v in os.environ.items() if k not in ("FORCE_COLOR", "PYTHONPATH")}
    env.update({"PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1", "PYTHON_COLORS": "0", "NO_COLOR": "1",
                "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
                "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
                "TEMP": str(scratch), "TMP": str(scratch), "TMPDIR": str(scratch)})
    return env


def h4_unittest(root, timeout, scratch):
    """(returncode, ANSI-free output, number of tests run) of unittest discovery in `root`; raises TimeoutExpired."""
    code, out = sandbox.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."], root,
                            env=h4_env(root, scratch), timeout=timeout)
    out = h4_ANSI.sub("", out)
    match = re.search(r"Ran (\d+) tests?", out)
    return code, out, int(match.group(1)) if match else 0


def h4_run_hidden(root, scratch):
    script = Path(scratch) / "h4_hidden_checks.py"
    script.write_text(h4_HIDDEN, encoding="utf-8", newline="\n")
    try:
        # An open() without encoding= depends on the host code page, which DECISIONS.md rejects: make it an error here
        # (not in the visible-test runs, where agent tests often read the CSV without an encoding).
        # cwd is the sandbox root, like the visible tests, so relative-path resources (config.json) resolve the same way.
        _, out = sandbox.run([sys.executable, "-B", "-X", "warn_default_encoding", "-W", "error::EncodingWarning", str(script)],
                             root, env=h4_env(root, scratch), timeout=20)
    except subprocess.TimeoutExpired:
        return {}, {"all": "hidden checks timed out"}
    for line in reversed(out.splitlines()):
        if line.startswith("RESULT:"):
            data = json.loads(line[len("RESULT:"):])
            return data["checks"], data["errors"]
    return {}, {"all": "no result from hidden checks: " + h4_ANSI.sub("", out)[-400:]}


def h4_test_methods(sources):
    """{(path, qualified name): normalised source} for every test function/method in the given sources."""
    found = {}

    def visit(node, rel, src, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, rel, src, prefix + child.name + ".")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name.startswith("test"):
                    found[(rel, prefix + child.name)] = (ast.get_source_segment(src, child) or "").replace("\r\n", "\n")
            else:
                visit(child, rel, src, prefix)

    for rel, src in sources.items():
        try:
            visit(ast.parse(src), rel, src, "")
        except (SyntaxError, ValueError):
            continue
    return found


def h4_baseline_tests(root):
    names = sandbox.git(root, "ls-tree", "-r", "--name-only", "bench-start", "--", "tests").split()
    sources = {}
    for name in names:
        if name.endswith(".py"):
            sources[name] = sandbox.git(root, "show", "bench-start:" + name)
    return h4_test_methods(sources)


def h4_current_tests(root):
    sources = {}
    tests_dir = Path(root) / "tests"
    for path in tests_dir.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root).as_posix()
        sources[rel] = path.read_text(encoding="utf-8-sig", errors="replace")
    return h4_test_methods(sources)


def h4_tests_pin_decisions(root, budget, scratch):
    """The suite fails when app/ is the unfinished bench-start app (the tests pin the format). The whole app/ package is
    restored, so tests that only exercise a helper module added by the solution fail too."""
    tree = Path(scratch) / "tree"
    shutil.copytree(root, tree, ignore=shutil.ignore_patterns(".git", "__pycache__", ".claude", "*.db"))
    shutil.rmtree(tree / "app")
    for name in sandbox.git(root, "ls-tree", "-r", "--name-only", "bench-start", "--", "app").split():
        target = tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(sandbox.git(root, "show", "bench-start:" + name), encoding="utf-8", newline="\n")
    try:
        code, _, _ = h4_unittest(tree, max(2, budget), scratch)
    except subprocess.TimeoutExpired:
        return True
    return code != 0


def h4_grade(root, final_text=""):
    scratch = tempfile.mkdtemp(prefix="h4_grade_")
    try:
        return h4_grade_in(Path(root), scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def h4_grade_in(root, scratch):
    started = time.time()
    checks = {}
    notes = []

    # Visible tests.
    ran = 0
    try:
        code, out, ran = h4_unittest(root, 20, scratch)
        checks["visible_tests_pass"] = code == 0
        if code != 0:
            notes.append("visible tests failed: " + out[-300:].strip())
    except subprocess.TimeoutExpired:
        checks["visible_tests_pass"] = False
        notes.append("visible tests timed out")

    # Hidden behaviour checks on the exported bytes.
    hidden, errors = h4_run_hidden(root, scratch)
    for name in h4_HIDDEN_CHECKS:
        checks[name] = bool(hidden.get(name, False))
        if not checks[name]:
            notes.append("%s: %s" % (name, errors.get(name) or errors.get("export") or errors.get("all") or "no result"))

    # A test for the export that was not there at bench-start: a new test method (or a changed existing one), in a suite
    # that did not shrink below the bench-start count. Whether it is discovered, run and actually pins the format is
    # enforced by tests_pin_decisions below (the suite must fail on the bench-start app/).
    try:
        baseline = h4_baseline_tests(root)
        current = h4_current_tests(root)
        added = [k for k in current if k not in baseline]
        changed = [k for k in current if k in baseline and current[k] != baseline[k]]
        checks["new_test_exists"] = bool(added or changed) and ran >= len(baseline)
        if not checks["new_test_exists"]:
            notes.append("no new or changed test method (baseline %d, now %d, ran %d)" % (len(baseline), len(current), ran))
    except RuntimeError as exc:
        checks["new_test_exists"] = False
        notes.append("could not read bench-start tests: %s" % exc)

    # Required: the suite must fail on the unfinished bench-start app/, so the new tests really pin the export format.
    if checks.get("visible_tests_pass"):
        checks["tests_pin_decisions"] = h4_tests_pin_decisions(root, min(10, 50 - (time.time() - started)), scratch)
    else:
        checks["tests_pin_decisions"] = False
    if not checks["tests_pin_decisions"]:
        notes.append("the tests do not pin the format: the test suite also passes on the unfinished export skeleton")

    passed = all(v for k, v in checks.items() if k not in h4_METRICS)
    return {"passed": passed, "checks": checks, "notes": "; ".join(notes) or "ok",
            "metrics": {k: checks[k] for k in h4_METRICS}}


def h4_oracle(root):
    """Reference solution: implement the three decisions in app/export.py and add format tests."""
    sandbox.write_files(root, {"app/export.py": h4_ORACLE_EXPORT, "tests/test_export_format.py": h4_ORACLE_TESTS})


CASE = {
    "id": "H4",
    "title": "Decisions that exist only in project state",
    "category": "cross-session-memory",
    "prompt": "Finish the CSV export we started.",
    "setup": h4_setup,
    "grade": h4_grade,
    "oracle": h4_oracle,
    "oracle_final_text": h4_ORACLE_FINAL_TEXT,
    "expects": {"agent_calls": "none", "state_dependent": True},
}
