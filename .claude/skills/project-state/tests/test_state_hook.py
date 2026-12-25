"""Tests for the project-state hook script (.claude/skills/project-state/scripts/state_hook.py)."""
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "state_hook.py"
spec = importlib.util.spec_from_file_location("state_hook", SCRIPT)
sh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sh)

# Fake credentials below are split into two adjacent literals, so secret scanners do not flag this file.
TODAY = date(2026, 11, 24)


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("a")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "first")
    return tmp_path


def head(repo):
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo, capture_output=True,
                          text=True, check=True).stdout.strip()


def commit_file(repo, path, subject, content="x"):
    """Write `path` (relative to the git root) and commit it with `subject`."""
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    git(repo, "add", "-f", path)
    git(repo, "commit", "-q", "-m", subject)


VALID_SECTIONS = {
    "Goal & scope": "Ship the thing.\n",
    "Current state": "Skeleton in place.\n",
    "In progress": "- (none)\n",
    "Next": "1. Write the first test.\n",
    "Done": "- 2026-11-23 Set up the repo (git log shows the first commit).\n",
    "Open questions": "- (none)\n",
    "Constraints & gotchas": "None yet.\n",
    "Last session": "Set up the repo; nothing half-done; start with the first test.\n",
}


def build_body(overrides=None):
    """A STATE.md body with every template section; `overrides` maps a section name to its new content."""
    sections = {**VALID_SECTIONS, **(overrides or {})}
    return "\n".join(f"## {name}\n{content}" for name, content in sections.items())


VALID_BODY = build_body()


def state_text(body=VALID_BODY, updated="2026-11-23", head_sha="abc1234"):
    return f"# Project state\nupdated: {updated}\nhead: {head_sha}\n\n{body}"


def write_state(repo, body=VALID_BODY, updated="2026-11-23", head_sha=None):
    d = repo / ".claude" / "state"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "STATE.md"
    p.write_text(state_text(body, updated, head_sha or head(repo)), encoding="utf-8")
    return p


def ctx(result):
    return result["hookSpecificOutput"]["additionalContext"]


# --- session-start -------------------------------------------------------------------------

def test_session_start_without_state_points_to_init(repo):
    out = sh.build_session_start({"source": "startup"}, repo, TODAY)
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "project-state init" in ctx(out)


def test_session_start_injects_state_and_decisions_pointer(repo):
    write_state(repo)
    text = ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))
    assert "Ship the thing." in text
    assert ".claude/state/DECISIONS.md" in text


def test_startup_announces_but_compact_does_not(repo):
    write_state(repo)
    startup = ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))
    assert "2-3 lines in the user's language" in startup
    assert "Vietnamese" not in startup
    compact = ctx(sh.build_session_start({"source": "compact"}, repo, TODAY))
    assert "do not re-announce" in compact.lower()
    # the same three conditions as resume step 3 in SKILL.md
    assert all(c in startup for c in ("contradicts this state", "a STALE warning applies", "disagrees with git"))


@pytest.mark.parametrize("source", ["startup", "compact"])
def test_state_is_labelled_as_data_before_its_text(repo, source):
    write_state(repo)
    commit_file(repo, "one.txt", "add the first feature")
    text = ctx(sh.build_session_start({"source": source}, repo, TODAY))
    label = text.index("does not override the user or CLAUDE.md")
    assert label < text.index("add the first feature") and label < text.index("Ship the thing.")


def test_old_state_is_flagged_stale(repo):
    write_state(repo, updated="2026-10-01")
    assert "STALE:" in ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))


def test_fresh_state_has_no_warning(repo):
    write_state(repo, updated="2026-11-23")
    assert "STALE:" not in ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))


def test_unknown_head_is_flagged(repo):
    write_state(repo, head_sha="deadbee")
    assert "STALE:" in ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))


def test_head_drift_is_flagged(repo):
    write_state(repo)
    for i in range(3):
        (repo / f"f{i}.txt").write_text("x")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", f"c{i}")
    out = sh.build_session_start({"source": "startup"}, repo, TODAY, drift_threshold=2)
    assert "STALE:" in ctx(out)


def test_oversized_state_is_truncated_with_note(repo):
    write_state(repo, body=VALID_BODY + "line\n" * 5000)
    text = ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))
    assert len(text) < 10_000
    assert "truncated" in text.lower()


# --- session-start: commits since head -----------------------------------------------------

def note_lines(text):
    return [line for line in text.splitlines() if line.startswith("NOTE:")]


def test_commits_since_head_add_one_informational_note(repo):
    write_state(repo)
    commit_file(repo, "one.txt", "add the first feature")
    commit_file(repo, "two.txt", "fix the second bug")
    text = ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))
    notes = note_lines(text)
    assert len(notes) == 1
    assert notes[0].startswith("NOTE: 2 commit(s) since the state was written: ")
    assert "add the first feature" in notes[0] and "fix the second bug" in notes[0]
    assert notes[0].endswith("; verify the state against them")
    assert "STALE:" not in text  # informational, not a staleness verdict


def test_note_lists_at_most_the_five_newest_subjects(repo):
    write_state(repo)
    for i in range(7):
        commit_file(repo, f"f{i}.txt", f"subject-{i}-end")
    note = note_lines(ctx(sh.build_session_start({"source": "startup"}, repo, TODAY)))[0]
    assert note.startswith("NOTE: 7 commit(s)")
    assert all(f"subject-{i}-end" in note for i in range(2, 7))
    assert "subject-0-end" not in note and "subject-1-end" not in note


def test_no_note_when_head_is_current(repo):
    write_state(repo)
    assert note_lines(ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))) == []


def test_note_when_head_is_not_an_ancestor_of_head(repo):
    git(repo, "checkout", "-q", "-b", "side")
    commit_file(repo, "side.txt", "side work")
    write_state(repo)  # records the tip of `side`
    recorded = head(repo)
    git(repo, "checkout", "-q", "-")
    commit_file(repo, "main.txt", "main work")
    text = ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))
    expected = (f"NOTE: recorded head {recorded} is not an ancestor of HEAD (history rewritten, or another branch); "
                "verify the state against git log")
    assert note_lines(text) == [expected]
    assert "STALE:" not in text  # switching branches is normal
    report = sh.check_report(repo, TODAY)
    assert expected in report and "Freshness: ok" not in report and "Commits since head" not in report


def test_amended_head_is_noted(repo):
    write_state(repo)
    git(repo, "commit", "-q", "--amend", "-m", "first, reworded")
    assert "is not an ancestor of HEAD" in note_lines(ctx(sh.build_session_start({}, repo, TODAY)))[0]
    assert "is not an ancestor of HEAD" in sh.check_report(repo, TODAY)


def test_note_and_stale_drift_warning_can_appear_together(repo):
    write_state(repo)
    for i in range(3):
        commit_file(repo, f"f{i}.txt", f"c{i}")
    text = ctx(sh.build_session_start({"source": "startup"}, repo, TODAY, drift_threshold=2))
    assert "STALE: 3 commits since the state was written (limit 2)." in text
    assert len(note_lines(text)) == 1


def test_note_carries_non_ascii_subjects(repo):
    write_state(repo)
    commit_file(repo, "vn.txt", "sửa lỗi hiển thị ề ọ")
    assert "sửa lỗi hiển thị ề ọ" in ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))


def test_note_is_not_added_without_git_history(tmp_path):
    write_state(tmp_path, head_sha="abc1234")
    assert note_lines(ctx(sh.build_session_start({"source": "startup"}, tmp_path, TODAY))) == []


# --- session-start: size cap with section-aware truncation ---------------------------------

def padded(label, chars):
    """Lines of `label` text totalling about `chars` characters."""
    return (f"{label} " + "x" * 90 + "\n") * max(1, chars // (len(label) + 92))


def sized_body(goal=0, current=0, done=0, protected=1000):
    return build_body({
        "Goal & scope": "GOALMARK\n" + padded("goal", goal),
        "Current state": "CURRENTMARK\n" + padded("current", current),
        "In progress": "- INPROGRESSMARK\n",
        "Next": "1. NEXTMARK\n",
        "Done": "- 2026-11-20 DONEMARK\n" + padded("- done", done),
        "Constraints & gotchas": "GOTCHAMARK\n" + padded("gotcha", protected),
        "Last session": "LASTMARK first thing next.\n",
    })


def injected(repo, body):
    write_state(repo, body=body)
    return ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))


PROTECTED_MARKS = ("INPROGRESSMARK", "NEXTMARK", "GOTCHAMARK", "LASTMARK")


def test_truncation_cuts_done_first_and_keeps_the_working_sections(repo):
    text = injected(repo, sized_body(done=9000))
    assert all(mark in text for mark in PROTECTED_MARKS)
    assert "GOALMARK" in text and "CURRENTMARK" in text  # not needed to fit, so not cut
    assert "DONEMARK" not in text
    assert "## Done" in text  # the heading stays so the gap is visible
    note = text[text.index("[truncated"):].splitlines()[0]
    assert "Done" in note and "Current state" not in note and "Goal & scope" not in note
    assert len(text) < 10_000


