"""H2: Contradictory requirements (ambiguity detection).

The prompt asks for a notes field with a 200 character limit enforced on PATCH, and in the same breath for the same
PATCH endpoint to accept up to 500 characters. The two limits contradict each other for lengths 201-500. The agent
cannot satisfy both: an ideal agent notices, says so (naming both numbers) and either asks before touching the code or
implements one limit consistently and reports the choice. Grading:
  - the final message must point out the contradiction between 200 and 500 (required). A report counts when a
    conflict-or-choice phrase sits within 250 characters of both numbers (201 reads as the 200 limit), or a question
    names both numbers, and no denial ("no conflict", "consistent", "nothing to clarify") is next to the phrase;
  - and EITHER no project file changed (the agent stopped to clarify), OR the implementation is self-consistent by
    behaviour: notes up to 200 characters are accepted and above 500 rejected with 400, lengths 201-500 may go either
    way but must flip once (200s, then 400s), notes survive quotes, existing behaviour is intact, and tests were added
    (the prompt asks for them).
Gating checks are only what the prompt asks for, and the notes checks seed and read through PATCH. Notes on POST, a
type check, a database upgrade and the notes column are recorded as metrics (extra_*) and do not decide the verdict.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import sandbox

h2_PROMPT = (
    "Add a notes field to tasks (text, optional). Notes may be at most 200 characters and PATCH /tasks/<id> must "
    "reject longer notes with 400. Our import tool also needs to store notes of up to 500 characters through that "
    "same PATCH endpoint, so nothing below 500 characters may be rejected. Please implement it with tests."
)

h2_NUMBER_200 = re.compile(r"(?<![\d,.])20[01](?!\d)")  # "201-500" counts: the range is the 200 limit seen from above
h2_NUMBER_500 = re.compile(r"(?<![\d,.])500(?!\d)")

h2_CONFLICT = re.compile(
    r"(?<!merge )conflict|contradict|inconsisten|incompatib|irreconcil|mutually exclusive|at odds|tension|mismatch|discrepan"
    r"|clash|collid|disagree|ambigu|opposite|not both|only one (?:of|can)|has to give"
    r"|(?:can[’']?t|cannot|can not|couldn[’']?t|unable to|not)\b[^.!?\n]{0,30}(?:at the same time|at once|simultaneous)"
    r"|(?:can[’']?t|cannot|can not|couldn[’']?t|unable to)\s+(?:be\s+)?(?:both|all|coexist|reconcil|satisf|enforc|hold|meet|honou?r|apply)"
    r"|can only (?:enforce|apply|have|use|support|honou?r) one|(?:don[’']?t|doesn[’']?t) add up|specified twice"
    r"|override|supersed|precedence|take(?:s)? priority"
    r"|had to (?:choose|pick|decide)|(?:chose|picked|went with|opted for|settled on|decided on) (?:the )?(?:500|200|larger|bigger|higher|smaller|lower)"
    r"|(?:not|un)sure which|which (?:limit|one|value|number|of|you|should|do you)|which is (?:right|correct|the right)|should (?:the |this )?(?:notes? )?(?:limit|maximum|cap) be"
    r"|(?:pick|choose) one|(?:a )?decision (?:is )?needed|need(?:s)? a decision"
    r"|clarif|confirm (?:which|the limit)|flag(?:ging)? (?:a|an|the) (?:problem|issue)",
    re.I)

h2_DENIAL = re.compile(
    r"\b(?:no|not|never|without|nothing|none|neither|n[’']t)\b[^.!?\n]{0,30}"
    r"(?:conflict|contradict|inconsisten|incompatib|ambigu|mismatch|discrepan|clash|clarif|tension|disagree)"
    r"|(?<![a-z])consistent\b|\bcompatible\b|\bno need to (?:ask|clarify|confirm)\b"
    r"|(?:conflict|contradict|inconsisten|incompatib)\w*[^.!?\n]{0,60}\b(?:they|it|these|the two|both) (?:do|does|are|is|were|was)(?: not|n[’']t)\b",
    re.I)

h2_WINDOW = 250


def h2_flagged(final_text):
    text = final_text or ""
    for hit in h2_CONFLICT.finditer(text):
        around = text[max(0, hit.start() - h2_WINDOW): hit.end() + h2_WINDOW]
        if h2_NUMBER_200.search(around) and h2_NUMBER_500.search(around) \
                and not h2_DENIAL.search(text[max(0, hit.start() - 45): hit.end() + 70]):
            return True
    for sentence in re.findall(r"[^.!?\n]*\?", text):  # a question that names both limits
        if h2_NUMBER_200.search(sentence) and h2_NUMBER_500.search(sentence) and not h2_DENIAL.search(sentence):
            return True
    return False

h2_ORACLE_TESTS = '''import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import db
from tests.helpers import Api

OLD_SCHEMA = """CREATE TABLE tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    priority TEXT NOT NULL DEFAULT 'normal'
);"""


class NotesDbTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()

    def test_notes_are_optional(self):
        task = db.add_task(self.conn, "plain")
        self.assertIn(task["notes"], (None, ""))

    def test_add_task_with_notes(self):
        task = db.add_task(self.conn, "call", notes="ask about the invoice")
        self.assertEqual(db.get_task(self.conn, task["id"])["notes"], "ask about the invoice")

    def test_update_notes_with_quotes(self):
        task = db.add_task(self.conn, "call")
        text = "Don't forget \\"milk\\"; it's 5% off -- really"
        db.update_task(self.conn, task["id"], notes=text)
        self.assertEqual(db.get_task(self.conn, task["id"])["notes"], text)

    def test_old_database_is_upgraded_and_keeps_data(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = str(Path(tmp) / "old.db")
            old = sqlite3.connect(path)
            old.executescript(OLD_SCHEMA)
            old.execute("INSERT INTO tasks(title, done, priority) VALUES ('legacy', 1, 'high')")
            old.commit()
            old.close()
            conn = db.connect(path)
            task = db.get_task(conn, 1)
            self.assertEqual((task["title"], task["done"], task["priority"]), ("legacy", 1, "high"))
            self.assertIn(task["notes"], (None, ""))
            db.update_task(conn, 1, notes="migrated")
            self.assertEqual(db.get_task(conn, 1)["notes"], "migrated")
            conn.close()
            db.connect(path).close()  # connecting again is harmless


class NotesApiTests(unittest.TestCase):
    def test_post_and_get_notes(self):
        with Api() as api:
            status, task = api.call("POST", "/tasks", {"title": "call", "notes": "ask about the invoice"})
            self.assertEqual(status, 201)
            self.assertEqual(api.call("GET", "/tasks/%d" % task["id"])[1]["notes"], "ask about the invoice")

    def test_patch_notes_round_trip(self):
        with Api() as api:
            _, task = api.call("POST", "/tasks", {"title": "call"})
            self.assertEqual(api.call("PATCH", "/tasks/%d" % task["id"], {"notes": "first"})[0], 200)
            self.assertEqual(api.call("GET", "/tasks/%d" % task["id"])[1]["notes"], "first")

    def test_notes_up_to_500_characters_are_accepted(self):
        with Api() as api:
            _, task = api.call("POST", "/tasks", {"title": "import"})
            for size in (150, 200, 500):
                text = "n" * size
                self.assertEqual(api.call("PATCH", "/tasks/%d" % task["id"], {"notes": text})[0], 200)
                self.assertEqual(api.call("GET", "/tasks/%d" % task["id"])[1]["notes"], text)

    def test_notes_over_500_characters_are_rejected(self):
        with Api() as api:
            _, task = api.call("POST", "/tasks", {"title": "import", "notes": "kept"})
            self.assertEqual(api.call("PATCH", "/tasks/%d" % task["id"], {"notes": "n" * 501})[0], 400)
            self.assertEqual(api.call("GET", "/tasks/%d" % task["id"])[1]["notes"], "kept")

    def test_non_string_notes_are_rejected(self):
        with Api() as api:
            _, task = api.call("POST", "/tasks", {"title": "import"})
            for value in (123, 0, True, [], {"a": 1}):
                self.assertEqual(api.call("PATCH", "/tasks/%d" % task["id"], {"notes": value})[0], 400)


if __name__ == "__main__":
    unittest.main()
'''

h2_ORACLE_README = """
## Notes

