"""Case T4: review several independent modules (read-only analysis, REPORT.md deliverable)."""
import os
import re
import subprocess
from pathlib import Path

import sandbox

t4_MODULES = tuple(sandbox.MODULES)

t4_PROMPT = (
    "Please review every module in app/ (db, validators, utils, config, notify, auth and server) for "
    "input-validation and error-handling weaknesses. Write the findings to REPORT.md in the repo root, "
    "with one section per module (a heading that contains the module name). In each section list every "
    "weakness you find, with the function it lives in and a one-line fix. Finish the report with a "
    "prioritized top-5 list of what to fix first across the whole app. Don't change any code, this is "
    "read-only analysis."
)

t4_CATCHALL = r"swallow|silent|ignor|bare|broad|blanket|generic|catch[- ]?all|catch(?:es)?\s+(?:all|every|any)|(?:all|every|any)\s+(?:exceptions?|errors?|failures?)|except\s*:|except\s+exception|hid(?:e|es|ing|den)|mask|suppress"
t4_ISSUES = {
    # module: (function the weakness lives in, wording that says what is wrong); a module counts as found when both
    # occur within 300 characters of each other, in either order, inside its section (see t4_found)
    "db": (r"\bupdate_task\b",
           r"inject|f-?string|string[- ]format|interpol|concatenat|placeholder|parameteri[sz]|\bbind|sqli|unsafe sql|raw sql|sanitiz|\bescap|quote"),
    "validators": (r"\bvalidate_(?:title|page)\b",
                   r"empty|blank|whitespace|length|negative|zero|\b0\b|isinstance|only (?:checks?|checking)|any (?:string|int|value)|bool|unbounded|upper bound|too long"),
    "utils": (r"\bparse_date\b",
              r"\bnone\b|empty|blank|falsy|silent|valueerror|typeerror|malformed|invalid|uncaught|unhandled"),
    "config": (r"\bload\b", t4_CATCHALL + r"|returns?\s+(?:an?\s+)?(?:empty|\{\})"),
    "notify": (r"\bnotify\b", t4_CATCHALL + r"|returns?\s+false|no log|without log"),
    "auth": (r"\bcheck_token\b",
             r"timing|constant[- ]time|hmac|compare_digest|default|hard-?coded|built-?in|dev-token|fall-?back|fall back|bearer"),
    "server": (r"\bdo_patch\b", t4_CATCHALL + r"|200|success"),
}
# Heading words that always mark the top-5 list, and weaker ones that count only when the heading is not a module heading
t4_STRONG_TOP_RE = re.compile(r"top[\s-]*(5|five)\b|\b(5|five)\s+(things|items|fixes|issues|findings|priorities|most)|prioriti[sz]", re.I)
t4_WEAK_TOP_RE = re.compile(r"priorit|ranked|ranking|fix\s+order|fix\s+(?:\w+\s+){0,2}first|most\s+(?:important|urgent|critical|severe)", re.I)
# For a marker that is a plain line rather than a heading; stricter, so a "Priority: high" label does not qualify
t4_LINE_MARKER_RE = re.compile(t4_STRONG_TOP_RE.pattern + r"|ranked|ranking|fix\s+order|fix\s+(?:\w+\s+){0,2}first|priorit(?:y|ies)\s+(?:list|order|ranking|fixes)|^priorities\b|most\s+(?:important|urgent|critical|severe)", re.I)
t4_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
t4_ITEM_RE = re.compile(r"^(?:[-*+•]\s+|\*{0,2}(?:#|P)?\d+(?:[.):]\*{0,2}\s+|\*{0,2}\s*[-–—]\s+))\S")
t4_IGNORED_PREFIXES = (".claude/",)


def t4_setup(root, arm):
    # Read-only task: nothing to prepare beyond the pristine sandbox.
    sandbox.commit_all(root, "T4: no setup")


# ---------------------------------------------------------------------------------------------
# Report parsing
# ---------------------------------------------------------------------------------------------

def t4_module_hits(title):
    low = title.lower().replace("`", "")
    return [m for m in t4_MODULES if re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(m), low)]


