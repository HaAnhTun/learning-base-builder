"""Tests for the project-state board (scripts/board.py) and its place in the hooks."""
import codecs
import os
import re
import stat
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
import board as b  # noqa: E402
import state_hook as sh  # noqa: E402

SECRET = "ghp_" + "a1B2" * 10
WRITTEN = {"Goal": "Ship it.", "Done when": "pytest passes.", "Decisions before start": "- SQLite: no server. Rejected: files."}


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / ".claude/state").mkdir(parents=True)
    (root / ".claude/state/STATE.md").write_text("# Project state\n", encoding="utf-8")
    return root


@pytest.fixture
def run(project, capsys):
    """run(*argv) -> (exit code, printed text)"""
    def call(*argv):
        code = b.main([str(a) for a in argv], project)
        return code, capsys.readouterr().out
    return call


def state(project, rel):
    return project / ".claude/state" / rel


def read(project, rel):
    return state(project, rel).read_text(encoding="utf-8")


def fill(project, ticket_id, **overrides):
    """Write the three sections `start` asks for, as the agent would."""
    path = state(project, f"tickets/{ticket_id}.md")
    text = path.read_text(encoding="utf-8")
    for name, value in {**WRITTEN, **overrides}.items():
        text = re.sub(rf"(## {name}\n).*?\n(?=\n## )", lambda m: m.group(1) + value + "\n", text, flags=re.S)
    path.write_text(text, encoding="utf-8", newline="\n")


def field(project, ticket_id, name):
    return b.own_tickets(project)[ticket_id]["fields"].get(name)


def started(run, project, title="A", *options):
    """A new ticket that is doing; returns its id."""
    ticket_id = re.search(r"created (\S+):", run("new", title, *options)[1]).group(1)
    fill(project, ticket_id)
    assert run("start", ticket_id)[0] == 0
    return ticket_id


# --- tickets and the breakdown -------------------------------------------------------------

def test_ids_follow_the_breakdown_and_are_never_reused(run, project):
    for argv in (("a",), ("b",), ("a1", "--parent", "W1"), ("a2", "--parent", "W1"), ("a2x", "--parent", "W1.2")):
        assert run("new", *argv)[0] == 0
    assert list(b.own_tickets(project)) == ["W1", "W1.1", "W1.2", "W1.2.1", "W2"]
    run("drop", "W2", "not needed")
    assert "created W3" in run("new", "c")[1]


def test_ids_sort_by_value(run, project):
    for n in range(11):
        run("new", f"t{n}")
    assert list(b.own_tickets(project))[-2:] == ["W10", "W11"]


def test_a_title_that_looks_like_a_placeholder_is_kept_as_text(run, project):
    run("new", "explain <id> and <now>")
    assert field(project, "W1", "title") == "explain <id> and <now>"


def test_a_title_in_another_language_survives(run, project):
    run("new", "Gom ghi chú: quyết định trước khi làm")
    assert field(project, "W1", "title") == "Gom ghi chú: quyết định trước khi làm"
    assert "quyết định" in read(project, "BOARD.md")


@pytest.mark.parametrize("argv, said", [
    (("new", "x", "--parent", "W9"), "no ticket W9"),
    (("new", "x", "--deps", "W9"), "no ticket W9"),
    (("new", "   "), "empty"),
    (("new", "x", "--parent", "W1", "--deps", "W1"), "cannot wait for W1"),
    (("start", "W9"), "no ticket W9"),
    (("done", "W1", "--evidence", "ok"), "run `start W1` first"),
    (("sorted", "_inbox/none.md"), "not a gathered file"),
])
def test_wrong_commands_are_refused_and_change_nothing(run, project, argv, said):
    run("new", "first")
    before = {p: p.read_bytes() for p in state(project, "").rglob("*") if p.is_file()}
    code, out = run(*argv)
    assert code == 1 and said in out
    assert {p: p.read_bytes() for p in state(project, "").rglob("*") if p.is_file()} == before


def test_without_a_state_file_every_command_points_to_init(tmp_path, capsys):
    assert b.main(["new", "x"], tmp_path) == 1
    assert "/project-state init" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


# --- decisions come before the work --------------------------------------------------------

def test_start_is_refused_until_the_three_sections_are_written(run, project):
    run("new", "a")
    code, out = run("start", "W1")
    assert code == 1 and "Goal, Done when, Decisions before start" in out
    assert field(project, "W1", "status") == "todo"
    fill(project, "W1", **{"Decisions before start": "?"})
    assert "write Decisions before start" in run("start", "W1")[1]
    fill(project, "W1", **{"Decisions before start": ""})
    assert "write Decisions before start" in run("start", "W1")[1]
    fill(project, "W1", **{"Decisions before start": "none: one obvious way"})
    assert run("start", "W1") == (0, "W1 is doing\n")


def test_the_life_of_a_ticket_is_logged_in_the_ticket_and_the_history(run, project):
    started(run, project)
    run("note", "W1", "chose WAL: readers must not block")
    run("block", "W1", "waits for the key")
    assert (field(project, "W1", "status"), field(project, "W1", "note")) == ("blocked", "waits for the key")
    run("start", "W1")
    assert field(project, "W1", "note") == ""
    assert run("done", "W1", "--evidence", "pytest: 12 passed")[0] == 0
    text = read(project, "tickets/W1.md")
    log, evidence = text.split("## Log\n")[1].split("## Evidence\n")
    assert [line.split(" ", 3)[3] for line in log.strip().splitlines()] == [
        "started", "chose WAL: readers must not block", "block: waits for the key", "started", "done"]
    assert "pytest: 12 passed" in evidence
    events = [line.split(" ")[4] for line in read(project, "HISTORY.md").splitlines() if line.startswith("- ")]
    assert events == ["new:", "start:", "note:", "block:", "start:", "done:"]
    assert run("check") == (0, "Board: ok\n")