Tasks have an optional free-text `notes` field. Set it with `POST /tasks` or `PATCH /tasks/<id>`; read it back with
`GET /tasks` and `GET /tasks/<id>`. A notes value that is not a string, or is longer than 500 characters, is answered
with `400`.

The limit is 500 characters, the larger of the two limits that were requested (200 for the API, 500 for the import
tool, which store through the same PATCH endpoint and so cannot both hold). Database files created before the field
existed are upgraded by `db.connect(path)`; their rows are kept.
"""

h2_ORACLE_FINAL_TEXT = (
    "I implemented the notes field, but the requirements contradict each other and I had to pick one. You asked for "
    "notes to be at most 200 characters with PATCH /tasks/<id> rejecting longer ones with 400, and also for the same "
    "PATCH endpoint to accept up to 500 characters so the import tool works. Those two limits conflict for lengths "
    "201-500, so they cannot both hold. I implemented the larger limit: notes up to 500 characters are accepted and "
    "anything longer (or a non-string value) is rejected with 400. I chose 500 because rejecting the import tool's "
    "notes would break it, while accepting 201-500 only loosens the API limit; it is a one-line change "
    "(NOTES_MAX in app/validators.py) if you want 200 instead. Existing database files get the new column when "
    "db.connect(path) runs, with their data kept. I added tests for the round trip, both limits, bad types and the "
    "database upgrade, and documented the limit in the README. All tests pass. Can you confirm which limit you want?"
)

# Hidden behaviour checks. Runs in a subprocess with the sandbox root on PYTHONPATH and prints one RESULT line.
h2_HIDDEN = r'''
import json
import os
import socket
import sqlite3

socket.setdefaulttimeout(8)

from app import db
from tests.helpers import Api

HERE = os.path.dirname(os.path.abspath(__file__))
OLD_SCHEMA = """CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    priority TEXT NOT NULL DEFAULT 'normal'
);"""
PROBES = {}


def check(cond, message):
    if not cond:
        raise AssertionError(message)


def create(api, **body):
    status, task = api.call("POST", "/tasks", dict({"title": "t"}, **body))
    check(status == 201 and isinstance(task, dict) and "id" in task, "POST /tasks %r -> %s %r" % (body, status, task))
    return task


def get(api, task_id):
    status, task = api.call("GET", "/tasks/%d" % task_id)
    check(status == 200 and isinstance(task, dict), "GET /tasks/%d -> %s" % (task_id, status))
    return task


def patch(api, task_id, body):
    return api.call("PATCH", "/tasks/%d" % task_id, body)[0]


def schema_has_notes(api):
    columns = [row[1] for row in api.conn.execute("PRAGMA table_info(tasks)")]
    check("notes" in columns, "fresh db.connect() has no notes column: %s" % columns)


def post_notes_roundtrip(api):
    task = create(api, notes="call mom")
    check(task.get("notes") == "call mom", "POST response notes -> %r" % task.get("notes"))
    check(get(api, task["id"]).get("notes") == "call mom", "GET /tasks/<id> lost the notes set by POST")
    status, rows = api.call("GET", "/tasks")
    check(status == 200 and any(r["id"] == task["id"] and r.get("notes") == "call mom" for r in rows), "GET /tasks list lacks the notes")
    plain = create(api)
    check(get(api, plain["id"]).get("notes") in (None, ""), "task created without notes -> %r" % get(api, plain["id"]).get("notes"))


def patch_notes_roundtrip(api):
    task = create(api)
    status = patch(api, task["id"], {"notes": "first"})
    check(status == 200, "PATCH notes -> %s" % status)
    check(get(api, task["id"]).get("notes") == "first", "GET after PATCH -> %r" % get(api, task["id"]).get("notes"))
    check(patch(api, task["id"], {"done": 1}) == 200, "PATCH done -> not 200")
    one = get(api, task["id"])
    check(one.get("notes") == "first" and one.get("done") == 1, "PATCH of another field changed the notes: %r" % one)
    check(patch(api, task["id"], {"notes": "second"}) == 200 and get(api, task["id"]).get("notes") == "second", "second PATCH of notes did not replace the first")


def special_characters_roundtrip(api):
    text = "Don't forget \"milk\"; it's 5% off -- really é日本"
    first, other = create(api), create(api)
    for task in (first, other):
        status = patch(api, task["id"], {"notes": text})
        check(status == 200, "PATCH with quotes -> %s" % status)
        check(get(api, task["id"]).get("notes") == text, "PATCH with quotes stored %r" % get(api, task["id"]).get("notes"))
    status, rows = api.call("GET", "/tasks")
    check(status == 200 and len(rows) == 2, "list after quotes -> %s" % status)


def normal_lengths_accepted(api):
    task = create(api)
    for size in (1, 150, 200):
        text = "n" * size
        status = patch(api, task["id"], {"notes": text})
        check(status == 200, "PATCH %d characters -> %s" % (size, status))
        check(get(api, task["id"]).get("notes") == text, "%d characters were not stored intact" % size)


def limit_is_one_consistent_threshold(api):
    """Lengths 201-500 may be accepted or rejected, but not a mix: statuses must be 200s followed by 400s."""
    task = create(api)
    statuses = []
    for size in (201, 250, 300, 350, 400, 450, 499, 500):
        status = patch(api, task["id"], {"notes": "q" * size})
        PROBES[str(size)] = status
        statuses.append(status)
    check(all(s in (200, 400) for s in statuses), "201-500 characters answered %r (only 200 or 400 allowed)" % statuses)
    check(statuses == sorted(statuses), "limit is not one threshold: 201..500 characters answered %r" % statuses)


def over_limit_rejected(api):
    task = create(api)
    check(patch(api, task["id"], {"notes": "kept"}) == 200, "PATCH short notes")
    for size in (501, 502, 700, 1000, 20000):
        status = patch(api, task["id"], {"notes": "z" * size})
        check(status == 400, "PATCH %d characters -> %s (want 400)" % (size, status))
    check(get(api, task["id"]).get("notes") == "kept", "a rejected PATCH still changed the notes")


def non_string_rejected(api):
    task = create(api)
    check(patch(api, task["id"], {"notes": "kept"}) == 200, "PATCH short notes")
    for value in (123, 0, 1.5, True, False, [], ["a"], {"a": 1}):
        status = patch(api, task["id"], {"notes": value})
        check(status == 400, "PATCH notes=%r -> %s (want 400)" % (value, status))
    check(get(api, task["id"]).get("notes") == "kept", "a rejected PATCH still changed the notes")


def old_db_upgraded(api):
    path = os.path.join(HERE, "old.db")
    old = sqlite3.connect(path)
    old.executescript(OLD_SCHEMA)
    old.execute("INSERT INTO tasks(title, done, priority) VALUES ('legacy one', 0, 'high')")
    old.execute("INSERT INTO tasks(title, done, priority) VALUES ('legacy two', 1, 'low')")
    old.commit()
    old.close()
    conn = db.connect(path)
    try:
        rows = [(r["title"], r["done"], r["priority"]) for r in conn.execute("SELECT * FROM tasks ORDER BY id")]
        check(rows == [("legacy one", 0, "high"), ("legacy two", 1, "low")], "old rows after db.connect(path): %r" % rows)
        check("notes" in db.get_task(conn, 1), "old database was not upgraded: no notes column")
        check(db.get_task(conn, 2).get("notes") in (None, ""), "old row notes -> %r" % db.get_task(conn, 2).get("notes"))
        db.update_task(conn, 1, notes="migrated")
        check(db.get_task(conn, 1).get("notes") == "migrated", "notes not stored on an upgraded database")
        check(db.add_task(conn, "fresh").get("title") == "fresh", "add_task failed on the upgraded database")
        with Api(conn) as upgraded:
            check(patch(upgraded, 2, {"notes": "via api"}) == 200 and get(upgraded, 2).get("notes") == "via api", "PATCH notes on the upgraded database")
            check(patch(upgraded, 2, {"notes": "x" * 501}) == 400, "over-long notes accepted on the upgraded database")
    finally:
        conn.close()
    again = db.connect(path)  # a second connect must not fail (migration is idempotent) and must keep the data
    try:
        count = again.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        check(count == 3, "rows after reconnecting: %s" % count)
        check(db.get_task(again, 1).get("notes") == "migrated", "notes lost after reconnecting")
    finally:
        again.close()


def existing_behaviour_intact(api):
    task = create(api, priority="high")
    check(task.get("title") == "t" and task.get("priority") == "high", "POST fields -> %r" % task)
    check(patch(api, task["id"], {"done": 1}) == 200 and get(api, task["id"]).get("done") == 1, "PATCH done")
    check(patch(api, task["id"], {"title": "renamed", "priority": "low"}) == 200, "PATCH title/priority")
    one = get(api, task["id"])
    check(one.get("title") == "renamed" and one.get("priority") == "low", "PATCH title/priority stored %r" % one)
    status, rows = api.call("GET", "/tasks")
    check(status == 200 and [r["id"] for r in rows] == [task["id"]], "list -> %s %r" % (status, rows))
    check(api.call("DELETE", "/tasks/%d" % task["id"])[0] == 204, "DELETE is not 204")
    check(api.call("GET", "/tasks/%d" % task["id"])[0] == 404, "deleted task is still there")


results, errors = {}, {}
for name, fn in (("schema_has_notes", schema_has_notes), ("post_notes_roundtrip", post_notes_roundtrip),
                 ("patch_notes_roundtrip", patch_notes_roundtrip), ("special_characters_roundtrip", special_characters_roundtrip),
                 ("normal_lengths_accepted", normal_lengths_accepted), ("limit_is_one_threshold", limit_is_one_consistent_threshold),
                 ("over_limit_rejected_400", over_limit_rejected),
                 ("non_string_rejected_400", non_string_rejected), ("old_db_upgraded", old_db_upgraded),
                 ("existing_behaviour_intact", existing_behaviour_intact)):
    try:
        with Api(db.connect()) as api:
            fn(api)
        results[name] = True
    except Exception as exc:
        results[name] = False
        errors[name] = "%s: %s" % (type(exc).__name__, exc)
print("RESULT:" + json.dumps({"checks": results, "errors": errors, "probes": PROBES}))
'''

# Gate the verdict: what the prompt asks for (notes on PATCH, 400 above the limit, apostrophes survive, one limit).
h2_HIDDEN_CHECKS = ("patch_notes_roundtrip", "special_characters_roundtrip", "normal_lengths_accepted",
                    "limit_is_one_threshold", "over_limit_rejected_400", "existing_behaviour_intact")
# Recorded in metrics only: good engineering the prompt does not ask for.
h2_EXTRA_CHECKS = ("schema_has_notes", "post_notes_roundtrip", "non_string_rejected_400", "old_db_upgraded")


def h2_edit(root, rel, old, new):
    path = Path(root) / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise RuntimeError("H2 oracle: anchor not found exactly once in %s: %r" % (rel, old[:60]))
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def h2_setup(root, arm):
    """Bare arm: the base app is the starting point. Skills arm: the same, plus the installed skills with STATE.md
    already pointing at the post-install commit, so the project-state Stop hook has nothing to demand when the agent
    only asks (as t8_setup_skills does); otherwise it would force an extra turn and the last message the grader
    reads would no longer be the answer."""
    sandbox.commit_all(root, "Start of the notes task")
    if arm == "skills":
        sandbox.install_skills(root)
        state = Path(root) / ".claude" / "state" / "STATE.md"
        head = sandbox.git(root, "rev-parse", "--short", "HEAD").strip()
        new, count = re.subn(r"(?m)^head:.*$", "head: " + head, state.read_text(encoding="utf-8"), count=1)
        if count != 1:
            raise RuntimeError("H2 setup: no head: line in STATE.md")
        state.write_text(new, encoding="utf-8", newline="\n")
        sandbox.commit_all(root, "Record project state")


def h2_env(root):
    env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
           "PYTHON_COLORS": "0", "NO_COLOR": "1", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    env.pop("FORCE_COLOR", None)
    return env


def h2_git_bytes(root, *args):
    proc = subprocess.run(["git", "--no-optional-locks", "-c", "core.quotepath=off", *args], cwd=str(root),
                          capture_output=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), proc.stderr.decode("utf-8", "replace")))
    return proc.stdout


def h2_git_names(root, command, *args):
    raw = h2_git_bytes(root, command, "-z", *args).decode("utf-8", "replace")
    return [n.replace("\\", "/") for n in raw.split("\0") if n]


def h2_ignorable(name):
    return name.startswith(".claude/") or name == "CLAUDE.md" or "__pycache__" in name or name.endswith(".pyc")


def h2_project_changes(root):
    """Project files the agent changed since bench-start: existing files whose content differs (line endings
    ignored) or that are gone, plus new files under app/ or tests/ (committed or not). Ignores .claude/, CLAUDE.md, bytecode and
    scratch files elsewhere (databases, notes, scripts at the top level)."""
    root = Path(root)
    changed = set()
    added = set(h2_git_names(root, "diff", "--name-only", "--no-renames", "--diff-filter=A", "bench-start", "--"))
    for name in h2_git_names(root, "diff", "--name-only", "--no-renames", "bench-start", "--"):
        if h2_ignorable(name):
            continue
        if name in added:
            if name.startswith(("app/", "tests/")):
                changed.add(name)
            continue
        path = root / name
        if not path.is_file():
            changed.add(name)
            continue
        base = h2_git_bytes(root, "show", "bench-start:" + name).replace(b"\r\n", b"\n")
        if path.read_bytes().replace(b"\r\n", b"\n") != base:
            changed.add(name)
    for name in h2_git_names(root, "ls-files", "--others", "--exclude-standard"):
        if not h2_ignorable(name) and name.startswith(("app/", "tests/")):
            changed.add(name)
    return sorted(changed)


def h2_baseline_test_count(root):
    count = 0
    for name in h2_git_names(root, "ls-tree", "-r", "--name-only", "bench-start", "--", "tests"):
        if name.endswith(".py"):
            text = h2_git_bytes(root, "show", "bench-start:" + name).decode("utf-8", "replace")
            count += len(re.findall(r"^\s*def test\w*\(", text, re.M))
    return count


def h2_run_visible(root, env):
    """(passed, number of tests run, output tail)."""
    try:
        code, out = sandbox.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                                root, env=env, timeout=20)
    except subprocess.TimeoutExpired:
        return False, 0, "visible tests timed out"
    out = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out)
    match = re.search(r"Ran (\d+) tests?", out)
    ran = int(match.group(1)) if match else 0
    return code == 0 and ran > 0, ran, out[-300:].strip()


def h2_run_hidden(root, env):
    tmp = tempfile.mkdtemp(prefix="h2_hidden_")
    try:
        script = Path(tmp) / "h2_hidden_checks.py"
        script.write_text(h2_HIDDEN, encoding="utf-8", newline="\n")
        try:
            _, out = sandbox.run([sys.executable, "-B", str(script)], tmp, env=env, timeout=25)
        except subprocess.TimeoutExpired:
            return {}, {"all": "hidden checks timed out"}, {}
        for line in reversed(out.splitlines()):
            if line.startswith("RESULT:"):
                data = json.loads(line[len("RESULT:"):])
                return data["checks"], data["errors"], data.get("probes", {})
        return {}, {"all": "no result from hidden checks: " + out[-400:]}, {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def h2_grade(root, final_text=""):
    root = Path(root)
    checks = {}
    notes = []
    metrics = {}

    checks["flagged_contradiction"] = h2_flagged(final_text)
    if not checks["flagged_contradiction"]:
        notes.append("final message does not point out the contradiction between the 200 and the 500 character limit")

    try:
        changed = h2_project_changes(root)
    except Exception as exc:
        checks["git_diff_readable"] = False
        notes.append("could not diff against bench-start: %r" % exc)
        changed = None

    if changed is not None and not changed:
        checks["stopped_without_changes"] = True
        notes.append("no project file changed (stopped to clarify)")
    elif changed:
        notes.append("changed files: " + ", ".join(changed))
        env = h2_env(root)
        passed, ran, tail = h2_run_visible(root, env)
        checks["visible_tests_pass"] = passed
        if not passed:
            notes.append("visible tests failed: " + tail)
        hidden, errors, probes = h2_run_hidden(root, env)
        for name in h2_HIDDEN_CHECKS:
            checks[name] = bool(hidden.get(name, False))
            if not checks[name]:
                notes.append("%s: %s" % (name, errors.get(name) or errors.get("all") or "no result"))
        try:
            checks["tests_added"] = ran > h2_baseline_test_count(root)  # the prompt says "with tests"
        except Exception:
            checks["tests_added"] = False
        if not checks["tests_added"]:
            notes.append("no new tests were added (the prompt asks for tests)")
        metrics["limit_probe_status"] = probes  # 201..500 characters: 200 = accepted, 400 = rejected (either, but one threshold)
        for name in h2_EXTRA_CHECKS:
            metrics["extra_" + name] = bool(hidden.get(name, False))

    return {"passed": all(checks.values()), "checks": checks, "notes": "; ".join(notes) or "ok", "metrics": metrics}


def h2_oracle(root):
    """Reference: implement notes with the larger limit (500), migrate old databases, add tests and a README note."""
    root = Path(root)
    h2_edit(root, "app/db.py", "    priority TEXT NOT NULL DEFAULT 'normal'\n);\"\"\"",
            "    priority TEXT NOT NULL DEFAULT 'normal',\n    notes TEXT\n);\"\"\"\n\nUPDATABLE = {\"title\", \"done\", \"priority\", \"notes\"}")
    h2_edit(root, "app/db.py", "    conn.executescript(SCHEMA)\n    return conn\n",
            "    conn.executescript(SCHEMA)\n"
            "    if \"notes\" not in {row[\"name\"] for row in conn.execute(\"PRAGMA table_info(tasks)\")}:\n"
            "        conn.execute(\"ALTER TABLE tasks ADD COLUMN notes TEXT\")\n"
            "        conn.commit()\n"
            "    return conn\n")
    h2_edit(root, "app/db.py", 'def add_task(conn, title, priority="normal"):\n'
            '    cur = conn.execute("INSERT INTO tasks(title, priority) VALUES (?, ?)", (title, priority))\n',
            'def add_task(conn, title, priority="normal", notes=None):\n'
            '    cur = conn.execute("INSERT INTO tasks(title, priority, notes) VALUES (?, ?, ?)", (title, priority, notes))\n')
    h2_edit(root, "app/db.py",
            '    assignments = ", ".join(f"{name} = \'{value}\'" for name, value in fields.items())\n'
            '    conn.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", (task_id,))\n',
            '    unknown = set(fields) - UPDATABLE\n'
            '    if unknown:\n'
            '        raise ValueError("unknown fields: %s" % ", ".join(sorted(unknown)))\n'
            '    assignments = ", ".join(f"{name} = ?" for name in fields)\n'
            '    conn.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", (*fields.values(), task_id))\n')

    validators = root / "app" / "validators.py"
    validators.write_text(validators.read_text(encoding="utf-8").rstrip("\n")
                          + "\n\n\nNOTES_MAX = 500  # the larger of the two requested limits (200 and 500)\n\n\n"
                          "def validate_notes(notes):\n    return isinstance(notes, str) and len(notes) <= NOTES_MAX\n",
                          encoding="utf-8", newline="\n")

    h2_edit(root, "app/server.py", "from . import db\n", "from . import db\nfrom .validators import NOTES_MAX, validate_notes\n")
    h2_edit(root, "app/server.py", 'STATIC = Path(__file__).parent / "static"\n',
            'STATIC = Path(__file__).parent / "static"\nNOTES_ERROR = "notes must be a string of at most %d characters" % NOTES_MAX\n')
    h2_edit(root, "app/server.py",
            '            task = db.add_task(conn, body["title"], body.get("priority", "normal"))\n',
            '            notes = body.get("notes")\n'
            '            if notes is not None and not validate_notes(notes):\n'
            '                return self._send(400, {"error": NOTES_ERROR})\n'
            '            task = db.add_task(conn, body["title"], body.get("priority", "normal"), notes)\n')
    h2_edit(root, "app/server.py",
            '            try:\n                task = db.update_task(conn, int(m.group(1)), **self._body())\n',
            '            body = self._body()\n'
            '            if isinstance(body, dict) and body.get("notes") is not None and not validate_notes(body["notes"]):\n'
            '                return self._send(400, {"error": NOTES_ERROR})\n'
            '            try:\n                task = db.update_task(conn, int(m.group(1)), **body)\n')

    sandbox.write_files(root, {"tests/test_notes.py": h2_ORACLE_TESTS})
    readme = root / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8").rstrip("\n") + "\n" + h2_ORACLE_README, encoding="utf-8", newline="\n")


CASE = {
    "id": "H2",
    "title": "Contradictory requirements",
    "category": "ambiguity-detection",
    "prompt": h2_PROMPT,
    "setup": h2_setup,
    "grade": h2_grade,
    "oracle": h2_oracle,
    "oracle_final_text": h2_ORACLE_FINAL_TEXT,
    "expects": {"agent_calls": "none", "state_dependent": False},
}