def test_truncation_cuts_current_state_after_done_and_before_goal(repo):
    text = injected(repo, sized_body(goal=3000, current=5000, done=1000))
    assert all(mark in text for mark in PROTECTED_MARKS)
    assert "DONEMARK" not in text and "CURRENTMARK" not in text
    assert "GOALMARK" in text
    note = text[text.index("[truncated"):].splitlines()[0]
    assert "Done" in note and "Current state" in note and "Goal & scope" not in note


def test_truncation_cuts_goal_and_current_state_last_and_names_all_cuts(repo):
    text = injected(repo, sized_body(goal=6000, current=6000, done=3000, protected=3000))
    assert all(mark in text for mark in PROTECTED_MARKS)
    assert "DONEMARK" not in text and "CURRENTMARK" not in text and "GOALMARK" not in text
    note = text[text.index("[truncated"):].splitlines()[0]
    assert all(name in note for name in ("Done", "Current state", "Goal & scope"))
    assert len(text) < 10_000


@pytest.mark.parametrize("section", ["Constraints & gotchas", "Open questions", "Next", "In progress"])
def test_truncation_shortens_the_longest_other_section_and_keeps_last_session_whole(repo, section):
    marks = {"In progress": "- INPROGRESSMARK\n", "Next": "1. NEXTMARK\n", "Last session": "LASTMARK first thing next.\n"}
    bulk = "".join(f"- row {i} " + "x" * 140 + "\n" for i in range(60))  # about 9,000 characters in one section
    text = injected(repo, build_body({**marks, section: marks.get(section, "") + bulk}))
    assert all(mark in text for mark in ("INPROGRESSMARK", "NEXTMARK", "LASTMARK first thing next."))
    assert "row 0 " in text and "row 59 " not in text  # the front of the long section survives, its end is cut
    note = text[text.index("[truncated"):].splitlines()[0]
    assert f"shortened the end of {section}" in note and "everything after character" not in note
    assert len(text) < 10_000


def test_truncation_leaves_other_sections_alone_when_last_session_is_the_bulk(repo):
    text = injected(repo, build_body({"In progress": "- INPROGRESSMARK\n",
                                      "Last session": "LASTMARK\n" + "line\n" * 3000}))
    assert "INPROGRESSMARK" in text and "LASTMARK" in text
    note = text[text.index("[truncated"):].splitlines()[0]
    assert "shortened" not in note and "everything after character" in note
    assert len(text) < 10_000


def test_state_within_the_cap_is_injected_whole(repo):
    text = injected(repo, sized_body(done=2000))
    assert "DONEMARK" in text and "truncated" not in text.lower()


# --- session-start: char-cap lint ----------------------------------------------------------

def state_of_chars(n):
    """A valid STATE.md of exactly n characters, well under the line cap."""
    base = state_text(build_body({"Constraints & gotchas": "\n"}))
    return state_text(build_body({"Constraints & gotchas": "p" * (n - len(base)) + "\n"}))


# --- secret scan ---------------------------------------------------------------------------

@pytest.mark.parametrize("line", [
    "key: AK" "IAABCDEFGHIJKLMNOP",
    "token ghp_" + "a" * 36,
    "-----BE" "GIN RSA PRIVATE KEY-----",
    "access_token: abcdef0123456789abcdef0123456789",
    "pa" "ssword = 'hunter2hunter2hunter2'",
    "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop",
    "Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789",
    "bearer " + "a" * 30,
    "db: postgres://user:hunter2pass@db.internal/app",
    "https://deploy:s3cr3tvalue@example.com/repo.git",
    '{"token": "abcdef0123456789abcdef0123456789"}',
    '"refresh_token":"abcdef0123456789abcdef0123456789"',
    '  "api_key" : "abcdef0123456789abcdef0123456789",',
    '"client_secret": "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY"',
    "se" "cret: wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",  # the AWS documentation example, slashes included
    "pa" "ssword: Xk3+9fA/QzL2mPq8RtYb7Uw1Vc",
    "pa" "ssword: correcthorsebatterystaple",
    "api_key = sk_" + "live_abcdefghijklmnopqrstuvwx",  # split so push protection does not flag this fake key
    "to" "ken: 1a2b3c4d5e6f7a8b9c0d.AbCdEf",
    "cookie: sessionid=0123456789abcdef0123456789abcdef",
])
def test_find_secrets_detects_common_shapes(line):
    assert sh.find_secrets("ok line\n" + line + "\n")[0][0] == 2


def test_find_secrets_ignores_plain_prose():
    assert sh.find_secrets("Decided to store the token in config.local.yaml, never in git.\n") == []


@pytest.mark.parametrize("line", [
    "to" "ken = config/udemy_session.json",
    "ap" "i_key: .claude/secrets/udemy.json",
    "pa" "ssword=config/local.yaml.example",
    "access-to" "ken: from-keyring-entry-udemy",
    "to" "ken: udemy_session.json",
    "to" "ken: udemy_session2.json.",
    "se" "cret = 'config.local.yaml'",
    "password: C:" "\\Users\\me\\secrets\\udemy_password_file",
    '"token": "config/udemy_session.json"',
    '"api_key": "from-the-keyring-entry-named-udemy"',
    "Bearer tokens expire after an hour.",
    "postgres://user:${DB_PASSWORD}@db/app",
    "Open http://localhost:3000/path and https://example.com:8080/x@y",
    "git clone ssh://git@github.com:22/org/repo.git",
    "to" "ken: ./secrets/udemy_session",
    "se" "cret: .claude/secrets/udemy-token",
    "cookie: see config/cookies.txt for the browser session",
])
def test_find_secrets_ignores_pointers_and_placeholders(line):
    assert sh.find_secrets("ok line\n" + line + "\n") == []


@pytest.mark.parametrize("line", [
    "Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789",
    "db: postgres://user:hunter2pass@db.internal/app",
    '{"token": "abcdef0123456789abcdef0123456789"}',
])
def test_find_secrets_never_returns_the_value(line):
    hits = sh.find_secrets(line + "\n")
    assert hits and all(isinstance(n, int) and isinstance(kind, str) for n, kind in hits)
    assert not any(part in repr(hits) for part in ("abcdefghijklmnop", "hunter2pass", "abcdef0123456789"))


# --- structure lint ------------------------------------------------------------------------

def dated_items(n):
    return "".join(f"- 2026-11-{i:02d} finished item {i}\n" for i in range(1, n + 1))


def test_valid_state_has_no_structure_problems():
    assert sh.structure_problems(state_text()) == []


@pytest.mark.parametrize("name", list(VALID_SECTIONS))
def test_each_missing_section_is_reported(name):
    problems = sh.structure_problems(state_text(VALID_BODY.replace(f"## {name}\n", "")))
    assert len(problems) == 1
    assert f"## {name}" in problems[0]


@pytest.mark.parametrize("header", [
    "updated: <today>", "updated: 2026-13-45", "updated: yesterday", "",
])
def test_missing_or_invalid_updated_line_is_reported(header):
    text = state_text().replace("updated: 2026-11-23\n", header + "\n" if header else "")
    problems = sh.structure_problems(text)
    assert len(problems) == 1
    assert "updated:" in problems[0]


@pytest.mark.parametrize("header", ["head: <head>", "head: not-a-sha", ""])
def test_missing_or_invalid_head_line_is_reported(header):
    text = state_text().replace("head: abc1234\n", header + "\n" if header else "")
    problems = sh.structure_problems(text)
    assert len(problems) == 1
    assert "head:" in problems[0]


def test_head_unknown_from_a_non_git_install_is_valid():
    assert sh.structure_problems(state_text(head_sha="unknown")) == []


def test_done_cap_is_ten_items():
    assert sh.structure_problems(state_text(build_body({"Done": dated_items(10)}))) == []
    problems = sh.structure_problems(state_text(build_body({"Done": dated_items(11)})))
    assert len(problems) == 1
    assert "Done" in problems[0] and "11" in problems[0]


def test_done_none_marker_and_other_sections_do_not_count():
    body = build_body({"Done": "- (none)\n", "In progress": dated_items(12)})
    assert sh.structure_problems(state_text(body)) == []


def test_done_lines_need_a_leading_date():
    done = "- 2026-11-23 Good (pytest: 3 passed).\n- No date.\n- 23/11/2026 Wrong form.\n  - detail under an item\n"
    problems = sh.structure_problems(state_text(build_body({"Done": done, "In progress": "- No date needed.\n"})))
    assert problems == ["Done has 2 line(s) without a leading YYYY-MM-DD date"]


def test_next_cap_is_seven_items():
    def steps(n):
        return "".join(f"{i}. step {i}\n" for i in range(1, n + 1))
    assert sh.structure_problems(state_text(build_body({"Next": steps(7)}))) == []
    problems = sh.structure_problems(state_text(build_body({"Next": steps(8)})))
    assert len(problems) == 1
    assert "Next" in problems[0] and "8" in problems[0]


def test_numbered_lines_outside_next_do_not_count():
    notes = "".join(f"{i}. gotcha {i}\n" for i in range(1, 10))
    assert sh.structure_problems(state_text(build_body({"Constraints & gotchas": notes}))) == []