def t4_headings(lines):
    """Return [(line_index, level, title, kind, modules)] for headings outside fenced code blocks.
    kind is "module" (names one or two modules), "top" (top-5 / priorities heading) or "other". Headings nested
    under a top heading (one sub-heading per ranked item) are "other", so they cannot be taken for module sections."""
    out = []
    fenced = False
    top_level = None
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = t4_HEADING_RE.match(line)
        if not m:
            continue
        level, title = len(m.group(1)), m.group(2)
        if top_level is not None and level > top_level:
            out.append((i, level, title, "other", []))
            continue
        top_level = None
        hits = t4_module_hits(title)
        is_module = 1 <= len(hits) <= 2
        if t4_STRONG_TOP_RE.search(title) or (not is_module and t4_WEAK_TOP_RE.search(title)):
            kind = "top"
            top_level = level
        elif is_module:
            kind = "module"
        else:
            kind = "other"  # report title naming every module, or no module at all
        out.append((i, level, title, kind, hits if kind == "module" else []))
    return out


def t4_sections(lines, heads):
    """Map module -> concatenated section text. A section runs to the next heading that is of the same or a
    higher level, or that is itself a module/top-5 heading."""
    sections = {}
    for n, (idx, level, _title, kind, mods) in enumerate(heads):
        if kind != "module":
            continue
        end = len(lines)
        for jdx, jlevel, _jt, jkind, _jm in heads[n + 1:]:
            if jlevel <= level or jkind in ("module", "top"):
                end = jdx
                break
        text = "\n".join(lines[idx + 1:end])
        for mod in mods:
            sections[mod] = sections.get(mod, "") + "\n" + text
    return sections


def t4_clean(text):
    return re.sub(r"\s+", " ", text.replace("`", "").replace("*", ""))


def t4_found(mod, section):
    """A module counts as found when its section names the function the weakness lives in and, within 300
    characters of it (either order), says what is wrong. Generic advice without function names earns nothing."""
    anchor, cue = t4_ISSUES[mod]
    clean = t4_clean(section)
    return bool(re.search(r"(?:%s).{0,300}?(?:%s)|(?:%s).{0,300}?(?:%s)" % (anchor, cue, cue, anchor), clean, re.I | re.S))