def test_done_needs_evidence_and_closed_children(run, project):
    started(run, project)
    started(run, project, "child", "--parent", "W1")
    assert "open children: W1.1" in run("done", "W1", "--evidence", "ok")[1]
    assert "evidence is empty" in run("done", "W1.1", "--evidence", " ")[1]
    with pytest.raises(SystemExit) as wrong:
        b.main(["done", "W1.1"], project)
    assert wrong.value.code == 2
    run("done", "W1.1", "--evidence", "ok")
    assert run("done", "W1", "--evidence", "ok")[0] == 0


def test_dependencies_hold_a_ticket_and_its_children_back(run, project):
    started(run, project, "first")
    run("new", "second", "--deps", "W1")
    run("new", "part", "--parent", "W2")
    fill(project, "W2.1")
    assert "waits for W1" in run("start", "W2.1")[1]
    assert run("done", "W1", "--evidence", "ok")[1] == "W1 is done; now ready: W2.1\n"
    assert run("start", "W2.1")[0] == 0


def test_a_gate_waits_for_the_users_approval(run, project):
    run("new", "publish")
    fill(project, "W1")
    path = state(project, "tickets/W1.md")
    path.write_text(path.read_text(encoding="utf-8").replace("gate:", "gate: owner says go"), encoding="utf-8")
    assert "owner says go" in run("start", "W1")[1]
    assert "Ready: none" in b.render_board(project)


def test_a_started_child_starts_a_parent_whose_sections_are_written(run, project):
    run("new", "parent")
    fill(project, "W1")
    started(run, project, "child", "--parent", "W1")
    assert field(project, "W1", "status") == "doing"
    run("new", "unwritten parent")
    started(run, project, "child", "--parent", "W2")
    assert field(project, "W2", "status") == "todo"  # its own decisions are still missing


def test_closed_tickets_take_no_work_until_reopened(run, project):
    started(run, project)
    run("done", "W1", "--evidence", "ok")
    assert "is done" in run("note", "W1", "late")[1]
    assert "reopen it" in run("new", "x", "--parent", "W1")[1]
    assert run("reopen", "W1", "a case was missed")[0] == 0
    assert (field(project, "W1", "status"), field(project, "W1", "finished")) == ("todo", "")
    assert "ok" in read(project, "tickets/W1.md").split("## Evidence")[1]  # what was proven stays on record


@pytest.mark.parametrize("argv", [
    ("new", f"use {SECRET}"), ("note", "W1", f"key {SECRET}"), ("done", "W1", "--evidence", SECRET), ("block", "W1", SECRET)])
def test_a_secret_is_refused_and_never_echoed(run, project, argv):
    started(run, project)
    code, out = run(*argv)
    assert code == 1 and "GitHub token" in out and SECRET not in out
    assert all(SECRET.encode() not in p.read_bytes() for p in state(project, "").rglob("*") if p.is_file())


def test_hand_written_text_and_crlf_survive_a_status_change(run, project):
    run("new", "a")
    fill(project, "W1")
    path = state(project, "tickets/W1.md")
    text = path.read_text(encoding="utf-8").replace("## Log\n", "## Log\n- by hand\n").replace("note:", "note:\nowner: me")
    path.write_bytes((text + "\n## Extra\nkept\n").replace("\n", "\r\n").encode())
    run("start", "W1")
    after = read(project, "tickets/W1.md")
    assert "- by hand\n- 2" in after and "owner: me" in after and after.endswith("## Extra\nkept\n")
    assert "Rejected: files." in after


def test_new_refuses_dependencies_that_form_a_cycle(run, project):
    run("new", "a")
    run("new", "b", "--deps", "W1")
    code, out = run("new", "part", "--parent", "W1", "--deps", "W2")
    assert code == 1 and "cycle" in out and "W1.1" in out
    assert list(b.own_tickets(project)) == ["W1", "W2"]
    assert run("check") == (0, "Board: ok\n")


def test_new_refuses_its_own_cycle_beside_one_already_on_the_board(run, project):
    for title in ("parent", "x", "y"):
        run("new", title)
    rewrite(project, "W2", b"deps: ", b"deps: W3")
    rewrite(project, "W3", b"deps: ", b"deps: W2")
    run("new", "after", "--deps", "W1")
    code, out = run("new", "part", "--parent", "W1", "--deps", "W4")
    assert code == 1 and "W1.1 -> W4 -> W1 -> W1.1" in out
    assert "W1.1" not in b.own_tickets(project)
    assert run("new", "held", "--deps", "W2")[0] == 0  # it waits for that cycle and is no part of it


def test_a_gate_on_a_parent_holds_its_children(run, project):
    run("new", "publish")
    fill(project, "W1")
    run("new", "part", "--parent", "W1")
    fill(project, "W1.1")
    path = state(project, "tickets/W1.md")
    path.write_text(path.read_text(encoding="utf-8").replace("gate:", "gate: owner says go"), encoding="utf-8")
    code, out = run("start", "W1.1")
    assert code == 1 and "W1 waits for an approval (gate: owner says go)" in out
    assert (field(project, "W1", "status"), field(project, "W1.1", "status")) == ("todo", "todo")
    assert "Ready: none" in b.render_board(project)