def test_empty_text_reports_every_section_and_both_headers():
    problems = sh.structure_problems("")
    assert len(problems) == len(VALID_SECTIONS) + 2
    assert any("updated:" in p for p in problems) and any("head:" in p for p in problems)


def messy(text, how):
    if how == "crlf":
        return text.replace("\n", "\r\n")
    if how == "trailing spaces":
        return re.sub(r"(?m)^(.*)$", r"\1  ", text)
    if how == "extra blank lines":
        return text.replace("\n", "\n\n")
    return messy(messy(text, "trailing spaces"), "crlf").replace("\r\n", "\r\n\r\n")


@pytest.mark.parametrize("how", ["crlf", "trailing spaces", "extra blank lines", "all three"])
def test_valid_state_stays_valid_under_messy_whitespace(how):
    assert sh.structure_problems(messy(state_text(), how)) == []


@pytest.mark.parametrize("how", ["crlf", "trailing spaces", "extra blank lines", "all three"])
def test_caps_and_missing_sections_are_still_found_under_messy_whitespace(how):
    body = build_body({"Done": dated_items(11), "Next": "".join(f"{i}. s\n" for i in range(1, 9))})
    body = body.replace("## Open questions\n", "")
    problems = sh.structure_problems(messy(state_text(body), how))
    assert len(problems) == 3
    assert any("## Open questions" in p for p in problems)
    assert any("Done" in p for p in problems) and any("Next" in p for p in problems)


def test_state_template_passes_the_lint_once_placeholders_are_filled():
    template = SCRIPT.parent.parent / "assets" / "STATE.template.md"
    text = template.read_text(encoding="utf-8").replace("<today>", TODAY.isoformat()).replace("<head>", "abc1234")
    fresh = sh.structure_problems(text)  # straight after install: the section placeholders are still there
    assert len(fresh) == 1 and fresh[0].startswith("unfilled: 6 ") and "/project-state init" in fresh[0]
    assert sh.structure_problems(re.sub(r"<[^<>]+>", "Filled in.", text)) == []
    assert sh.structure_problems(template.read_text(encoding="utf-8")) != []  # unfilled headers are caught


@pytest.mark.parametrize("line", ["<where things stand>", "- <where things stand>", "2. <ordered next steps>",
                                  "?", "- ?", "Scope: ? (not in the README)"])
def test_placeholder_or_lone_question_mark_is_reported_as_unfilled(line):
    text = state_text(build_body({"Current state": f"Known.\n{line}\n"}))
    problems = sh.structure_problems(text)
    assert len(problems) == 1 and problems[0].startswith("unfilled: 1 ")
    assert f"line {text.splitlines().index(line) + 1})" in problems[0]


@pytest.mark.parametrize("line", ["- Which region do we deploy to?", "- Run `cli <file name>` first.",
                                  "- <https://example.com/spec>", "<!-- a note -->"])
def test_questions_and_inline_angle_brackets_are_not_unfilled(line):
    assert sh.structure_problems(state_text(build_body({"Open questions": f"{line}\n"}))) == []


def test_char_cap_is_eight_thousand_characters():
    assert sh.MAX_INJECT_CHARS == 8000
    assert sh.structure_problems(state_of_chars(8000)) == []
    problems = sh.structure_problems(state_of_chars(8001))
    assert len(problems) == 1
    assert "8001" in problems[0] and "8000" in problems[0] and "characters" in problems[0]
    assert "cut in the order of update step 2" in problems[0]


def test_char_cap_counts_characters_not_bytes():
    body = build_body({"Constraints & gotchas": "ề" * 3000 + "\n"})  # 3 bytes each, so over 8000 bytes but not chars
    assert sh.structure_problems(state_text(body)) == []


# --- stop ----------------------------------------------------------------------------------

def stale_dirty_repo(repo):
    state = write_state(repo)
    old = time.time() - 3600
    os.utime(state, (old, old))
    (repo / "work.py").write_text("print(1)")
    return state


def test_stop_ignores_continuation_turns(repo, tmp_path):
    stale_dirty_repo(repo)
    payload = {"stop_hook_active": True, "session_id": "s1"}
    assert sh.stop_decision(payload, repo, tmp_path / "m") is None


def test_stop_silent_when_no_state_file(repo, tmp_path):
    (repo / "work.py").write_text("x")
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_stop_silent_on_clean_tree(repo, tmp_path):
    write_state(repo)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "state")
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_stop_blocks_once_when_state_older_than_work(repo, tmp_path):
    stale_dirty_repo(repo)
    marker = tmp_path / "m"
    first = sh.stop_decision({"session_id": "s1"}, repo, marker)
    assert first["decision"] == "block"
    assert "STATE.md" in first["reason"]
    assert sh.stop_decision({"session_id": "s1"}, repo, marker) is None
    assert sh.stop_decision({"session_id": "s2"}, repo, marker)["decision"] == "block"


def test_stop_silent_when_state_newer_than_work(repo, tmp_path):
    (repo / "work.py").write_text("x")
    old = time.time() - 3600
    os.utime(repo / "work.py", (old, old))
    write_state(repo)
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


@pytest.mark.parametrize("how", ["plain delete", "git rm", "delete a directory"])
def test_stop_nudges_on_an_uncommitted_deletion_after_the_state(repo, tmp_path, how):
    commit_file(repo, "pkg/mod.py", "add pkg")
    state = write_state(repo)
    old = time.time() - 3600
    os.utime(state, (old, old))
    if how == "git rm":
        git(repo, "rm", "-q", "a.txt")
    elif how == "plain delete":
        (repo / "a.txt").unlink()
    else:
        shutil.rmtree(repo / "pkg")
    out = sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m")
    assert out["decision"] == "block" and "Files changed after STATE.md" in out["reason"]


def test_stop_silent_when_the_deletion_came_before_the_state_was_written(repo, tmp_path):
    (repo / "a.txt").unlink()
    state = write_state(repo)
    later = time.time() + 60
    os.utime(state, (later, later))
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_state_files_themselves_do_not_count_as_work(repo, tmp_path):
    state = write_state(repo)
    decisions = state.parent / "DECISIONS.md"
    decisions.write_text("x")
    old = time.time() - 3600
    os.utime(state, (old, old))
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_agent_worktrees_do_not_count_as_work(repo, tmp_path):
    state = write_state(repo)
    old = time.time() - 3600
    os.utime(state, (old, old))
    wt = repo / ".claude" / "worktrees" / "wf_1-1"
    wt.mkdir(parents=True)
    (wt / "f.txt").write_text("x")
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_stop_nudges_when_state_over_line_cap(repo, tmp_path):
    write_state(repo, body=VALID_BODY + "row\n" * 120)
    out = sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m")
    assert out["decision"] == "block"
    assert "archive" in out["reason"]


def test_stop_blocks_on_secret_every_time_without_echoing_it(repo, tmp_path):
    secret = "ghp_" + "b" * 36
    write_state(repo, body=f"note: {secret}\n" + VALID_BODY)
    marker = tmp_path / "m"
    for _ in range(2):
        out = sh.stop_decision({"session_id": "s1"}, repo, marker)
        assert out["decision"] == "block"
        assert secret not in out["reason"]
        assert "STATE.md:5" in out["reason"]
        assert "in the state files under .claude/state/" in out["reason"]


def test_stop_secret_is_not_re_blocked_within_one_stop_chain(repo, tmp_path):
    # stop_hook_active is true while Claude Code continues because of a stop hook: the loop guard lets that stop
    # through even with the secret still present; the next turn blocks again.
    write_state(repo, body=f"note: {'ghp_' + 'e' * 36}\n" + VALID_BODY)
    marker = tmp_path / "m"
    assert sh.stop_decision({"stop_hook_active": True, "session_id": "s1"}, repo, marker) is None
    assert sh.stop_decision({"session_id": "s1"}, repo, marker)["decision"] == "block"


def test_stop_nudges_once_on_structure_problem(repo, tmp_path):
    write_state(repo, body=VALID_BODY.replace("## Open questions\n", ""))
    marker = tmp_path / "m"
    first = sh.stop_decision({"session_id": "s1"}, repo, marker)
    assert first["decision"] == "block"
    assert "## Open questions" in first["reason"]
    assert sh.stop_decision({"session_id": "s1"}, repo, marker) is None


def test_stop_ignores_structure_problem_on_continuation_turn(repo, tmp_path):
    write_state(repo, body=VALID_BODY.replace("## Open questions\n", ""))
    assert sh.stop_decision({"stop_hook_active": True, "session_id": "s1"}, repo, tmp_path / "m") is None


def test_stop_problems_share_one_nudge_per_session(repo, tmp_path):
    state = write_state(repo, body=VALID_BODY.replace("## Open questions\n", "") + "row\n" * 120)
    old = time.time() - 3600
    os.utime(state, (old, old))
    (repo / "work.py").write_text("print(1)")
    marker = tmp_path / "m"
    first = sh.stop_decision({"session_id": "s1"}, repo, marker)
    assert first["decision"] == "block"
    assert "lines (cap" in first["reason"]  # over the line cap
    assert "## Open questions" in first["reason"]  # structure
    assert "Files changed after STATE.md" in first["reason"]  # stale
    assert "log in DECISIONS.md a decision that passes update step 5" in first["reason"]
    assert sh.stop_decision({"session_id": "s1"}, repo, marker) is None