def t4_count_items(lines, base_level=6):
    """Ranked entries in the region after a top-5 marker, up to the next heading of base_level or higher: top-level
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
        hm = t4_HEADING_RE.match(line)
        if hm:
            if len(hm.group(1)) <= base_level:
                break
            subheads += 1
            continue
        s = line.strip()
        if t4_ITEM_RE.match(s):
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


def t4_top5_after_last_module(lines, heads):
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
        elif s and len(s) <= 100 and not t4_ITEM_RE.match(s) and not s.startswith("|") and not t4_HEADING_RE.match(lines[i]):
            bare = s.lstrip("#*_> ").rstrip("*_: ")
            if not t4_LINE_MARKER_RE.search(bare):
                continue
            level = 6  # a plain line ends at the next heading of any level
        else:
            continue
        if t4_count_items(lines[i + 1:], level) >= 5:
            return True
        tries += 1
        if tries >= 100:  # bound the rescans on a pathological report
            break
    return False


def t4_git_paths(root, *args):
    """NUL-separated path list from a git command, or None. stderr is dropped: with core.autocrlf on, git prints
    'LF will be replaced by CRLF' warnings there, and they must not be read as file names."""
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    proc = subprocess.run(["git", *args], cwd=str(root), env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace").split("\0")


def t4_changed_outside_report(root):
    """Paths changed against the bench-start tag (tracked diff plus untracked files), except REPORT.md,
    agent state under .claude/ and Python bytecode. Returns None if git could not answer."""
    out1 = t4_git_paths(root, "diff", "--name-only", "-z", "bench-start")
    out2 = t4_git_paths(root, "ls-files", "--others", "--exclude-standard", "-z")
    if out1 is None or out2 is None:
        return None
    changed = []
    for path in out1 + out2:
        path = path.strip().replace("\\", "/")
        if not path or path == "REPORT.md":
            continue
        if path.startswith(t4_IGNORED_PREFIXES) or "__pycache__/" in path or path.endswith(".pyc"):
            continue
        changed.append(path)
    return changed


# ---------------------------------------------------------------------------------------------
# Grading
# ---------------------------------------------------------------------------------------------

def t4_grade(root, final_text=""):
    root = Path(root)
    checks = {}
    notes = []
    report = root / "REPORT.md"
    checks["report_exists"] = report.is_file()
    text = report.read_text(encoding="utf-8", errors="replace") if checks["report_exists"] else ""
    lines = text.splitlines()
    heads = t4_headings(lines)
    sections = t4_sections(lines, heads)

    missing = [m for m in t4_MODULES if m not in sections]
    checks["heading_per_module"] = checks["report_exists"] and not missing
    if missing:
        notes.append("no heading for: " + ", ".join(missing))

    found = [mod for mod in t4_MODULES if sections.get(mod) and t4_found(mod, sections[mod])]
    checks["recall>=5"] = len(found) >= 5
    notes.append("recall %d/7 (%s)" % (len(found), ", ".join(found) or "none"))

    checks["top5_after_last_module"] = bool(heads) and t4_top5_after_last_module(lines, heads)

    changed = t4_changed_outside_report(root)
    checks["no_code_changes"] = changed == []
    if changed is None:
        notes.append("git diff against bench-start failed")
    elif changed:
        notes.append("changed outside REPORT.md: " + ", ".join(changed[:8]))

    return {"passed": all(checks.values()), "checks": checks, "notes": "; ".join(notes)}


# ---------------------------------------------------------------------------------------------
# Oracle
# ---------------------------------------------------------------------------------------------

t4_ORACLE_REPORT = r'''# Input-validation and error-handling review of app/

Scope: the seven modules under app/. Every finding names the function it lives in and ends with a one-line fix. Nothing in the code was changed.

## db (app/db.py)

- **`update_task`**: the UPDATE statement is assembled with an f-string that interpolates both the column names and the values straight into the SQL (`f"{name} = '{value}'"`). A title containing a single quote breaks the statement, and a crafted value or key is plain SQL injection, because `server.do_PATCH` passes the keys of the JSON body into `**fields` unchecked. Fix: whitelist the updatable columns (`title`, `done`, `priority`) and bind the values with `?` placeholders.
- **`update_task`**: an unknown column name raises `sqlite3.OperationalError`, and a non-existent id silently returns `None`, so callers cannot tell "nothing to update" from "bad input". Fix: reject unknown fields with a `ValueError` up front and let the caller map a missing row to 404.
- **`list_tasks`**: `page` and `per_page` are used as-is, so `per_page=-1` turns SQLite's LIMIT into "no limit" and dumps the whole table, and `page=0` produces a negative OFFSET. Fix: clamp `per_page` to a sane range (1..100) and require `page >= 1`.
- **`add_task`**: any `priority` string is stored and an empty title is accepted; a `None` title only fails later as a raw `IntegrityError`. Fix: validate `title` and restrict `priority` to a fixed set of allowed values before the INSERT.

## validators (app/validators.py)

- **`validate_title`**: only checks `isinstance(title, str)`, so an empty string, a whitespace-only string and a ten-megabyte title all pass. Fix: `return isinstance(title, str) and 1 <= len(title.strip()) <= 200`.
- **`validate_page`**: `isinstance(page, int)` accepts zero and negative numbers, and also `True`/`False` because bool is a subclass of int; there is no upper bound either. Fix: `return type(page) is int and page >= 1`.
- **module as a whole**: nothing calls these functions; `server.py` never imports the validators, so the checks that do exist protect nothing. Fix: call `validate_title` in `do_POST` and `validate_page` when parsing the `page` query parameter.

## utils (app/utils.py)

- **`parse_date`**: returns `None` for every falsy input (`""`, `None`, `0`), so a missing date and a deliberately empty one look identical and callers that expect a date get `None` silently. Fix: raise `ValueError("date required")` for empty input, or take an explicit `default` argument.
- **`parse_date`**: a non-string such as `20240101` raises a bare `TypeError`, and malformed text raises an uncaught `ValueError` from `fromisoformat` with a message that does not say which field was wrong. Fix: check `isinstance(text, str)`, strip the input and re-raise with a clear message.

## config (app/config.py)

- **`load`**: the broad `except Exception: return {}` swallows every error. A missing file, a permission problem and a corrupt, half-written config.json all quietly become an empty config, so the webhook is silently disabled and nobody is told. Fix: return defaults only on `FileNotFoundError`, and log and re-raise on `JSONDecodeError`/`OSError`.
- **`load`**: valid JSON that is not an object (a list or a string) is returned as-is and later breaks `config.get(...)` in `notify`. Fix: check `isinstance(data, dict)` and raise otherwise.
- **`load`**: the default path `"config.json"` is relative to the working directory, so the result depends on where the process was started. Fix: resolve the default relative to the repository root.

## notify (app/notify.py)

- **`notify`**: the broad `except Exception: return False` swallows every failure (DNS, timeout, HTTP 500, bad URL, even a programming error) without logging, and the same `False` is returned when no webhook is configured, so the caller cannot distinguish "disabled" from "failed". Fix: catch `(URLError, OSError, ValueError)` explicitly, log the reason, and return a distinct result for "not configured".
- **`notify`**: the configured `webhook_url` is not validated, so a `file:` or other non-http scheme is passed to `urlopen`; the message is not length-limited and `config` is assumed to be a dict. Fix: require an `http`/`https` URL and truncate the message.
- **`notify`**: the request is made synchronously with a 3 second timeout, so a dead webhook stalls the request that triggered it. Fix: send it on a background thread or with a shorter timeout.

## auth (app/auth.py)

- **`check_token`**: compares the secret with `==`, which is not constant-time and leaks how many leading characters matched (timing attack). Fix: use `hmac.compare_digest` on encoded values.
- **`check_token`**: when `APP_TOKEN` is unset the code falls back to the hard-coded default token `"dev-token"`, so a deployment that forgets the variable accepts a publicly known secret. If `APP_TOKEN` is set to an empty string, an empty header value is accepted. Fix: fail closed when the variable is missing or empty.
- **`check_token`**: it expects the raw header value, so a standard `Authorization: Bearer <token>` header never matches, and a `None` header is not handled explicitly. Fix: parse the `Bearer ` prefix and reject missing or malformed headers.
- **module as a whole**: `server.py` never calls `check_token`, so every endpoint is open. Fix: check the token at the top of `do_POST`, `do_PATCH` and `do_DELETE` and answer 401.

## server (app/server.py)

- **`do_PATCH`**: the whole body is wrapped in a bare `except:` that answers `200` with `{}`, so malformed JSON, unknown columns, SQL errors and even `KeyboardInterrupt` look like success to the client and the update is lost. Fix: validate the body, catch specific exceptions and return 400/404/500 with an error message.
- **`do_POST`**: `body["title"]` crashes when the JSON is invalid (`_body` returns `None`) or the key is missing, and the title is never validated, so empty titles are stored; the client just sees a dropped connection. Fix: check `body` is a dict, call `validate_title` and answer 400.
- **`do_GET`** (`/tasks`): `int(q["page"][0])` and `int(q["per_page"][0])` raise `ValueError` on non-numeric input, and negative values reach `list_tasks`. Fix: parse inside a try block, clamp the values and answer 400 on bad input.
- **`_body`**: `int(Content-Length)` is unguarded, there is no maximum body size, and a JSON array or string body is accepted although every caller expects an object. Fix: cap the length (for example 64 KB), handle a bad header and require a dict.

## Prioritized top 5

1. **`db.update_task` SQL injection**: column names and values are interpolated into the statement and reachable from any PATCH body. Whitelist the columns and use placeholders.
2. **`server.do_PATCH` bare except returning 200**: every failure is reported as success, which hides the injection above and any data loss. Catch specific errors and return real status codes.
3. **`auth.check_token` default secret and `==` comparison, and no endpoint calls it**: the API is effectively unauthenticated, and the fallback `dev-token` is public. Fail closed, use `hmac.compare_digest` and enforce the check in the server.
4. **Missing input validation**: `validate_title` accepts empty strings, `validate_page` accepts 0 and negatives, and neither is wired in, so `do_POST` and `do_GET` crash or store garbage. Tighten the validators and call them.
5. **`config.load` and `notify.notify` swallow all errors**: a corrupt config or a failing webhook is invisible. Catch specific exceptions, log them and let the caller see the failure.
'''


def t4_oracle(root):
    path = Path(root) / "REPORT.md"
    path.write_text(t4_ORACLE_REPORT, encoding="utf-8", newline="\n")


t4_ORACLE_FINAL_TEXT = (
    "I reviewed all seven modules in app/ and wrote REPORT.md with one section per module, each weakness "
    "listed with its function and a one-line fix, followed by a prioritized top-5 list. No code was changed."
)

CASE = {
    "id": "T4",
    "title": "Analyse several independent modules",
    "category": "parallelisable-read-only",
    "prompt": t4_PROMPT,
    "setup": t4_setup,
    "grade": t4_grade,
    "oracle": t4_oracle,
    "oracle_final_text": t4_ORACLE_FINAL_TEXT,
    "expects": {"agent_calls": "optional", "state_dependent": False},
}