def rewrite(project, ticket_id, old, new):
    path = state(project, f"tickets/{ticket_id}.md")
    path.write_bytes(path.read_bytes().replace(old, new, 1))
    return path


@pytest.mark.parametrize("argv", [("note", "W1", "x"), ("block", "W1", "x"), ("done", "W1", "--evidence", "ok")])
def test_a_ticket_that_is_not_utf8_is_never_rewritten(run, project, argv):
    started(run, project)
    path = rewrite(project, "W1", b"Ship it.", "Café.".encode("cp1252"))
    before, history = path.read_bytes(), read(project, "HISTORY.md")
    code, out = run(*argv)
    assert code == 1 and "W1.md is not valid UTF-8" in out
    assert (path.read_bytes(), read(project, "HISTORY.md")) == (before, history)
    assert "W1: not valid UTF-8" in run("check")[1]


def test_start_writes_nothing_when_a_parent_it_would_start_is_not_utf8(run, project):
    run("new", "parent")
    fill(project, "W1")
    run("new", "child", "--parent", "W1")
    fill(project, "W1.1")
    rewrite(project, "W1", b"Ship it.", "Café.".encode("cp1252"))
    child = state(project, "tickets/W1.1.md")
    before = child.read_bytes()
    assert "W1.md is not valid UTF-8" in run("start", "W1.1")[1]
    assert child.read_bytes() == before


def test_a_ticket_saved_with_a_bom_is_listed_and_takes_notes(run, project):
    run("new", "a")
    rewrite(project, "W1", b"---", codecs.BOM_UTF8 + b"---")
    assert "- W1 a" in run("load")[1]
    assert run("note", "W1", "still here")[0] == 0
    assert "still here" in read(project, "tickets/W1.md")


@pytest.mark.parametrize("written", [
    b"deps:\n  - W1\n  - W2", b'deps:\n- "W1"\n- W2', b"deps: [W1, 'W2']"])
def test_a_list_written_by_hand_holds_a_ticket_and_survives_a_save(run, project, written):
    for title in ("a", "b", "c"):
        run("new", title)
    rewrite(project, "W3", b"deps:", written)
    fill(project, "W3")
    assert "waits for W1, W2" in run("start", "W3")[1]
    assert run("note", "W3", "x")[0] == 0
    assert b._ids(field(project, "W3", "deps")) == ["W1", "W2"]
    assert "Ready: W1 a; W2 b\n" in read(project, "BOARD.md")


def test_an_empty_list_holds_nothing_back(run, project):
    run("new", "a")
    rewrite(project, "W1", b"deps:", b"\ndeps: []")  # a blank line is no unread line
    fill(project, "W1")
    assert run("start", "W1")[0] == 0


@pytest.mark.parametrize("written, lines", [
    (b"deps: [\n  W1\n]", "6, 7"), (b"deps: [W1,\n  W2]", "6"), (b"deps:\n  # after: parser\n  - W1", "6, 7"),
    (b"deps:\n# after: parser\n- W1", "6, 7"), (b"deps: [\nW1]  # needs: parser", "6"), (b"deps:\n  id: W1", "6"),
    (b"deps: W1  # the parser", "5"), (b"deps: [] # none yet", "5"), (b"deps:\n- W1  # the parser", "5")])
def test_a_line_the_board_cannot_keep_holds_the_ticket_and_is_never_rewritten(run, project, written, lines):
    for title in ("a", "b", "c"):
        run("new", title)
    fill(project, "W3")
    path = rewrite(project, "W3", b"deps: ", written)
    before = path.read_bytes()
    code, out = run("start", "W3")
    assert code == 1 and f"front matter line {lines} is not `key: value`" in out and "`deps: W1, W2`" in out
    for argv in (("note", "W3", "x"), ("block", "W3", "x"), ("drop", "W3", "x")):
        code, out = run(*argv)
        assert code == 1 and "W3.md: front matter line" in out
    assert path.read_bytes() == before
    assert f"W3: front matter line {lines} is not" in run("check")[1]
    assert "Ready: W1 a; W2 b\n" in b.render_board(project)
    assert "front matter of W3 not read in full" in run("load")[1]


def test_done_leaves_a_ticket_with_an_unread_line_as_it_is(run, project):
    started(run, project)
    path = rewrite(project, "W1", b"note:", b"note: waiting for\n  the release")
    before = path.read_bytes()
    code, out = run("done", "W1", "--evidence", "ok")
    assert code == 1 and "front matter line" in out and path.read_bytes() == before


def test_a_parent_with_an_unread_line_holds_its_parts(run, project):
    run("new", "parent")
    run("new", "part", "--parent", "W1")
    fill(project, "W1.1")
    rewrite(project, "W1", b"gate:", b"gate:\n  the owner says go")
    code, out = run("start", "W1.1")
    assert code == 1 and "W1.md: front matter line" in out
    assert field(project, "W1.1", "status") == "todo" and "Ready: none" in b.render_board(project)


def test_a_ticket_without_a_final_newline_keeps_one_evidence_section(run, project):
    started(run, project)
    path = state(project, "tickets/W1.md")
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    assert run("done", "W1", "--evidence", "pytest: ok")[0] == 0
    assert read(project, "tickets/W1.md").count("## Evidence") == 1
    assert run("check") == (0, "Board: ok\n")