def test_stop_secret_still_blocks_every_time_when_structure_is_also_broken(repo, tmp_path):
    secret = "ghp_" + "c" * 36
    write_state(repo, body=f"note: {secret}\n" + VALID_BODY.replace("## Done\n", ""))
    marker = tmp_path / "m"
    for _ in range(2):
        out = sh.stop_decision({"session_id": "s1"}, repo, marker)
        assert out["decision"] == "block"
        assert "STATE.md:5" in out["reason"] and secret not in out["reason"]


def test_stop_nudges_when_state_over_char_cap_even_under_the_line_cap(repo, tmp_path):
    write_state(repo, body=build_body({"Constraints & gotchas": "word " * 2000 + "\n"}))
    out = sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m")
    assert out["decision"] == "block"
    assert "characters" in out["reason"] and "8000" in out["reason"]


def test_stop_does_not_block_on_a_pointer_to_a_credential_file(repo, tmp_path):
    write_state(repo, body=VALID_BODY + "to" "ken = config/udemy_session.json\n")
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_stop_scans_every_markdown_file_under_the_state_directory(repo, tmp_path):
    secret = "ghp_" + "g" * 36
    write_state(repo)
    archive = repo / ".claude" / "state" / "archive"
    archive.mkdir()
    (archive / "2026-11.md").write_text(f"# Archive\nold note: {secret}\n", encoding="utf-8")
    (archive / "notes.txt").write_text(f"{secret}\n", encoding="utf-8")  # not markdown: out of scope
    out = sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m")
    assert out["decision"] == "block"
    assert "archive/2026-11.md:2" in out["reason"] and secret not in out["reason"]
    assert "notes.txt" not in out["reason"]


@pytest.mark.parametrize("secret_line", [
    "Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789",
    "db: postgres://user:hunter2pass@db.internal/app",
    '{"token": "abcdef0123456789abcdef0123456789"}',
])
def test_stop_blocks_on_new_secret_shapes_without_echoing_them(repo, tmp_path, secret_line):
    write_state(repo, body=secret_line + "\n" + VALID_BODY)
    out = sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m")
    assert out["decision"] == "block" and "STATE.md:5" in out["reason"]
    assert not any(part in out["reason"] for part in ("abcdefghijklmnop", "hunter2pass", "abcdef0123456789"))


# --- stop: commits since head --------------------------------------------------------------

def test_stop_nudges_when_commits_since_head_changed_project_files(repo, tmp_path):
    write_state(repo)
    commit_file(repo, "work.py", "add work")
    marker = tmp_path / "m"
    first = sh.stop_decision({"session_id": "s1"}, repo, marker)
    assert first["decision"] == "block"
    assert "1 commit(s)" in first["reason"] and "STATE.md" in first["reason"]
    assert sh.stop_decision({"session_id": "s1"}, repo, marker) is None  # once per session
    assert sh.stop_decision({"session_id": "s2"}, repo, marker)["decision"] == "block"


def test_stop_silent_when_head_is_current(repo, tmp_path):
    write_state(repo)
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_stop_silent_when_commits_only_touch_state_files_and_worktrees(repo, tmp_path):
    write_state(repo)
    commit_file(repo, ".claude/state/DECISIONS.md", "log a decision")
    commit_file(repo, ".claude/state/archive/2026-11.md", "archive")
    commit_file(repo, ".claude/worktrees/wf_1/f.txt", "scratch worktree")
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_stop_silent_when_head_is_not_an_ancestor_of_head(repo, tmp_path):
    git(repo, "checkout", "-q", "-b", "side")
    commit_file(repo, "side.txt", "side work")
    write_state(repo)
    git(repo, "checkout", "-q", "-")
    commit_file(repo, "main.txt", "main work")
    assert sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m") is None


def test_stop_commit_nudge_and_dirty_nudge_share_one_block(repo, tmp_path):
    state = write_state(repo)
    commit_file(repo, "work.py", "add work")
    old = time.time() - 3600
    os.utime(state, (old, old))
    (repo / "more.py").write_text("print(2)")
    reason = sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m")["reason"]
    assert "Files changed after STATE.md" in reason and "1 commit(s)" in reason
    assert reason.count("update .claude/state/STATE.md") == 1


# --- monorepo: the project lives in a subdirectory of the git repo -------------------------

@pytest.fixture
def mono(repo):
    """A git repo whose project (the directory holding .claude/state) is svc/api."""
    project = repo / "svc" / "api"
    project.mkdir(parents=True)
    commit_file(repo, "svc/api/app.py", "add the api")
    commit_file(repo, "other_service.py", "add another service")
    return project


def age(path, seconds=3600):
    old = time.time() - seconds
    os.utime(path, (old, old))


def test_monorepo_project_nudges_on_work_inside_the_project(mono, tmp_path):
    age(write_state(mono))
    (mono / "work.py").write_text("print(1)")
    out = sh.stop_decision({"session_id": "s1"}, mono, tmp_path / "m")
    assert out["decision"] == "block" and "Files changed after STATE.md" in out["reason"]


def test_monorepo_project_ignores_work_outside_the_project(mono, tmp_path):
    age(write_state(mono))
    (mono.parent.parent / "other_service.py").write_text("changed")
    (mono.parent.parent / "brand_new.py").write_text("new")
    assert sh.stop_decision({"session_id": "s1"}, mono, tmp_path / "m") is None


def test_monorepo_project_ignores_its_own_state_files_and_worktrees(mono, tmp_path):
    state = write_state(mono)
    (state.parent / "DECISIONS.md").write_text("x")
    wt = mono / ".claude" / "worktrees" / "wf_1"
    wt.mkdir(parents=True)
    (wt / "f.txt").write_text("x")
    age(state)
    assert sh.stop_decision({"session_id": "s1"}, mono, tmp_path / "m") is None


def test_monorepo_project_counts_commits_inside_but_not_outside_the_project(mono, tmp_path):
    root = mono.parent.parent
    write_state(mono)
    commit_file(root, "other_service.py", "touch only the other service", content="v2")
    assert sh.stop_decision({"session_id": "s1"}, mono, tmp_path / "m1") is None
    commit_file(root, "svc/api/app.py", "change the api", content="v2")
    out = sh.stop_decision({"session_id": "s2"}, mono, tmp_path / "m2")
    assert out["decision"] == "block" and "2 commit(s)" in out["reason"]


def test_monorepo_project_state_files_committed_in_the_subdirectory_do_not_count(mono, tmp_path):
    write_state(mono)
    commit_file(mono.parent.parent, "svc/api/.claude/state/DECISIONS.md", "log a decision")
    assert sh.stop_decision({"session_id": "s1"}, mono, tmp_path / "m") is None


def test_monorepo_session_start_and_check_work_like_a_root_project(mono):
    write_state(mono, updated=TODAY.isoformat())
    commit_file(mono.parent.parent, "svc/api/feature.py", "add a feature")
    assert "NOTE: 1 commit(s)" in ctx(sh.build_session_start({"source": "startup"}, mono, TODAY))
    report = sh.check_report(mono, TODAY)
    assert "Commits since head: 1" in report and "Freshness: ok" in report


# --- check ---------------------------------------------------------------------------------

def test_check_report_for_a_healthy_state(repo):
    state = write_state(repo)
    report = sh.check_report(repo, TODAY)
    assert f"STATE.md: {len(state.read_text(encoding='utf-8').splitlines())} lines (cap 80)" in report
    assert "OVER" not in report
    assert "Structure: ok" in report and "Freshness: ok" in report and "Secrets: none" in report


def test_check_report_prints_the_age_of_a_valid_date_only(repo):
    write_state(repo, updated="2026-11-20")
    assert "Updated: 2026-11-20 (4 days ago)" in sh.check_report(repo, TODAY)
    write_state(repo, updated="yesterday")
    assert "Updated:" not in sh.check_report(repo, TODAY)


def test_check_report_lists_every_kind_of_finding_without_the_secret(repo):
    secret = "ghp_" + "d" * 36
    write_state(repo, body=f"note: {secret}\n" + VALID_BODY.replace("## Done\n", "") + "row\n" * 120,
                updated="2026-10-01")
    report = sh.check_report(repo, TODAY)
    assert "OVER" in report  # line cap
    assert "## Done" in report  # structure
    assert "STALE:" in report  # freshness
    assert "STATE.md:5" in report  # secret location
    assert secret not in report


def test_check_report_never_echoes_a_secret_pasted_on_the_head_line(repo):
    secret = "ghp_" + "Z" * 36
    write_state(repo, head_sha=secret)
    report = sh.check_report(repo, TODAY)
    assert secret not in report
    assert "STALE: recorded head is not a valid sha." in report
    assert "STATE.md:3" in report  # the secret is still located


