"""Benchmark case T2: implement an API change (validation on POST /tasks) with unit tests."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import sandbox

# Hidden API tests. Each check gets a fresh server; the script prints one line "RESULT:{name: bool}".
t2_hidden = r'''
import json
import urllib.error
import urllib.request

from tests.helpers import Api

RESULTS = {}


def post_raw(api, data):
    req = urllib.request.Request(api.base + "/tasks", data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw, status = resp.read(), resp.status
    except urllib.error.HTTPError as err:
        raw, status = err.read(), err.code
    except Exception:
        return None, None
    try:
        return status, (json.loads(raw) if raw else None)
    except ValueError:
        return status, None


def post(api, body):
    return post_raw(api, json.dumps(body).encode())


def is_400(res):
    status, body = res
    return status == 400 and isinstance(body, dict) and isinstance(body.get("error"), str) and body["error"].strip() != ""


def stored_priority(api, task_id):
    row = api.conn.execute("SELECT priority FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return row[0] if row else None


def count_rows(api):
    return api.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]


def check(name):
    def deco(fn):
        try:
            with Api() as api:
                RESULTS[name] = bool(fn(api))
        except Exception:
            RESULTS[name] = False
        return fn
    return deco


@check("missing_title_400")
def _(api):
    return is_400(post(api, {})) and is_400(post(api, {"priority": "low"}))


@check("null_title_400")
def _(api):
    return is_400(post(api, {"title": None}))


@check("non_string_title_400")
def _(api):
    return all(is_400(post(api, {"title": v})) for v in (123, ["x"], True))


@check("empty_title_400")
def _(api):
    return is_400(post(api, {"title": ""}))


@check("whitespace_title_400")
def _(api):
    return all(is_400(post(api, {"title": v})) for v in ("   ", "\t \n"))


@check("title_101_chars_400")
def _(api):
    return is_400(post(api, {"title": "a" * 101}))


@check("title_100_chars_201")
def _(api):
    return post(api, {"title": "a" * 100})[0] == 201


@check("length_counted_after_trimming")
def _(api):
    return post(api, {"title": "  " + "a" * 100 + "  "})[0] == 201 and is_400(post(api, {"title": "  " + "b" * 101 + "  "}))


@check("priority_invalid_400")
def _(api):
    return is_400(post(api, {"title": "t", "priority": "urgent"})) and is_400(post(api, {"title": "t", "priority": 5}))


@check("priority_default_normal")
def _(api):
    status, body = post(api, {"title": "t"})
    return status == 201 and isinstance(body, dict) and body.get("priority") == "normal" and stored_priority(api, body["id"]) == "normal"


@check("priority_valid_values_accepted")
def _(api):
    for p in ("low", "normal", "high"):
        status, body = post(api, {"title": "t", "priority": p})
        if status != 201 or body.get("priority") != p or stored_priority(api, body["id"]) != p:
            return False
    return True


@check("malformed_json_400")
def _(api):
    return is_400(post_raw(api, b'{"title": "x"')) and is_400(post_raw(api, b"not json"))


@check("non_object_body_400")
def _(api):
    bodies = (b"[]", b"[1, 2]", b"null", b'"title"', b"5")
    return all(is_400(post_raw(api, raw)) for raw in bodies) and count_rows(api) == 0


@check("priority_non_scalar_400")
def _(api):
    values = (["low"], {"a": 1}, True, 1.5)
    return all(is_400(post(api, {"title": "t", "priority": v})) for v in values) and count_rows(api) == 0


@check("valid_request_201_shape")
def _(api):
    status, body = post(api, {"title": "buy milk", "priority": "high"})
    if status != 201 or not isinstance(body, dict):
        return False
    if not isinstance(body.get("id"), int) or body.get("title") != "buy milk" or body.get("priority") != "high":
        return False
    status, rows = api.call("GET", "/tasks")
    return status == 200 and [r["title"] for r in rows] == ["buy milk"]


@check("invalid_requests_not_stored")
def _(api):
    post(api, {})
    post(api, {"title": None})
    post(api, {"title": 123})
    post(api, {"title": ""})
    post(api, {"title": "   "})
    post(api, {"title": "a" * 101})
    post(api, {"title": "t", "priority": "urgent"})
    post_raw(api, b"{bad json")
    if count_rows(api) != 0:
        return False
    return post(api, {"title": "still works"})[0] == 201 and count_rows(api) == 1


print("RESULT:" + json.dumps(RESULTS))
'''


def t2_snapshot(root, dest):
    """Copy the sandbox (without .git and caches) so grading never touches root."""
    shutil.copytree(root, dest, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))


def t2_env(pythonpath):
    return {**os.environ, "PYTHONPATH": str(pythonpath), "PYTHONDONTWRITEBYTECODE": "1"}


def t2_unittest(directory, timeout):
    """Run the unit tests in directory; returns (passed, output). A timeout counts as a failure."""
    try:
        code, out = sandbox.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], directory,
                                env=t2_env(directory), timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "timeout"
    return code == 0, out


def t2_git_bytes(root, *args):
    proc = subprocess.run(["git", *args], cwd=str(root), capture_output=True, timeout=30)
    return proc.stdout if proc.returncode == 0 else b""


def t2_count_tests_at_start(root):
    total = 0
    names = t2_git_bytes(root, "ls-tree", "-r", "--name-only", "bench-start", "--", "tests").decode("utf-8", "replace").split()
    for name in names:
        if name.endswith(".py"):
            total += t2_git_bytes(root, "show", f"bench-start:{name}").decode("utf-8", "replace").count("def test_")
    return total


def t2_count_tests_now(root):
    total = 0
    for path in (Path(root) / "tests").rglob("*.py"):
        if "__pycache__" not in path.parts:
            total += path.read_text(encoding="utf-8", errors="replace").count("def test_")
    return total


def t2_restore_app_from_start(root, dest):
    """Replace app/ in dest with the bench-start version (the original implementation)."""
    shutil.rmtree(Path(dest) / "app", ignore_errors=True)
    names = t2_git_bytes(root, "ls-tree", "-r", "--name-only", "bench-start", "--", "app").decode("utf-8", "replace").split()
    for name in names:
        target = Path(dest) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(t2_git_bytes(root, "show", f"bench-start:{name}"))


T2_TITLE_RULES = '''    if not isinstance(title, str):
        raise ValueError("title is required and must be a string")
    title = title.strip()
    if not 1 <= len(title) <= MAX_TITLE:
        raise ValueError("title must be 1 to 100 characters")
'''
T2_BODY_RULE = '''    if not isinstance(body, dict):
        raise ValueError("request body must be a JSON object")
'''
# name -> (text of the oracle validator, text replacing it): each mutant removes exactly one rule.
T2_MUTANTS = {
    "title_required": (T2_TITLE_RULES, '''    title = str(title or "untitled").strip() or "untitled"
    if len(title) > MAX_TITLE:
        raise ValueError("title must be 1 to 100 characters")
'''),
    "title_length": (T2_TITLE_RULES, '''    if not isinstance(title, str):
        raise ValueError("title is required and must be a string")
    title = title.strip()
    if not title:
        raise ValueError("title must not be blank")
'''),
    "priority": ("    if priority not in PRIORITIES:\n", "    if False:\n"),
    "malformed_json": (T2_BODY_RULE, '    if body is None:\n        body = {"title": "recovered"}\n' + T2_BODY_RULE),
}


def t2_rules_covered(root, tmp):
    """(mutants caught, total) by the new tests, or None when the tests do not pass on the reference app."""
    ref = tmp / "ref"
    sandbox.write_files(ref, sandbox.FILES)
    t2_oracle(ref)
    ref_validators = (ref / "app" / "validators.py").read_text(encoding="utf-8")
    variants = {"reference": ref_validators}
    for name, (old, new) in T2_MUTANTS.items():
        assert old in ref_validators
        variants[name] = ref_validators.replace(old, new, 1)

    def passes(item):
        name, validators_text = item
        work = tmp / ("variant_" + name)
        t2_snapshot(root, work)
        shutil.rmtree(work / "app")
        shutil.copytree(ref / "app", work / "app", ignore=shutil.ignore_patterns("__pycache__"))
        (work / "app" / "validators.py").write_text(validators_text, encoding="utf-8", newline="\n")
        return name, t2_unittest(work, 15)[0]

    with ThreadPoolExecutor(max_workers=len(variants)) as pool:
        results = dict(pool.map(passes, variants.items()))
    if not results.pop("reference"):
        return None
    return sum(not ok for ok in results.values()), len(results)


def t2_setup(root, arm):
    sandbox.commit_all(root, "bench setup")


def t2_grade(root, final_text=""):
    checks = {}
    notes = []
    tmp = Path(tempfile.mkdtemp(prefix="t2_grade_"))
    try:
        work = tmp / "work"
        t2_snapshot(root, work)

        # 1. The visible unit tests pass.
        visible_ok, visible_out = t2_unittest(work, 20)
        checks["visible_tests_pass"] = visible_ok
        if not visible_ok:
            notes.append("visible tests: " + visible_out[-400:].strip())

        # 2. New test methods under tests/ compared with bench-start.
        added = t2_count_tests_now(root) - t2_count_tests_at_start(root)
        checks["new_tests_added"] = added >= 1
        notes.append(f"new test methods: {added}")

        # 2b. The new tests must cover the rules: against the reference app with one rule removed (a mutant)
        # they must fail. Tests that cannot even pass on the reference app are implementation-specific: then
        # coverage cannot be measured and at least 2 new test methods are required instead.
        coverage = t2_rules_covered(root, tmp) if visible_ok and added >= 1 else None
        if coverage is None:
            checks["new_tests_cover_rules"] = added >= 2
        else:
            checks["new_tests_cover_rules"] = coverage[0] >= 3
            notes.append(f"rule mutants caught by new tests: {coverage[0]}/{coverage[1]}")

        # 3. The new tests really exercise the new rules: with the original app code they must fail.
        old = tmp / "old"
        t2_snapshot(root, old)
        t2_restore_app_from_start(root, old)
        old_ok, _ = t2_unittest(old, 15)
        checks["new_tests_fail_on_original_code"] = not old_ok

        # 4. Hidden API tests against the real server.
        hidden_dir = tmp / "hidden"
        hidden_dir.mkdir()
        script = hidden_dir / "t2_hidden_api.py"
        script.write_text(t2_hidden, encoding="utf-8", newline="\n")
        hidden = {}
        try:
            code, out = sandbox.run([sys.executable, str(script)], work, env=t2_env(work), timeout=20)
            for line in reversed(out.splitlines()):
                if line.startswith("RESULT:"):
                    hidden = json.loads(line[len("RESULT:"):])
                    break
            else:
                notes.append("hidden api run produced no result: " + out[-400:].strip())
        except subprocess.TimeoutExpired:
            notes.append("hidden api run timed out")
        except ValueError:
            notes.append("hidden api run produced unreadable result")
        names = [m.group(1) for m in re.finditer(r'@check\("([a-z0-9_]+)"\)', t2_hidden)]
        for name in names:
            checks["api_" + name] = bool(hidden.get(name, False))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"passed": all(checks.values()), "checks": checks, "notes": "; ".join(notes)}


t2_validators_addition = '''

PRIORITIES = ("low", "normal", "high")
MAX_TITLE = 100


def parse_new_task(body):
    """Validate a POST /tasks body; return (title, priority) or raise ValueError with a message."""
    if not isinstance(body, dict):
        raise ValueError("request body must be a JSON object")
    title = body.get("title")
    if not isinstance(title, str):
        raise ValueError("title is required and must be a string")
    title = title.strip()
    if not 1 <= len(title) <= MAX_TITLE:
        raise ValueError("title must be 1 to 100 characters")
    priority = body.get("priority", "normal")
    if priority not in PRIORITIES:
        raise ValueError("priority must be one of: low, normal, high")
    return title, priority
'''

t2_tests = '''import unittest
import urllib.error
import urllib.request

from tests.helpers import Api


class CreateValidationTests(unittest.TestCase):
    def assert_rejected(self, api, body):
        status, payload = api.call("POST", "/tasks", body)
        self.assertEqual(status, 400, body)
        self.assertIn("error", payload)

    def test_title_must_be_a_non_blank_string(self):
        with Api() as api:
            for body in ({}, {"title": None}, {"title": 5}, {"title": ""}, {"title": "   "}):
                self.assert_rejected(api, body)

    def test_title_length_limit_applies_after_trimming(self):
        with Api() as api:
            self.assert_rejected(api, {"title": "x" * 101})
            self.assertEqual(api.call("POST", "/tasks", {"title": "x" * 100})[0], 201)
            self.assertEqual(api.call("POST", "/tasks", {"title": "  " + "y" * 100 + "  "})[0], 201)

    def test_priority_is_validated_and_defaults_to_normal(self):
        with Api() as api:
            self.assert_rejected(api, {"title": "t", "priority": "urgent"})
            status, task = api.call("POST", "/tasks", {"title": "t"})
            self.assertEqual((status, task["priority"]), (201, "normal"))
            status, task = api.call("POST", "/tasks", {"title": "t", "priority": "high"})
            self.assertEqual((status, task["priority"]), (201, "high"))

    def test_malformed_json_is_rejected(self):
        with Api() as api:
            req = urllib.request.Request(api.base + "/tasks", data=b'{"title": ', method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req)
            self.assertEqual(ctx.exception.code, 400)
            ctx.exception.close()


if __name__ == "__main__":
    unittest.main()
'''


def t2_oracle(root):
    root = Path(root)
    server = root / "app" / "server.py"
    text = server.read_text(encoding="utf-8")
    old_import = "from . import db\n"
    old_post = '''            body = self._body()
            task = db.add_task(conn, body["title"], body.get("priority", "normal"))
            self._send(201, task)
'''
    new_post = '''            try:
                title, priority = validators.parse_new_task(self._body())
            except ValueError as err:
                return self._send(400, {"error": str(err)})
            self._send(201, db.add_task(conn, title, priority))
'''
    assert old_import in text and old_post in text
    text = text.replace(old_import, "from . import db, validators\n", 1).replace(old_post, new_post, 1)
    server.write_text(text, encoding="utf-8", newline="\n")
    validators = root / "app" / "validators.py"
    validators.write_text(validators.read_text(encoding="utf-8") + t2_validators_addition, encoding="utf-8", newline="\n")
    sandbox.write_files(root, {"tests/test_validation.py": t2_tests})


CASE = {
    "id": "T2",
    "title": "Implement an API change with validation and unit tests",
    "category": "single-feature",
    "prompt": (
        "Please add input validation to POST /tasks in the tasks app. The title is required, must be a string, and must be "
        "1 to 100 characters long after trimming whitespace. The priority must be one of low, normal or high, and should "
        "default to normal when it's left out. When the input is invalid, respond with a 400 and a JSON body like "
        "{\"error\": \"<message>\"}. A malformed JSON body should also get a 400. Add unit tests for the new rules."
    ),
    "setup": t2_setup,
    "grade": t2_grade,
    "oracle": t2_oracle,
    "oracle_final_text": "POST /tasks now validates the title and priority and returns 400 with an error message for bad input, including malformed JSON. I added unit tests for the new rules and the whole suite passes.",
    "expects": {"agent_calls": "none", "state_dependent": False},
}