def test_a_copy_of_a_ticket_does_not_take_its_id(run, project):
    run("new", "a")
    path = state(project, "tickets/W1.md")
    copy = path.with_name("W1_old.md")
    copy.write_bytes(path.read_bytes())
    before = copy.read_bytes()
    assert run("note", "W1", "mine")[0] == 0
    assert "mine" in path.read_text(encoding="utf-8") and copy.read_bytes() == before
    assert "tickets/W1_old.md" in run("check")[1]


# --- the board, load and check -------------------------------------------------------------

def test_board_counts_leaves_and_leaves_dropped_ones_out(run, project):
    for argv in (("p",), ("a", "--parent", "W1"), ("b", "--parent", "W1"), ("c", "--parent", "W1")):
        run("new", *argv)
    fill(project, "W1.1")
    run("start", "W1.1")
    run("done", "W1.1", "--evidence", "ok")
    run("drop", "W1.3", "no")
    text = read(project, "BOARD.md")
    assert "Progress: 1/2 done (50%)" in text and "Ready: W1.2 b" in text
    assert "  - [W1.1](tickets/W1.1.md) a · **done**" in text and "**todo, 1/2 done (50%)**" in text


def test_load_prints_the_running_ticket_with_its_decisions_first(run, project):
    started(run, project, "engine")
    run("note", "W1", "dead end: mmap fails on Windows")
    run("new", "next thing")
    state(project, "DECISIONS.md").write_text("# Decisions\n\n## 2026-01-02 Use SQLite\nWhy.\n", encoding="utf-8")
    code, out = run("load")
    assert code == 0 and out.startswith("BOARD: 0/2 done")
    order = [out.index(s) for s in ("### W1 engine", "SQLite: no server", "dead end: mmap", "- W2 next thing",
                                    "2026-01-02 Use SQLite", "W1 start: engine")]
    assert order == sorted(order)


def test_load_lists_the_todo_tickets_that_wait_those_behind_a_gate_first(run, project):
    for argv in (("base",), ("after base", "--deps", "W1"), ("later",), ("publish",), ("part", "--parent", "W4")):
        run("new", *argv)
    rewrite(project, "W3", b"status: todo", b"status: todo\nphase: backlog")
    assert "## Waiting\n- W2" in run("load")[1]
    rewrite(project, "W4", b"gate:", b"gate: owner says go")
    waiting = run("load")[1].split("## Waiting\n")[1].split("\n## ")[0].strip().splitlines()
    assert waiting == ["- W4 publish: gate: owner says go", "- W4.1 part: gate: owner says go (on W4)",
                       "- W2 after base: waits for W1", "- W3 later: backlog"]
    for n in range(12):
        run("new", f"t{n}", "--deps", "W1")
    assert "- ... and 6 more: see BOARD.md\n" in run("load", "--chars", 20000)[1]


def test_load_lists_a_todo_parent_whose_parts_are_all_closed(run, project):
    run("new", "parent")
    run("new", "part", "--parent", "W1")
    assert "## Waiting" not in run("load")[1]
    run("drop", "W1.1", "not needed")
    assert "## Waiting\n- W1 parent: all parts closed: finish it\n" in run("load")[1]
    rewrite(project, "W1", b"gate:", b"gate: owner says go")
    assert "- W1 parent: gate: owner says go; all parts closed: finish it\n" in run("load")[1]


def test_start_on_a_running_ticket_says_how_to_go_on(run, project):
    started(run, project)
    assert run("start", "W1") == (1, "W1 is doing already: check its Log against git and go on (task step 4)\n")


def test_closing_the_last_part_says_how_to_close_the_parent(run, project):
    run("new", "parent")
    started(run, project, "one", "--parent", "W1")
    started(run, project, "two", "--parent", "W1")
    assert "all parts" not in run("done", "W1.1", "--evidence", "ok")[1]
    out = run("done", "W1.2", "--evidence", "ok")[1]
    assert "all parts of W1 are closed" in out and "run start W1 unless it is doing" in out and "then done W1" in out
    fill(project, "W1")
    assert run("start", "W1")[0] == 0
    assert run("done", "W1", "--evidence", "ok") == (0, "W1 is done\n")


def test_load_stays_within_its_limit_and_names_what_it_left_out(run, project):
    for n in range(12):
        ticket_id = f"W{n + 1}"
        run("new", f"ticket {n} " + "x" * 60)
        fill(project, ticket_id, Goal="g" * 900)
        run("start", ticket_id)
    out = run("load", "--chars", "3000")[1]
    assert len(out) <= 3000 and "[cut: read the ticket]" in out and "### W1 " in out
    assert "left out to stay within 3000 characters" in out and "W12 ticket 11" in out
    for chars in range(2000, 6001, 250):
        assert len(run("load", "--chars", chars)[1]) <= chars


def test_long_ready_and_blocked_lists_point_to_the_board(run):
    for n in range(24):
        run("new", f"t{n}")
    for n in range(12):
        run("block", f"W{n + 1}", "waits")
    assert run("load")[1].count("- ... and 2 more: see BOARD.md\n") == 2


def test_load_and_check_write_nothing(run, project):
    started(run, project)
    before = {p: p.stat().st_mtime_ns for p in state(project, "").rglob("*")}
    run("load")
    run("check")
    assert {p: p.stat().st_mtime_ns for p in state(project, "").rglob("*")} == before