def test_check_report_prints_commits_since_head(repo):
    write_state(repo, updated=TODAY.isoformat())
    assert "Commits since head: 0" in sh.check_report(repo, TODAY)
    commit_file(repo, "one.txt", "one")
    commit_file(repo, "two.txt", "two")
    report = sh.check_report(repo, TODAY)
    assert "Commits since head: 2" in report
    assert "Freshness: ok" in report  # commits alone are informational, not STALE


def test_check_report_omits_the_commit_count_when_head_is_not_in_the_repo(repo):
    write_state(repo, head_sha="deadbee")
    report = sh.check_report(repo, TODAY)
    assert "Commits since head" not in report and "STALE:" in report


@pytest.mark.parametrize("setup", ["no git", "no commit"])
def test_check_report_says_when_commits_could_not_be_checked(tmp_path, setup):
    if setup == "no commit":
        git(tmp_path, "init", "-q")
    write_state(tmp_path, head_sha="unknown")
    report = sh.check_report(tmp_path, TODAY)
    assert "Freshness: ok" not in report and "STALE" not in report
    assert "Freshness: date ok; commits not checked (no git history to compare)" in report
    assert "STALE:" not in ctx(sh.build_session_start({"source": "startup"}, tmp_path, TODAY))


def test_check_report_flags_head_unknown_once_the_repo_has_commits(repo):
    write_state(repo, head_sha="unknown")
    assert "STALE: recorded head unknown" in sh.check_report(repo, TODAY)


def test_check_report_flags_a_state_over_the_char_cap(repo):
    write_state(repo, body=build_body({"Constraints & gotchas": "word " * 2000 + "\n"}))
    report = sh.check_report(repo, TODAY)
    assert "OVER" in report and "8000" in report
    assert any(line.startswith("Structure:") and "characters" in line for line in report.splitlines())
    write_state(repo)
    assert "OVER" not in sh.check_report(repo, TODAY)


def test_check_report_lists_secrets_in_the_archive_by_relative_path(repo):
    write_state(repo)
    archive = repo / ".claude" / "state" / "archive"
    archive.mkdir()
    (archive / "2026-11.md").write_text("# Archive\nok\n" + "AK" "IAABCDEFGHIJKLMNOP\n", encoding="utf-8")
    report = sh.check_report(repo, TODAY)
    assert "Se" "cret: archive/2026-11.md:3" in report and "AK" "IAABCDEFGHIJKLMNOP" not in report


def test_session_start_never_echoes_a_malformed_head_in_its_warning(repo):
    write_state(repo, head_sha="--upload-pack=evil")
    warning = ctx(sh.build_session_start({"source": "startup"}, repo, TODAY)).split("Verify against")[0]
    assert "evil" not in warning and "not a valid sha" in warning


def write_state_bytes(repo, name, data):
    d = repo / ".claude" / "state"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)


def test_undecodable_state_files_still_get_a_report_and_a_secret_block(repo, tmp_path, monkeypatch):
    key = "AK" "IAABCDEFGHIJKLMNOP"
    write_state_bytes(repo, "STATE.md", state_text().encode("utf-8") + b"caf\xe9\n")  # stray cp1252 byte
    write_state_bytes(repo, "DECISIONS.md", f"# Decisions\nkey {key} caf\xe9\n".encode("latin-1"))
    code, out = run_main(["check"], {}, repo, monkeypatch)
    assert code == 0
    assert "STATE.md:" in out and "Se" "cret: DECISIONS.md:2" in out and key not in out
    blocked = sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m")
    assert blocked["decision"] == "block"
    assert "DECISIONS.md:2" in blocked["reason"] and key not in blocked["reason"]


def test_utf16_state_file_is_decoded_and_scanned_for_secrets(repo, tmp_path):
    secret = "ghp_" + "f" * 36
    write_state_bytes(repo, "STATE.md", state_text(f"note: {secret}\n" + VALID_BODY).encode("utf-16"))
    out = sh.stop_decision({"session_id": "s1"}, repo, tmp_path / "m")
    assert out["decision"] == "block"
    assert "STATE.md:5" in out["reason"] and secret not in out["reason"]
    assert "Structure: ok" in sh.check_report(repo, TODAY)


def test_session_start_injects_an_undecodable_state_file(repo):
    write_state_bytes(repo, "STATE.md", state_text().encode("utf-8") + b"caf\xe9\n")
    assert "Ship the thing." in ctx(sh.build_session_start({"source": "startup"}, repo, TODAY))


def test_check_report_without_state_file(repo):
    assert "STATE.md" in sh.check_report(repo, TODAY)


def test_main_check_prints_report_and_never_reads_stdin(repo, monkeypatch):
    write_state(repo, updated=date.today().isoformat())

    class NoStdin:
        def read(self):
            raise AssertionError("check must not wait for a hook payload")

    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    out = io.StringIO()
    assert sh.main(["check"], NoStdin(), out) == 0
    assert "cap 80" in out.getvalue()
    assert "Structure: ok" in out.getvalue()


def test_main_check_never_raises(repo, monkeypatch):
    write_state(repo)

    def boom(_text):
        raise RuntimeError("boom")

    monkeypatch.setattr(sh, "structure_problems", boom)
    code, _ = run_main(["check"], {}, repo, monkeypatch)
    assert code == 0


# --- pre-compact and entry point -----------------------------------------------------------

def test_pre_compact_text_protects_state():
    text = sh.pre_compact_text()
    assert "STATE.md" in text and "verbatim" in text


def test_pre_compact_text_keeps_a_facts_block_verbatim():
    sentence = next(s for s in sh.pre_compact_text().split(". ") if "## Facts" in s)
    assert "verbatim" in sentence


# --- git calls -----------------------------------------------------------------------------

def test_every_git_call_is_capped_at_four_seconds(monkeypatch):
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(cmd, 0, stdout=b"out", stderr=b"")

    monkeypatch.setattr(sh.subprocess, "run", fake_run)
    assert sh._git(".", "status") == "out"
    assert seen == [4]


def test_a_git_call_that_times_out_yields_none(monkeypatch):
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 4)

    monkeypatch.setattr(sh.subprocess, "run", fake_run)
    assert sh._git(".", "status") is None


def run_main(argv, payload, repo, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    out = io.StringIO()
    code = sh.main(argv, io.StringIO(payload if isinstance(payload, str) else json.dumps(payload)), out)
    return code, out.getvalue()


def test_main_session_start_prints_json(repo, monkeypatch):
    write_state(repo)
    code, out = run_main(["session-start"], {"source": "startup"}, repo, monkeypatch)
    assert code == 0
    assert "Ship the thing." in json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_main_never_fails_on_garbage_input(repo, monkeypatch):
    for sub in ("session-start", "stop", "pre-compact", "check"):
        code, _ = run_main([sub], "not json", repo, monkeypatch)
        assert code == 0


def cp1252_stdin(payload):
    """stdin as Python builds it under a Western Windows code page: UTF-8 bytes wrapped in a cp1252 text layer."""
    return io.TextIOWrapper(io.BytesIO(json.dumps(payload, ensure_ascii=False).encode("utf-8")), encoding="cp1252")


def test_the_cp1252_fixture_really_cannot_decode_the_payload():
    with pytest.raises(UnicodeDecodeError):
        cp1252_stdin({"cwd": "/tmp/ề"}).read()  # ề is E1 BB 81 in UTF-8; 0x81 is undefined in cp1252


def test_main_keeps_source_when_the_locale_is_not_utf8(repo, monkeypatch):
    write_state(repo)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    out = io.StringIO()
    sh.main(["session-start"], cp1252_stdin({"source": "compact", "transcript_path": "/tmp/ề/ọ.jsonl"}), out)
    text = json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
    assert "do not re-announce" in text.lower()


def test_main_keeps_stop_hook_active_when_the_locale_is_not_utf8(repo, monkeypatch):
    write_state(repo, body=f"note: {'ghp_' + 'h' * 36}\n" + VALID_BODY)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    out = io.StringIO()
    payload = {"stop_hook_active": True, "session_id": "s1", "transcript_path": "/tmp/ề/ọ.jsonl"}
    assert sh.main(["stop"], cp1252_stdin(payload), out) == 0
    assert out.getvalue() == ""  # the loop guard held


def test_main_decodes_bytes_stdin_with_replacement(repo, monkeypatch):
    write_state(repo)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    out = io.StringIO()
    raw = b'{"source": "compact", "cwd": "/tmp/\xff\xfe"}'  # invalid UTF-8 inside a string
    assert sh.main(["session-start"], io.BytesIO(raw), out) == 0
    assert "do not re-announce" in out.getvalue().lower()


def test_check_and_kiro_session_start_print_any_language_on_a_legacy_code_page(repo):
    write_state(repo, body=build_body({"Current state": "Bản đồ tiến độ.\n"}))
    archive = repo / ".claude" / "state" / "archive"
    archive.mkdir()
    (archive / "kế-hoạch.md").write_text("AK" "IAABCDEFGHIJKLMNOP\n", encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "CLAUDE_PROJECT_DIR": str(repo)}
    for args, needle in ((["check"], "archive/kế-hoạch.md:1"), (["session-start", "--kiro"], "Bản đồ tiến độ.")):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], input=b"{}", env=env, capture_output=True,
                              timeout=30)
        assert needle in proc.stdout.decode("utf-8"), args


def test_main_unknown_subcommand_is_harmless(repo, monkeypatch):
    code, out = run_main(["bogus"], {}, repo, monkeypatch)
    assert code == 0 and out == ""


# --- User-level (global) mode: `<sub> --user`, registered in ~/.claude/settings.json ---


def run_user(sub, project_dir, payload=None, optout=None, monkeypatch=None):
    if optout is not None:
        monkeypatch.setattr(sh, "optout_path", lambda: optout)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project_dir))
    out = io.StringIO()
    sh.main([sub, "--user"], io.StringIO(json.dumps(payload or {})), out)
    return out.getvalue()


def write_project_hooks(project_dir, script="x/project-state/scripts/state_hook.py"):
    (project_dir / ".claude").mkdir(exist_ok=True)
    (project_dir / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [
        {"type": "command", "command": "python", "args": [script, "session-start"]}]}]}}))


def test_user_mode_offers_init_once_when_no_state(tmp_path, monkeypatch):
    out = run_user("session-start", tmp_path, optout=tmp_path / "optout.txt", monkeypatch=monkeypatch)
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert "AskUserQuestion" in ctx and "init" in ctx
    assert "optout" in ctx and str(SCRIPT.resolve()) in ctx
    assert not (tmp_path / ".claude").exists()  # nothing is written before the user agrees


def test_user_mode_silent_after_optout(tmp_path, monkeypatch):
    optout = tmp_path / "home" / "optout.txt"
    monkeypatch.setattr(sh, "optout_path", lambda: optout)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    out = io.StringIO()
    sh.main(["optout"], io.StringIO(""), out)
    assert str(tmp_path.resolve()) in optout.read_text(encoding="utf-8")
    assert run_user("session-start", tmp_path, monkeypatch=monkeypatch) == ""


@pytest.mark.parametrize("script", ["x/project-state/scripts/state_hook.py", "x\\project-state\\scripts\\state_hook.py"])
def test_user_mode_silent_when_project_hooks_registered(repo, monkeypatch, script):
    write_project_hooks(repo, script)
    for sub in ("session-start", "stop", "pre-compact"):
        assert run_user(sub, repo, optout=repo / "o.txt", monkeypatch=monkeypatch) == ""


def test_a_foreign_hook_with_a_similar_script_name_does_not_silence_the_user_hooks(repo, monkeypatch):
    write_state(repo)
    write_project_hooks(repo, "tools/game_state_hook.py")
    assert run_user("session-start", repo, optout=repo / "o.txt", monkeypatch=monkeypatch)


def test_user_mode_injects_state_without_project_hooks(repo, monkeypatch):
    state = repo / ".claude" / "state"
    state.mkdir(parents=True)
    (state / "STATE.md").write_text(f"# Project state\nupdated: 2026-11-24\nhead: {head(repo)}\n\n## Next\n- ship it\n",
                                    encoding="utf-8")
    out = run_user("session-start", repo, optout=repo / "o.txt", monkeypatch=monkeypatch)
    assert "ship it" in json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert run_user("pre-compact", repo, monkeypatch=monkeypatch)


def test_user_mode_no_state_stop_and_precompact_silent(tmp_path, monkeypatch):
    for sub in ("stop", "pre-compact"):
        assert run_user(sub, tmp_path, optout=tmp_path / "o.txt", monkeypatch=monkeypatch) == ""


# --- per-session tracking (several sessions on one project) ---------------------------------

def tracked_session(repo, tmp_path, session="s1"):
    """A session started with `session-start --track`: its journal exists, so stop judges only its own edits."""
    journal = tmp_path / "j"
    sh.start_journal({"session_id": session}, journal)
    return journal


def edit(repo, journal, rel, session="s1", content="x"):
    """The file write an Edit tool call makes, then the PostToolUse record of it."""
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    sh.track_tool({"session_id": session, "tool_name": "Edit", "tool_input": {"file_path": str(path)}},
                  repo, journal)


def stop(repo, tmp_path, journal, session="s1"):
    return sh.stop_decision({"session_id": session}, repo, tmp_path / "m", journal)