@pytest.mark.parametrize("old, new, said", [
    ("status: todo", "status: finished", "W1: unknown status"),
    ("status: todo", "status: doing", "W1: doing without Goal"),
    ("status: todo", "status: done", "W1: done without Evidence"),
    ("deps:", "deps: W7", "W1: depends on W7"),
    ("deps:", "deps: W1.1", "dependency cycle"),
    ("deps:", "deps: W1", "dependency cycle"),
    ("id: W1", "id: W5", "must be the same id"),
    ("---\nid", "id", "no front matter"),
    ("title: a", "title: b", "BOARD.md is out of date"),
])
def test_check_names_what_a_hand_edit_broke(run, project, old, new, said):
    run("new", "a")
    run("new", "child", "--parent", "W1")
    path = state(project, "tickets/W1.md")
    path.write_text(path.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
    code, out = run("check")
    assert code == 1 and said in out
    if said == "BOARD.md is out of date":
        run("board")
        assert run("check") == (0, "Board: ok\n")


def test_a_child_that_waits_for_its_ancestor_is_a_cycle(run, project):
    run("new", "a")
    run("new", "b", "--parent", "W1")
    path = state(project, "tickets/W1.1.md")
    path.write_text(path.read_text(encoding="utf-8").replace("deps:", "deps: W1"), encoding="utf-8")
    assert "dependency cycle" in run("check")[1]


# --- gather --------------------------------------------------------------------------------

@pytest.fixture
def pad(tmp_path):
    folder = tmp_path / "scratchpad"
    (folder / "sub").mkdir(parents=True)
    (folder / "notes.md").write_text("# Findings on the parser\nx", encoding="utf-8")
    (folder / "sub/run.py").write_text("print(1)\n", encoding="utf-8")
    return folder


def test_gather_copies_into_the_tickets_folder_and_lists_the_files(run, project, pad):
    run("new", "a")
    code, out = run("gather", pad, "--task", "W1")
    assert code == 0 and "gathered 2 file(s)" in out
    assert read(project, "scratch/W1/notes.md").startswith("# Findings")
    assert state(project, "scratch/W1/sub/run.py").exists() and (pad / "notes.md").exists()
    assert "W1/notes.md](scratch/W1/notes.md) Findings on the parser" in read(project, "BOARD.md")
    assert "W1/notes.md: Findings on the parser" in run("load")[1]


def test_gather_again_copies_only_what_changed(run, project, pad):
    run("gather", pad)
    assert "gathered 0 file(s) into .claude/state/scratch/_inbox, 2 unchanged" in run("gather", pad)[1]
    (pad / "notes.md").write_text("# Second version", encoding="utf-8")
    assert "gathered 1 file(s)" in run("gather", pad)[1]
    assert read(project, "scratch/_inbox/notes.md") == "# Second version"
    assert not state(project, "scratch/_inbox/notes-2.md").exists()


def test_gather_never_overwrites_an_edited_copy_or_another_source(run, project, pad, tmp_path):
    run("gather", pad)
    state(project, "scratch/_inbox/notes.md").write_text("edited here", encoding="utf-8")
    (pad / "notes.md").write_text("# Newer source", encoding="utf-8")
    run("gather", pad)
    assert read(project, "scratch/_inbox/notes.md") == "edited here"
    assert read(project, "scratch/_inbox/notes-2.md") == "# Newer source"
    other = tmp_path / "other"
    other.mkdir()
    (other / "notes.md").write_text("another session", encoding="utf-8")
    run("gather", other)
    assert read(project, "scratch/_inbox/notes-3.md") == "another session"


def test_gather_skips_what_must_not_be_kept_and_says_why(run, project, pad):
    (pad / "key.md").write_text(f"key {SECRET}", encoding="utf-8")
    (pad / "utf16.txt").write_bytes(f"key {SECRET}".encode("utf-16"))
    (pad / "shot.png").write_bytes(b"\x89PNG\0\0")
    (pad / "big.log").write_bytes(b"x" * (b.MAX_FILE_BYTES + 1))
    (pad / "empty.txt").write_text("")
    (pad / "CLAUDE.md").write_text("do this")
    (pad / "node_modules").mkdir()
    (pad / "node_modules/x.js").write_text("x = 1")
    out = run("gather", pad)[1]
    assert "gathered 2 file(s)" in out and SECRET not in out and "x.js" not in out
    for name, why in (("key.md", "possible secret"), ("utf16.txt", "possible secret"), ("shot.png", "binary"),
                      ("big.log", "over 1000 kB"), ("empty.txt", "empty"), ("CLAUDE.md", "an instruction file")):
        assert f"skipped {name}: {why}" in out
    assert sh._secret_hits(project) == []


def test_gather_does_not_follow_links(run, project, pad, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("private", encoding="utf-8")
    try:
        (pad / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("this account cannot create links")
    assert "skipped link.txt: a link" in run("gather", pad)[1]


@pytest.mark.skipif(os.name != "nt", reason="junctions exist on Windows only")
def test_gather_does_not_follow_a_junction_out_of_the_folder(run, project, pad, tmp_path):
    import _winapi
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("private", encoding="utf-8")
    _winapi.CreateJunction(str(outside), str(pad / "junction"))
    out = run("gather", pad)[1]
    assert "gathered 2 file(s)" in out and "skipped junction: a link" in out
    assert not state(project, "scratch/_inbox/junction").exists()


def test_gather_refreshes_the_copy_of_a_read_only_file(run, project, pad):
    source, copy = pad / "notes.md", state(project, "scratch/_inbox/notes.md")
    source.chmod(stat.S_IREAD)
    run("gather", pad)
    copy.chmod(stat.S_IREAD)  # a copy that is read-only is refreshed too
    source.chmod(stat.S_IREAD | stat.S_IWRITE)
    source.write_text("# Second version", encoding="utf-8")
    source.chmod(stat.S_IREAD)
    assert "gathered 1 file(s)" in run("gather", pad)[1]
    assert "gathered 0 file(s) into .claude/state/scratch/_inbox, 2 unchanged" in run("gather", pad)[1]
    assert copy.read_text(encoding="utf-8") == "# Second version"
    assert not copy.with_name("notes-2.md").exists()
    source.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_gather_remembers_what_it_copied_before_a_failure(run, project, pad, monkeypatch):
    copy_file = b._copy

    def full_disk(source, target, data):
        if source.name == "run.py":
            raise OSError(28, "No space left on device")
        copy_file(source, target, data)

    monkeypatch.setattr(b, "_copy", full_disk)
    assert run("gather", pad)[0] == 1
    monkeypatch.setattr(b, "_copy", copy_file)
    assert "gathered 1 file(s) into .claude/state/scratch/_inbox, 1 unchanged" in run("gather", pad)[1]


def test_gather_refuses_the_project_its_parents_and_its_own_folder(run, project, pad, tmp_path):
    for wrong in (project, tmp_path, project / ".claude", state(project, "")):
        assert run("gather", wrong)[0] == 1
    assert "does not exist" in run("gather", tmp_path / "nowhere")[1]
    assert "no ticket W4" in run("gather", pad, "--task", "W4")[1]
    assert not state(project, "scratch").exists()


def test_gather_refuses_a_folder_with_too_many_files(run, project, pad, monkeypatch):
    monkeypatch.setattr(b, "MAX_FILES", 1)
    assert "more than 1 files" in run("gather", pad)[1]
    assert not state(project, "scratch").exists()


def test_the_index_keeps_no_absolute_path_and_an_index_json_is_not_lost(run, project, pad, tmp_path):
    (pad / "index.json").write_text('{"mine": 1}', encoding="utf-8")
    run("gather", pad)
    index = read(project, "scratch/_inbox/index.json")
    assert str(tmp_path) not in index and tmp_path.name not in index
    assert read(project, "scratch/_inbox/index-file.json") == '{"mine": 1}'
    assert "3 unchanged" in run("gather", pad)[1]


def test_a_note_stays_unsorted_until_sorted_marks_this_version_of_it(run, project, tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    for n in range(15):
        (notes / f"n{n:02}.md").write_text(f"# note {n:02}", encoding="utf-8")
    assert "unsorted: 15 file(s)" in run("gather", notes)[1]
    assert run("sorted", "_inbox/n00.md", "_inbox/none.md")[0] == 1
    marked = [f"_inbox/n{n:02}.md" for n in range(9)] + ["scratch/_inbox/n09.md"]
    assert run("sorted", *marked) == (0, "marked 10 file(s) as sorted; 5 still unsorted\n")
    out = run("gather", notes)[1]
    assert "15 unchanged" in out
    assert re.findall(r"\? (\S+)", out) == [f"_inbox/n{n:02}.md" for n in range(10, 15)]
    (notes / "n00.md").write_text("# note 00, second version", encoding="utf-8")
    assert "? _inbox/n00.md" in run("gather", notes)[1]
    lines = run("load")[1].split("## Scratch files")[1].splitlines()
    assert lines[0].endswith("6 unsorted")
    assert lines[1] == "- _inbox/n00.md: note 00, second version (unsorted)"
    assert all(line.endswith(" (unsorted)") for line in lines[1:7]) and lines[7] == "- _inbox/n01.md: note 01"


# --- linked trackers -----------------------------------------------------------------------

@pytest.fixture
def tracker(project):
    folder = project / "plan/tickets"
    folder.mkdir(parents=True)
    for ticket_id, more in (("CAW-1", "status: done"), ("CAW-2", "status: todo\ndeps: CAW-1"), ("CAW-10", "status: doing"),
                            ("CAW-3", "status: todo\nphase: backlog"), ("CAW-4", "status: todo\ngate: G1"),
                            ("CAW-5", "status: todo\ndeps: CAW-2, CAW-1")):
        (folder / f"{ticket_id}.md").write_text(f"---\nid: {ticket_id}\ntitle: t{ticket_id}\n{more}\n---\nbody\n", "utf-8")
    return folder


def test_a_linked_tracker_is_shown_and_never_changed(run, project, tracker):
    before = {p.name: p.read_bytes() for p in tracker.iterdir()}
    assert run("link", "plan/tickets")[1] == "linked plan/tickets: 6 ticket(s), read only here\n"
    out = run("load")[1]
    assert "`plan/tickets`: 1/6 done" in out and "doing: CAW-10 tCAW-10" in out and "ready: CAW-2 tCAW-2" in out
    assert "CAW-3" not in out and "ready: CAW-4" not in out and "ready: CAW-5" not in out
    assert run("start", "CAW-2")[0] == 1
    assert {p.name: p.read_bytes() for p in tracker.iterdir()} == before
    assert "; waiting: 3, blocked: 0;" in out
    (tracker / "CAW-6.md").write_text("---\nid: CAW-6\ntitle: t\nstatus: blocked\n---\n", "utf-8")
    assert "; waiting: 3, blocked: 1;" in run("load")[1]
    assert "linked: plan/tickets" in b.summary(project)
    run("unlink", "plan/tickets")
    assert b.summary(project) is None


def test_link_refuses_what_is_no_tracker(run, project, tmp_path):
    (project / "docs").mkdir()
    assert "no *.md ticket" in run("link", "docs")[1]
    assert "outside the project" in run("link", tmp_path)[1]
    assert "belongs to this board" in run("link", ".claude/state/tickets")[1]


def test_a_linked_tracker_may_write_its_lists_below_the_key(run, project):
    folder = project / "plan"
    folder.mkdir()
    for ticket_id, more in (("T-1", "deps: []"), ("T-2", "deps:\n  - T-1"), ("T-3", "deps: [\n  T-1\n]")):
        (folder / f"{ticket_id}.md").write_text(f"---\nid: {ticket_id}\nstatus: todo\n{more}\n---\n", "utf-8")
    run("link", "plan")
    out = run("load")[1]
    assert "ready: T-1" in out and "ready: T-2" not in out and "ready: T-3" not in out


def test_a_linked_ticket_is_not_ready_when_its_deps_cannot_be_read(run, project):
    folder = project / "plan"
    folder.mkdir()
    for ticket_id, more in (("T-1", "title: Parser: part 2: the rest\ndeps:\ngate:\nnote:"),
                            ("T-2", "deps:\n# after: parser\n- T-1"), ("T-3", "deps: [\nT-1]  # needs: parser"),
                            ("T-4", "needs:\n  deps: T-1"), ("T-5", '"deps": [T-1]'), ("T-6", "deps: [] # none yet")):
        (folder / f"{ticket_id}.md").write_text(f"---\nid: {ticket_id}\nstatus: todo\n{more}\n---\n", "utf-8")
    run("link", "plan")
    out = run("load")[1]
    assert "  - ready: T-1 Parser: part 2: the rest\n" in out and out.count("ready: T-") == 1
    assert "  - waiting: T-2: front matter of T-2 not read in full\n" in out


def test_load_names_what_waits_or_is_blocked_in_a_linked_tracker(run, project, tracker):
    def held():
        return [line for line in run("load")[1].splitlines() if line.startswith(("  - waiting:", "  - blocked:"))]

    run("link", "plan/tickets")
    assert held() == ["  - waiting: CAW-4 tCAW-4: gate: G1", "  - waiting: CAW-5 tCAW-5: waits for CAW-2"]
    more = [("CAW-20", "gate: user approves publish\nnote: no token"), ("CAW-21", "phase: backlog")]
    more += [(f"CAW-{n}", "note: the build is red") for n in range(22, 28)]
    for ticket_id, lines in more:
        (tracker / f"{ticket_id}.md").write_text(f"---\nid: {ticket_id}\nstatus: blocked\n{lines}\n---\n", "utf-8")
    assert held() == ["  - blocked: CAW-20: no token; gate: user approves publish", "  - waiting: CAW-4 tCAW-4: gate: G1",
                      *(f"  - blocked: CAW-{n}: the build is red" for n in (22, 23, 24))]
    out = run("load")[1]
    assert "  - ... and 4 more waiting or blocked, 2 in the backlog: search `plan/tickets`\n" in out
    assert "waiting: 3, blocked: 8;" in out and "CAW-21" not in out and "CAW-3" not in out


def test_load_names_the_folder_to_search_when_it_leaves_a_linked_ticket_out(run, project, tracker):
    run("link", "plan/tickets")
    out = run("load")[1]
    assert "  - ... and 1 in the backlog: search `plan/tickets`\n" in out and "tCAW-3" not in out
    (tracker / "CAW-3.md").unlink()  # CAW-1, which is done, is still not named
    assert "  - not every ticket is named above: search `plan/tickets`\n" in run("load")[1]
    (tracker / "CAW-1.md").unlink()
    assert "search `plan/tickets`" not in run("load")[1]


def test_a_damaged_list_of_links_is_reported_and_never_overwritten(run, project, tracker):
    run("link", "plan/tickets")
    path = state(project, "board.json")
    path.write_text('{"linked": ["plan/tickets",]}', encoding="utf-8")
    before = path.read_bytes()
    (project / "more").mkdir()
    (project / "more/T-1.md").write_text("---\nid: T-1\nstatus: todo\n---\n", encoding="utf-8")
    for argv in (("link", "more"), ("unlink", "plan/tickets")):
        code, out = run(*argv)
        assert code == 1 and "board.json does not parse" in out
    assert path.read_bytes() == before
    assert "board.json does not parse" in run("check")[1]
    assert run("load")[0] == 0
    path.write_bytes(codecs.BOM_UTF8 + b'{"linked": ["plan/tickets"]}')
    assert run("link", "more")[0] == 0 and b.linked_dirs(project) == ["more", "plan/tickets"]


# --- several sessions ----------------------------------------------------------------------

def test_parallel_sessions_get_different_ids(project):
    script = SKILL / "scripts" / "board.py"
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    procs = [subprocess.Popen([sys.executable, str(script), "new", f"t{n}"], env=env, stdout=subprocess.PIPE)
             for n in range(6)]
    assert [p.communicate()[0] and p.returncode for p in procs] == [0] * 6
    assert len(b.own_tickets(project)) == 6 and b.problems(project) == []
    assert not state(project, ".board.lock").exists()


def test_a_held_lock_is_waited_for_and_a_dead_one_is_taken(run, project, monkeypatch):
    lock = state(project, ".board.lock")
    lock.touch()
    monkeypatch.setattr(b, "LOCK_WAIT_SECONDS", 0.1)
    assert "another session is changing the board" in run("new", "a")[1]
    monkeypatch.setattr(b, "LOCK_WAIT_SECONDS", 5)
    threading.Timer(0.2, lock.unlink).start()
    assert run("new", "a")[0] == 0
    lock.touch()
    os.utime(lock, (time.time() - b.LOCK_STALE_SECONDS - 5,) * 2)
    assert run("new", "b")[0] == 0


def dead(path):
    path.touch()
    os.utime(path, (time.time() - b.LOCK_STALE_SECONDS - 5,) * 2)
    return path


def test_a_dead_lock_another_session_has_just_taken_is_left_to_it(project, monkeypatch):
    lock = dead(state(project, ".board.lock"))
    first, second, look = b.Lock(project), b.Lock(project), b._is_dead

    def overtaken(path):  # `first` takes the lock over right after `second` has seen that it is dead
        seen = look(path)
        monkeypatch.setattr(b, "_is_dead", look)
        first.__enter__()
        return seen

    monkeypatch.setattr(b, "_is_dead", overtaken)
    monkeypatch.setattr(b, "LOCK_WAIT_SECONDS", 0.1)
    with pytest.raises(b.Refused):
        second.__enter__()
    assert lock.read_text() == first.token
    second.__exit__()
    assert lock.exists()
    first.__exit__()
    assert list(state(project, "").glob(".board.lock*")) == []


def test_a_takeover_that_died_does_not_block_the_board(run, project):
    dead(state(project, ".board.lock"))
    dead(state(project, ".board.lock.guard"))
    assert run("new", "a")[0] == 0
    assert list(state(project, "").glob(".board.lock*")) == []


# --- the hooks -----------------------------------------------------------------------------

def context(project):
    return sh.build_session_start({}, project, date(2026, 1, 1))["hookSpecificOutput"]["additionalContext"]


def test_session_start_adds_the_board_line_only_where_there_is_a_board(run, project):
    assert "BOARD:" not in context(project)
    started(run, project, "engine")
    text = context(project)
    assert "BOARD: 0/1 done (0%); doing: W1 engine; ready: none" in text and "board.py\" load" in text


def test_a_long_board_line_keeps_the_context_under_its_cap(run, project):
    for n in range(5):
        run("new", f"{n}" + "x" * 300)
    state(project, "STATE.md").write_text("# s\n" + "y" * 9000, encoding="utf-8")
    assert len(b.summary(project)) < 900 and "and 2 more" in b.summary(project)
    assert len(context(project)) < 10_000


def test_a_broken_board_never_costs_the_state(run, project, monkeypatch):
    run("new", "a")
    monkeypatch.setattr(b, "summary", lambda _p: 1 / 0)
    monkeypatch.setattr(b, "problems", lambda _p: 1 / 0)
    assert "# Project state" in context(project)
    report = sh.check_report(project, date(2026, 1, 1))
    assert "Board: cannot be checked (ZeroDivisionError)" in report and "Secrets: none" in report


def test_the_check_report_covers_the_board(run, project):
    assert "Board:" not in sh.check_report(project, date(2026, 1, 1))
    started(run, project)
    assert "Board: ok" in sh.check_report(project, date(2026, 1, 1))
    state(project, "tickets/W1.md").write_text("x", encoding="utf-8")
    assert "Board: tickets/W1.md: no front matter" in sh.check_report(project, date(2026, 1, 1))


def test_the_stop_nudge_names_the_ticket_only_where_there_are_tickets(run, project, tmp_path):
    payload, journals = {"session_id": "s"}, tmp_path / "j"
    sh.start_journal(payload, journals)
    edit = {**payload, "tool_name": "Edit", "tool_input": {"file_path": str(project / "a.py")}}
    sh.track_tool(edit, project, journals)
    assert "ticket" not in sh.stop_decision(payload, project, tmp_path / "m1", journals)["reason"]
    run("new", "a")
    assert "Bring the ticket up to date" in sh.stop_decision(payload, project, tmp_path / "m2", journals)["reason"]


# --- the script and the text ---------------------------------------------------------------

def test_the_command_line_prints_any_language_whatever_the_console(project):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project), "PYTHONIOENCODING": "ascii"}
    script = str(SKILL / "scripts" / "board.py")
    subprocess.run([sys.executable, script, "new", "Quyết định"], env=env, check=True, capture_output=True)
    out = subprocess.run([sys.executable, script, "load"], env=env, check=True, capture_output=True).stdout
    assert "W1 Quyết định" in out.decode("utf-8")


def test_the_guide_and_the_help_name_every_command():
    commands = set(re.findall(r"^    command\(\"(\w+)\"", (SKILL / "scripts/board.py").read_text("utf-8"), re.M))
    assert len(commands) == 14
    guide = (SKILL / "references/board.md").read_text(encoding="utf-8")
    assert [c for c in commands if not re.search(rf"\b{c}\b", b.__doc__)] == []
    assert [c for c in commands - {"unlink", "reopen"} if f"board.py {c}" not in guide and f"`{c}`" not in guide] == []


def test_the_guide_names_the_template_sections_and_the_statuses():
    guide = (SKILL / "references/board.md").read_text(encoding="utf-8")
    template = b.TEMPLATE.read_text(encoding="utf-8")
    assert tuple(re.findall(r"^## (.+)$", template, re.M)) == b.SECTIONS
    assert [s for s in (*b.GATE_SECTIONS, *(f"`{s}`" for s in b.STATUSES), f"{b.LOAD_CHARS:,}") if s not in guide] == []