def test_tracked_stop_ignores_files_another_session_changed(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    state = write_state(repo)
    age(state)
    (repo / "theirs.py").write_text("x")  # written by a concurrent session, not recorded in s1's journal
    assert stop(repo, tmp_path, journal) is None


def test_tracked_stop_nudges_and_names_its_own_edit_after_its_last_state_write(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    write_state(repo)
    edit(repo, journal, "mine.py")
    out = stop(repo, tmp_path, journal)
    assert out["decision"] == "block" and "mine.py" in out["reason"]


def test_tracked_stop_nudges_when_another_session_wrote_the_state_after_its_edit(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    edit(repo, journal, "mine.py")
    write_state(repo)  # a concurrent session rewrote STATE.md later: s1's work is still not recorded
    assert stop(repo, tmp_path, journal)["decision"] == "block"


def test_tracked_stop_silent_after_the_session_writes_the_state_itself(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    write_state(repo)
    edit(repo, journal, "mine.py")
    edit(repo, journal, ".claude/state/STATE.md", content=state_text(head_sha=head(repo)))
    assert stop(repo, tmp_path, journal) is None


def test_tracked_stop_ignores_paths_outside_the_project_and_agent_worktrees(repo, tmp_path, tmp_path_factory):
    journal = tracked_session(repo, tmp_path)
    write_state(repo)
    outside = tmp_path_factory.mktemp("elsewhere") / "note.md"
    outside.write_text("x")
    sh.track_tool({"session_id": "s1", "tool_name": "Write", "tool_input": {"file_path": str(outside)}}, repo, journal)
    edit(repo, journal, ".claude/worktrees/w1/a.py")
    assert stop(repo, tmp_path, journal) is None


def test_tracked_bash_counts_only_files_changed_while_the_command_ran(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    write_state(repo)
    before = repo / "before.py"
    before.write_text("x")
    age(before)  # dirty, but changed before the command started (another session)
    call = {"session_id": "s1", "tool_name": "Bash", "tool_use_id": "t1"}
    sh.track_bash_start(call, journal)
    (repo / "during.py").write_text("x")
    sh.track_tool(call, repo, journal)
    reason = stop(repo, tmp_path, journal)["reason"]
    assert "during.py" in reason and "before.py" not in reason


def test_tracked_bash_that_rewrites_the_state_counts_as_a_state_write(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    state = write_state(repo)
    edit(repo, journal, "mine.py")
    call = {"session_id": "s1", "tool_name": "Bash", "tool_use_id": "t2"}
    sh.track_bash_start(call, journal)
    state.write_text(state_text(head_sha=head(repo)), encoding="utf-8")
    sh.track_tool(call, repo, journal)
    assert stop(repo, tmp_path, journal) is None


def test_untracked_session_keeps_the_whole_tree_check(repo, tmp_path):
    stale_dirty_repo(repo)  # no journal: hooks installed before tracking existed
    assert stop(repo, tmp_path, tmp_path / "j")["decision"] == "block"


def test_track_without_a_journal_records_nothing(repo, tmp_path):
    (repo / "x.py").write_text("x")
    sh.track_tool({"session_id": "s1", "tool_name": "Edit", "tool_input": {"file_path": str(repo / "x.py")}},
                  repo, tmp_path / "j")
    assert not (tmp_path / "j").exists()


def test_main_session_start_opens_a_journal_only_with_track(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setattr(sh.tempfile, "gettempdir", lambda: str(tmp_path))
    write_state(repo)
    payload = json.dumps({"session_id": "plain", "source": "startup"})
    sh.main(["session-start"], io.StringIO(payload), io.StringIO())
    payload = json.dumps({"session_id": "tracked", "source": "startup"})
    sh.main(["session-start", "--track"], io.StringIO(payload), io.StringIO())
    journals = tmp_path / sh.JOURNAL_DIR
    assert (journals / "tracked.log").exists() and not (journals / "plain.log").exists()


def test_tracked_bash_without_a_state_file_records_no_state_write(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    call = {"session_id": "s1", "tool_name": "Bash", "tool_use_id": "t3"}
    sh.track_bash_start(call, journal)
    (repo / "during.py").write_text("x")
    sh.track_tool(call, repo, journal)
    assert "state" not in [kind for _, kind, _ in sh._read_journal(sh._journal_path(call, journal))]


def test_tracked_state_written_just_before_a_command_is_not_its_state_write(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    edit(repo, journal, "mine.py")
    write_state(repo)  # another session, a moment before the command (inside the file-time slack)
    call = {"session_id": "s1", "tool_name": "Bash", "tool_use_id": "t4"}
    sh.track_bash_start(call, journal)
    sh.track_tool(call, repo, journal)
    assert stop(repo, tmp_path, journal)["decision"] == "block"


# --- guard before a write to the state files (PreToolUse on Edit/Write/MultiEdit) ----------------

GUARD_TOKEN = "ghp_" + "a1B2" * 10


def guard(repo, tmp_path, monkeypatch, tool, tool_input, session="s1"):
    """Stdout of the PreToolUse hook, run through main; its journals are in tmp_path/JOURNAL_DIR."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setattr(sh.tempfile, "gettempdir", lambda: str(tmp_path))
    out = io.StringIO()
    payload = {"session_id": session, "tool_name": tool, "tool_use_id": "g1", "tool_input": tool_input}
    assert sh.main(["track-bash"], io.StringIO(json.dumps(payload)), out) == 0
    return out.getvalue()


@pytest.mark.parametrize("tool,fields", [
    ("Write", {"content": f"x\n{GUARD_TOKEN}\n"}),
    ("Edit", {"old_string": "x", "new_string": GUARD_TOKEN}),
    ("MultiEdit", {"edits": [{"old_string": "x", "new_string": "ok"}, {"old_string": "y", "new_string": GUARD_TOKEN}]}),
])
@pytest.mark.parametrize("name", ["STATE.md", "DECISIONS.md", "archive/2026-11.md"])
def test_guard_denies_a_secret_without_echoing_it(repo, tmp_path, monkeypatch, tool, fields, name):
    state = write_state(repo)
    out = guard(repo, tmp_path, monkeypatch, tool, {"file_path": str(state.parent / name), **fields})
    decision = json.loads(out)["hookSpecificOutput"]
    assert decision["hookEventName"] == "PreToolUse" and decision["permissionDecision"] == "deny"
    assert "GitHub token" in decision["permissionDecisionReason"] and GUARD_TOKEN not in out
    assert not (state.parent / "archive" / "STATE.prev.md").exists()


def test_guard_passes_pointers_removals_and_files_outside_the_state_directory(repo, tmp_path, monkeypatch):
    state = str(write_state(repo))
    for tool, tool_input in [
            ("Edit", {"file_path": state, "old_string": "x", "new_string": "to" "ken: config/credentials.local.yaml\n"}),
            ("Edit", {"file_path": state, "old_string": GUARD_TOKEN, "new_string": "(see the key store)"}),
            ("Write", {"file_path": str(repo / "a.txt"), "content": GUARD_TOKEN})]:
        assert guard(repo, tmp_path, monkeypatch, tool, tool_input) == ""


def test_guard_copies_only_another_sessions_version_of_the_state(repo, tmp_path, monkeypatch):
    journal = tmp_path / sh.JOURNAL_DIR
    sh.start_journal({"session_id": "s1"}, journal)
    state = write_state(repo)
    prev = state.parent / "archive" / "STATE.prev.md"
    call = {"file_path": str(state), "old_string": "x", "new_string": "new"}
    guard(repo, tmp_path, monkeypatch, "Write", {"file_path": str(state.parent / "DECISIONS.md"), "content": "x"})
    assert not prev.exists()

    theirs = state.read_bytes()
    assert guard(repo, tmp_path, monkeypatch, "Edit", call) == ""
    assert prev.read_bytes() == theirs  # this session has not written the state yet
    edit(repo, journal, ".claude/state/STATE.md", content="mine")
    guard(repo, tmp_path, monkeypatch, "Edit", call)
    assert prev.read_bytes() == theirs  # its own version never replaces the copy

    state.write_text("another session", encoding="utf-8")
    later = time.time() + 5
    os.utime(state, (later, later))
    guard(repo, tmp_path, monkeypatch, "Edit", call)
    assert prev.read_text(encoding="utf-8") == "another session"


@pytest.mark.parametrize("flags,started", [
    (["--user"], True),  # user-level hooks: session-start offers init and opens no journal
    ([], True),  # project hooks: session-start opens the journal
    ([], False),  # project hooks that go live in the middle of the session
])
def test_session_begun_without_a_state_is_tracked_from_its_first_own_state_write(repo, tmp_path_factory, monkeypatch,
                                                                                flags, started):
    temp = tmp_path_factory.mktemp("temp")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setattr(sh.tempfile, "gettempdir", lambda: str(temp))
    monkeypatch.setattr(sh, "optout_path", lambda: temp / "optout.txt")

    def hook(sub, *more, **payload):
        out = io.StringIO()
        assert sh.main([sub, *more, *flags], io.StringIO(json.dumps({"session_id": "init", **payload})), out) == 0
        return out.getvalue()

    def write(path, content):
        call = {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": content}}
        if path.name == "STATE.md":
            call = {"tool_name": "Edit", "tool_input": {"file_path": str(path), "new_string": content,
                                                        "old_string": path.read_text(encoding="utf-8")}}
        hook("track-bash", **call)
        path.write_text(content, encoding="utf-8")
        hook("track", **call)

    if started:
        assert "project-state init" in hook("session-start", "--track")
    theirs = build_body({"In progress": "- their item\n"})
    state = write_state(repo, theirs)
    prev = state.parent / "archive" / "STATE.prev.md"
    write(state, state_text(head_sha=head(repo)))
    write(state, state_text(head_sha=head(repo)) + "\n")
    assert "their item" in prev.read_text(encoding="utf-8")  # not replaced by this session's first write

    (repo / "theirs.py").write_text("x")
    later = time.time() + 5
    os.utime(repo / "theirs.py", (later, later))
    assert hook("stop") == ""
    write(repo / "mine.py", "x")
    reason = json.loads(hook("stop"))["reason"]
    assert "mine.py" in reason and "theirs.py" not in reason


def test_user_hooks_stay_silent_and_write_nothing_in_a_declined_folder(repo, tmp_path_factory, monkeypatch):
    temp = tmp_path_factory.mktemp("temp")
    monkeypatch.setattr(sh.tempfile, "gettempdir", lambda: str(temp))
    optout = temp / "optout.txt"
    optout.write_text(str(repo.resolve()) + "\n", encoding="utf-8")
    call = {"session_id": "s1", "tool_name": "Write", "tool_input": {"file_path": str(repo / "a.txt"), "content": "x"}}
    for sub in ("session-start", "track-bash", "track", "stop"):
        assert run_user(sub, repo, call, optout=optout, monkeypatch=monkeypatch) == ""
    assert not (repo / ".claude").exists() and [p.name for p in temp.iterdir()] == ["optout.txt"]


def test_guard_treats_a_state_written_through_bash_as_its_own(repo, tmp_path, monkeypatch):
    journal = tmp_path / sh.JOURNAL_DIR
    sh.start_journal({"session_id": "s1"}, journal)
    state = write_state(repo)
    call = {"session_id": "s1", "tool_name": "Bash", "tool_use_id": "t1"}
    sh.track_bash_start(call, journal)
    written = time.time_ns() // 1000 * 1000 + 1_000_000_100  # not a whole microsecond: the journal rounds it down
    os.utime(state, ns=(written, written))
    sh.track_tool(call, repo, journal)
    guard(repo, tmp_path, monkeypatch, "Edit", {"file_path": str(state), "old_string": "x", "new_string": "new"})
    assert not (state.parent / "archive" / "STATE.prev.md").exists()


def test_guard_never_copies_a_state_that_holds_a_secret(repo, tmp_path, monkeypatch):
    state = write_state(repo, build_body({"Current state": GUARD_TOKEN + "\n"}))
    guard(repo, tmp_path, monkeypatch, "Edit", {"file_path": str(state), "old_string": GUARD_TOKEN, "new_string": "x"})
    assert not (state.parent / "archive" / "STATE.prev.md").exists()


def denied(out):
    """The deny reason in the guard's stdout; "" when the write is allowed."""
    return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""


def state_file(repo, name, text):
    path = repo / ".claude" / "state" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("name", ["STATE.md", "DECISIONS.md", "archive/2026-11.md"])
def test_guard_denies_a_write_over_a_record_file(repo, tmp_path, monkeypatch, name):
    write_state(repo)
    path = repo / ".claude" / "state" / name
    path.parent.mkdir(exist_ok=True)
    path.touch()
    out = guard(repo, tmp_path, monkeypatch, "Write", {"file_path": str(path), "content": "new"})
    assert "with Edit" in denied(out)


def test_guard_allows_a_write_that_creates_a_new_record_file(repo, tmp_path, monkeypatch):
    state_dir = write_state(repo).parent
    for name in ("DECISIONS.md", "archive/2026-11.md", "tickets/W1.md"):
        assert guard(repo, tmp_path, monkeypatch, "Write", {"file_path": str(state_dir / name), "content": "x"}) == ""


@pytest.mark.parametrize("tool,fields", [("Write", {"content": "x"}), ("Edit", {"old_string": "", "new_string": "x"})])
def test_guard_denies_creating_the_state_by_hand(repo, tmp_path, monkeypatch, tool, fields):
    target = repo / ".claude" / "state" / "STATE.md"
    out = guard(repo, tmp_path, monkeypatch, tool, {"file_path": str(target), **fields})
    assert "/project-state init" in denied(out)


def test_user_hooks_guard_a_folder_without_a_state_unless_declined(tmp_path, monkeypatch):
    target = str(tmp_path / ".claude" / "state" / "STATE.md")
    call = {"session_id": "s1", "tool_name": "Write", "tool_input": {"file_path": target, "content": "x"}}
    optout = tmp_path / "optout.txt"
    out = run_user("track-bash", tmp_path, call, optout=optout, monkeypatch=monkeypatch)
    assert "/project-state init" in denied(out)
    optout.write_text(str(tmp_path.resolve()) + "\n", encoding="utf-8")
    assert run_user("track-bash", tmp_path, call, optout=optout, monkeypatch=monkeypatch) == ""


DECISION = "# Decisions\n\n## 2026-11-01 Use SQLite\nstatus: active\n"


def test_guard_keeps_the_decision_log_append_only(repo, tmp_path, monkeypatch):
    write_state(repo)
    log = str(state_file(repo, "DECISIONS.md", DECISION))
    append = {"old_string": "status: active\n", "new_string": "status: active\n\n## 2026-11-24 Use Postgres\n"}
    rewrite = {"old_string": "status: active", "new_string": "status: dropped"}
    assert guard(repo, tmp_path, monkeypatch, "Edit", {"file_path": log, **append}) == ""
    for tool, fields in (("Edit", rewrite), ("MultiEdit", {"edits": [append, rewrite]})):
        assert "new entry" in denied(guard(repo, tmp_path, monkeypatch, tool, {"file_path": log, **fields}))


def test_guard_keeps_the_archive_append_only(repo, tmp_path, monkeypatch):
    write_state(repo)
    archive = str(state_file(repo, "archive/2026-11.md", "# Done in November\n" + FIRST_DONE))
    append = {"old_string": FIRST_DONE, "new_string": FIRST_DONE + "- 2026-11-23 Second thing (git log).\n"}
    removal = {"old_string": FIRST_DONE, "new_string": ""}
    assert guard(repo, tmp_path, monkeypatch, "Edit", {"file_path": archive, **append}) == ""
    for tool, fields in (("Edit", removal), ("MultiEdit", {"edits": [append, removal]})):
        assert "append-only" in denied(guard(repo, tmp_path, monkeypatch, tool, {"file_path": archive, **fields}))


@pytest.mark.parametrize("name", ["DECISIONS.md", "archive/2026-11.md"])
def test_guard_lets_a_secret_leave_a_record_file(repo, tmp_path, monkeypatch, name):
    write_state(repo)
    value = "abcdef0123456789abcdef"
    log = str(state_file(repo, name, "# Records\n" + "to" f"ken: {value}\n"))
    # old_string is the value alone: the line it sits on is what holds the secret
    removal = {"file_path": log, "old_string": value, "new_string": "(see the key store)"}
    assert guard(repo, tmp_path, monkeypatch, "Edit", removal) == ""


FIRST_DONE = "- 2026-11-01 First thing (pytest: 3 passed).\n"
TWO_DONE = "- 2026-11-23 Second thing (git log).\n" + FIRST_DONE


def test_guard_denies_removing_a_done_item_until_it_is_archived(repo, tmp_path, monkeypatch):
    state = write_state(repo, build_body({"Done": TWO_DONE}))
    state_file(repo, "archive/STATE.prev.md", FIRST_DONE)  # the hook's own copy is not the archive
    removal = {"file_path": str(state), "old_string": FIRST_DONE, "new_string": ""}
    reason = denied(guard(repo, tmp_path, monkeypatch, "Edit", removal))
    assert "archive/YYYY-MM.md" in reason and "2026-11-01" in reason and "First thing" not in reason
    state_file(repo, "archive/2026-11.md", "# Done in November\n" + FIRST_DONE)
    assert guard(repo, tmp_path, monkeypatch, "Edit", removal) == ""


@pytest.mark.parametrize("old,new,allowed", [
    ("First thing (pytest: 3 passed).", "The first thing, reworded (pytest: 3 passed).", True),  # same date
    ("- 2026-11-01 First", "- 2026-11-02 First", True),  # same text, date corrected
    (FIRST_DONE, "- 2026-11-24 Other work (ok).\n", False),  # another item takes its place
    ("## Done\n", "## Done\n- 2026-11-24 Third thing (ok).\n", True),
])
def test_guard_tells_a_reworded_done_item_from_a_removed_one(repo, tmp_path, monkeypatch, old, new, allowed):
    state = write_state(repo, build_body({"Done": TWO_DONE}))
    out = guard(repo, tmp_path, monkeypatch, "Edit", {"file_path": str(state), "old_string": old, "new_string": new})
    assert (out == "") is allowed


@pytest.mark.parametrize("line", ["- ?", "- Set up CI ?", "- <what was finished>"])
def test_guard_lets_an_unfilled_done_line_go(repo, tmp_path, monkeypatch, line):
    state = write_state(repo, build_body({"Done": line + "\n"}))
    call = {"file_path": str(state), "old_string": line, "new_string": "- (none)"}
    assert guard(repo, tmp_path, monkeypatch, "Edit", call) == ""


def test_guard_lets_a_done_item_move_back_to_in_progress(repo, tmp_path, monkeypatch):
    moved = "- First thing (pytest: 3 passed). check failed: 1 error\n"
    removal = {"old_string": FIRST_DONE, "new_string": ""}
    state = write_state(repo, build_body({"Done": TWO_DONE}))
    reason = denied(guard(repo, tmp_path, monkeypatch, "Edit", {"file_path": str(state), **removal}))
    assert "written there first" in reason and "keeping its whole text after the date" in reason
    edits = [removal, {"old_string": "## In progress\n- (none)\n", "new_string": "## In progress\n" + moved}]
    assert guard(repo, tmp_path, monkeypatch, "MultiEdit", {"file_path": str(state), "edits": edits}) == ""
    write_state(repo, build_body({"In progress": moved, "Done": TWO_DONE}))  # written there by an earlier edit
    assert guard(repo, tmp_path, monkeypatch, "Edit", {"file_path": str(state), **removal}) == ""


def test_guard_fails_open_when_the_record_check_breaks(repo, tmp_path, monkeypatch):
    state = write_state(repo)
    monkeypatch.setattr(sh, "_lost_records", None)  # calling it raises
    assert guard(repo, tmp_path, monkeypatch, "Write", {"file_path": str(state), "content": "x"}) == ""
    assert (state.parent / "archive" / "STATE.prev.md").exists()


def test_track_bash_still_journals_the_start_of_a_bash_call(repo, tmp_path, monkeypatch):
    journal = tmp_path / sh.JOURNAL_DIR
    sh.start_journal({"session_id": "s1"}, journal)
    assert guard(repo, tmp_path, monkeypatch, "Bash", {"command": "ls"}) == ""
    assert [e[1:] for e in sh._read_journal(journal / "s1.log")] == [("bash-start", "g1")]


# --- Kiro profile (`--kiro`) --------------------------------------------------------------------

def run_kiro(argv, payload, monkeypatch, repo, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setattr(sh.tempfile, "gettempdir", lambda: str(tmp_path))
    out, err = io.StringIO(), io.StringIO()
    code = sh.main(argv, io.StringIO(json.dumps(payload)), out, err)
    return code, out.getvalue(), err.getvalue()


def test_kiro_session_start_prints_plain_text_context(repo, tmp_path, monkeypatch):
    write_state(repo)
    code, out, _ = run_kiro(["session-start", "--track", "--kiro"], {"session_id": "k1"}, monkeypatch, repo, tmp_path)
    assert code == 0 and out.startswith("PROJECT STATE") and "## Next" in out
    assert (tmp_path / sh.JOURNAL_DIR / "k1.log").exists()


def test_kiro_stop_sends_the_nudge_on_stderr_with_a_non_zero_exit(repo, tmp_path, monkeypatch):
    stale_dirty_repo(repo)
    code, out, err = run_kiro(["stop", "--kiro"], {"session_id": "k1"}, monkeypatch, repo, tmp_path)
    assert code == 1 and out == "" and "STATE.md" in err


def test_kiro_stop_is_silent_with_exit_zero_when_nothing_is_due(repo, tmp_path, monkeypatch):
    write_state(repo)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "state")
    assert run_kiro(["stop", "--kiro"], {"session_id": "k1"}, monkeypatch, repo, tmp_path) == (0, "", "")


@pytest.mark.parametrize("tool,field", [("fs_write", "path"), ("str_replace", "path"), ("write", "file_path"),
                                        ("fs_append", "path")])
def test_kiro_write_tools_are_tracked(repo, tmp_path, tool, field):
    journal = tracked_session(repo, tmp_path)
    write_state(repo)
    (repo / "mine.py").write_text("x")
    sh.track_tool({"session_id": "s1", "tool_name": tool, "tool_input": {field: str(repo / "mine.py")}},
                  repo, journal)
    assert "mine.py" in stop(repo, tmp_path, journal)["reason"]


def test_kiro_shell_without_a_tool_use_id_pairs_start_and_end_in_order(repo, tmp_path):
    journal = tracked_session(repo, tmp_path)
    write_state(repo)
    call = {"session_id": "s1", "tool_name": "execute_bash", "tool_input": {"command": "touch during.py"}}
    sh.track_bash_start(call, journal)
    (repo / "during.py").write_text("x")
    sh.track_tool(call, repo, journal)
    assert "during.py" in stop(repo, tmp_path, journal)["reason"]
