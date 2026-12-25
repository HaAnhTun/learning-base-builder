"""Tests for the project-state installer (.claude/skills/project-state/scripts/install.py)."""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("state_install", SKILL / "scripts" / "install.py")
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)

HOOK_REL = Path(".claude/skills/project-state/scripts/state_hook.py")


@pytest.fixture
def project(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / HOOK_REL).parent.mkdir(parents=True)  # the skill copy the project hooks need
    (tmp_path / HOOK_REL).write_text("# hook", encoding="utf-8")
    return tmp_path


def settings(project):
    return json.loads((project / ".claude" / "settings.json").read_text(encoding="utf-8"))


def ours(entries):
    return [e for e in entries if any("state_hook.py" in " ".join(h.get("args", [])) for h in e["hooks"])]


def test_creates_state_files_from_templates(project):
    inst.install(project, skill_dir=SKILL)
    state = (project / ".claude/state/STATE.md").read_text(encoding="utf-8")
    assert "## Goal & scope" in state and "## Next" in state
    assert "updated: " in state and "<today>" not in state
    assert (project / ".claude/state/DECISIONS.md").exists()


def test_existing_state_is_never_overwritten(project):
    (project / ".claude/state").mkdir(parents=True)
    (project / ".claude/state/STATE.md").write_text("mine", encoding="utf-8")
    inst.install(project, skill_dir=SKILL)
    assert (project / ".claude/state/STATE.md").read_text(encoding="utf-8") == "mine"


def test_registers_all_five_hook_events_in_exec_form(project):
    inst.install(project, skill_dir=SKILL)
    hooks = settings(project)["hooks"]
    assert set(hooks) == {"SessionStart", "Stop", "PreCompact", "PreToolUse", "PostToolUse"}
    start = ours(hooks["SessionStart"])[0]
    assert start["matcher"] == "startup|resume|clear|compact"
    cmd = start["hooks"][0]
    assert cmd["type"] == "command" and cmd["command"] == "python"
    assert cmd["args"][0].startswith("${CLAUDE_PROJECT_DIR}/.claude/skills/project-state/scripts/")
    assert cmd["args"][1] == "session-start"


def test_install_is_idempotent(project):
    inst.install(project, skill_dir=SKILL)
    inst.install(project, skill_dir=SKILL)
    hooks = settings(project)["hooks"]
    assert all(len(ours(hooks[event])) == 1 for event in ("SessionStart", "Stop", "PreCompact"))
    claude_md = (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert claude_md.count("project-state:begin") == 1


def test_merge_keeps_foreign_settings_and_hooks(project):
    existing = {"permissions": {"allow": ["Bash(ls)"]},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo", "args": ["hi"]}]}]}}
    (project / ".claude/settings.json").write_text(json.dumps(existing), encoding="utf-8")
    inst.install(project, skill_dir=SKILL)
    merged = settings(project)
    assert merged["permissions"] == existing["permissions"]
    assert any(h["command"] == "echo" for e in merged["hooks"]["Stop"] for h in e["hooks"])
    assert len(ours(merged["hooks"]["Stop"])) == 1


def test_claude_md_block_is_appended_without_touching_existing_text(project):
    (project / "CLAUDE.md").write_text("# Mine\n\nKeep me.\n", encoding="utf-8")
    inst.install(project, skill_dir=SKILL)
    text = (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert text.startswith("# Mine\n\nKeep me.\n")
    assert ".claude/state/STATE.md" in text
    for name in ("context-discipline", "prompt-craft", "agent-orchestration"):
        assert name not in text  # user-invoked reference skills are not advertised in CLAUDE.md


def test_claude_md_block_is_replaced_in_place_on_reinstall(project):
    (project / "CLAUDE.md").write_text("# Mine\n", encoding="utf-8")
    inst.install(project, skill_dir=SKILL)
    path = project / "CLAUDE.md"
    phrase = "Rewrite its blocks"  # wording the shipped block really contains
    block = (SKILL / "assets" / "CLAUDE-block.md").read_text(encoding="utf-8")
    assert phrase in block and phrase in path.read_text(encoding="utf-8")
    path.write_text(path.read_text(encoding="utf-8").replace(phrase, "OLD WORDING")
                    + "\n## After\nkeep\n", encoding="utf-8")
    assert "OLD WORDING" in path.read_text(encoding="utf-8")  # the edit took effect before the re-install
    inst.install(project, skill_dir=SKILL)
    text = path.read_text(encoding="utf-8")
    assert "OLD WORDING" not in text and phrase in text and text.count("project-state:begin") == 1
    assert text.rstrip().endswith("keep")


def test_claude_md_block_names_both_size_caps_the_hook_enforces():
    block = (SKILL / "assets" / "CLAUDE-block.md").read_text(encoding="utf-8")
    assert "80 lines and 8,000 characters" in block


def test_copies_of_the_update_rules_match_skill_md():
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    block, kiro = ((SKILL / "assets" / name).read_text(encoding="utf-8") for name in ("CLAUDE-block.md", "KIRO-update.md"))
    shared = ("a task finished", "a decision made", "a plan changed", "irreversible action", "80 lines", "8,000 characters")
    update_only = ("10 newest", "at most 7", "costly to reverse", "would surprise a newcomer", "chosen over real alternatives")
    for text, needles in ((skill, shared + update_only), (block, shared), (kiro, shared + update_only)):
        assert [n for n in needles if n not in text] == []


def test_both_update_procedures_hold_the_same_merge_and_gate_rules():
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    kiro = (SKILL / "assets" / "KIRO-update.md").read_text(encoding="utf-8")
    rules = ("never record work this session did not do", "whichever session wrote them",
             "The session that writes last merges", "every line you added or changed traces to a step 1 item",
             "Done as one `- ` line",
             "the first two rules of step 2 hold", "that file holds what was cut",
             "even below 10, until the file is under the caps", "git diff --cached --name-only",
             "to an existing DECISIONS.md or archive file with Edit after its last entry, never with Write or a "
             "rewrite; if the Edit fails, re-read and redo it, at most 3 times",
             "at most 3 times; then tell the user which lines were not written",
             "`id item -> file:line` or `id item -> left out: reason` (item: a few words)",
             "End by asking the user to name what is wrong or missing; correct that at once (step 2), but do not wait "
             "for an answer.",
             "its date in YYYY-MM-DD form", "Keep Next ordered, at most 7",
             "Of DECISIONS.md and the archive, re-read only the entries you added",
             "earlier DECISIONS.md entries are unchanged, except a secret (your edits show it)",
             "Done when every request and result since the last update was walked through and each item has an "
             "id, or the list says nothing to record")
    for text in (skill, kiro):
        assert [r for r in rules if r not in text] == []
    assert "fails when the lines it replaces have changed" in skill and "cksum" not in skill  # no compare with a copy
    assert "Kiro keeps no copy of what you overwrite" in kiro
    assert '`python "{install}" --kiro` from the project root' in kiro
    assert "Yes: run it and go on with this step. No: stop and give the user the step 1 list." in kiro


def test_init_is_done_only_when_the_whole_check_passes():
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    init = skill.split("\n## init")[1].split("\n## resume")[0]
    needles = ("`check` must also show no OVER, `Structure: ok` and `Secrets: none`: fix and rerun at most 3 times",
               "or as failing the step 3 gate; if nothing is, go to step 4",
               "Every source path written was opened or listed by a command in this run.")
    assert [n for n in needles if n not in init] == []


def test_the_board_guide_and_the_kiro_copy_hold_the_same_ticket_rules():
    guide = (SKILL / "references" / "board.md").read_text(encoding="utf-8")
    kiro = (SKILL / "assets" / "KIRO-update.md").read_text(encoding="utf-8")
    rules = ("look in the `load` output first. Use an existing or linked ticket that covers the work.",
             "When a tracker is linked, first search its folder for the subject (grep its `title:` lines, output cut "
             "to 20 lines), so no second ticket is made. New work:",
             "Already doing: compare its last Log lines and Done when with `git status --short` and "
             "`git log -5 --oneline`, note any difference on the ticket, go on at step 4.",
             "Done when the work has one ticket id", "prints `is doing`", "half-way point", "(replaced ",
             "Assumed: ... because ...", "mark each `Assumed:` line `confirmed` or `wrong: ...`",
             "leave the ticket `doing`", "at most 3 times",
             "write its three sections, `start` it unless it is doing, check its Done when, then `done`",
             "read only here: never run `start`, `note`, `block` or `done` on its id",
             "run the command again if the change is missing",
             "Done when the Log has a line for each decision, dead end and half-way point so far.")
    for text in (guide, kiro):
        assert [r for r in rules if r not in text] == []
    tickets = kiro.split("## Tickets")[1]
    assert re.findall(r"(?m)^(\d)\. .*\. Done when [^\n]+$", tickets) == ["1", "2", "3", "4", "5"]


def test_every_copy_of_the_ticket_trigger_has_the_same_conditions_and_exemption():
    needles = ("more than one step", "changes files over more than one turn", "may outlive the session",
               "in the same turn")
    for name in ("references/board.md", "assets/CLAUDE-block.md", "assets/KIRO-update.md"):
        text = (SKILL / name).read_text(encoding="utf-8")
        assert [n for n in needles if n not in text] == [], name


def test_the_claude_md_block_states_no_rule_of_its_own():
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    block = (SKILL / "assets" / "CLAUDE-block.md").read_text(encoding="utf-8")
    for needle in ("when a Stop hook asks", "propose a hook or code check"):
        assert needle in skill and needle in block, needle


def test_malformed_settings_json_aborts_without_writing(project):
    (project / ".claude/settings.json").write_text("{ not json", encoding="utf-8")
    with pytest.raises(ValueError):
        inst.install(project, skill_dir=SKILL)
    assert (project / ".claude/settings.json").read_text(encoding="utf-8") == "{ not json"


# --- the registered hook script must exist -------------------------------------------------

def test_missing_hook_script_raises_and_writes_nothing(project):
    (project / HOOK_REL).unlink()
    with pytest.raises(ValueError) as exc:
        inst.install(project, skill_dir=SKILL)
    for needle in (HOOK_REL.name, "--user-hooks", "--state-only"):
        assert needle in str(exc.value)
    assert not (project / ".claude/settings.json").exists() and not (project / ".claude/state").exists()
    assert not (project / "CLAUDE.md").exists()


def test_no_warning_when_the_hook_script_exists_under_the_project(project, capsys):
    (project / HOOK_REL).parent.mkdir(parents=True, exist_ok=True)
    (project / HOOK_REL).write_text("# hook", encoding="utf-8")
    inst.install(project, skill_dir=SKILL)
    assert "WARNING" not in capsys.readouterr().out


def test_command_line_install_exits_one_without_the_hook_script(project):
    (project / HOOK_REL).unlink()
    proc = subprocess.run([sys.executable, str(SKILL / "scripts" / "install.py"), str(project)],
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 1
    assert "project-state installed" not in proc.stdout and HOOK_REL.name in proc.stderr
    assert not (project / ".claude/settings.json").exists() and not (project / "CLAUDE.md").exists()


def test_undecodable_claude_md_aborts_without_writing(project):
    (project / "CLAUDE.md").write_bytes(b"caf\xe9\n")
    with pytest.raises(ValueError, match="CLAUDE.md"):
        inst.install(project, skill_dir=SKILL)
    assert (project / "CLAUDE.md").read_bytes() == b"caf\xe9\n"
    assert not (project / ".claude/settings.json").exists() and not (project / ".claude/state").exists()


def test_a_failed_write_says_the_install_stopped_halfway_and_a_second_run_completes_it(project):
    claude_md = project / "CLAUDE.md"
    claude_md.write_text("# Mine\n", encoding="utf-8")
    claude_md.chmod(0o444)
    if os.access(claude_md, os.W_OK):
        pytest.skip("this user can write a read-only file")
    command = [sys.executable, str(SKILL / "scripts" / "install.py"), str(project)]
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    claude_md.chmod(0o644)
    assert proc.returncode == 1 and "project-state installed" not in proc.stdout
    assert "stopped halfway" in proc.stderr and "CLAUDE.md" in proc.stderr and "Traceback" not in proc.stderr
    assert (project / ".claude/settings.json").exists()  # why the message must not say that nothing was installed

    assert subprocess.run(command, capture_output=True).returncode == 0
    assert "project-state:begin" in claude_md.read_text(encoding="utf-8")


# --- the user's own hooks and the backups --------------------------------------------------

def write_stop_entry(project, *hooks):
    data = {"hooks": {"Stop": [{"hooks": list(hooks)}]}}
    (project / ".claude/settings.json").write_text(json.dumps(data), encoding="utf-8")


def test_mixed_entry_keeps_the_users_hook(project):
    write_stop_entry(project, {"type": "command", "command": "echo", "args": ["hi"]},
                     {"type": "command", "command": "python", "args": ["x/project-state/scripts/state_hook.py", "stop"]})
    inst.install(project, skill_dir=SKILL)
    entries = settings(project)["hooks"]["Stop"]
    assert entries[0] == {"hooks": [{"type": "command", "command": "echo", "args": ["hi"]}]}
    assert len(entries) == 2 and len(ours(entries)) == 1


def test_hook_in_command_form_is_replaced_not_doubled(project):
    write_stop_entry(project, {"type": "command", "command": "python x/project-state/scripts/state_hook.py stop"})
    inst.install(project, skill_dir=SKILL)
    entries = settings(project)["hooks"]["Stop"]
    assert len(entries) == 1 and len(ours(entries)) == 1


def test_a_foreign_hook_with_a_similar_script_name_survives_a_reinstall(project):
    theirs = {"type": "command", "command": "python", "args": ["tools/game_state_hook.py", "stop"]}
    old = {"type": "command", "command": "python", "args": ["x\\project-state\\scripts\\state_hook.py", "stop"]}
    write_stop_entry(project, theirs, old)
    inst.install(project, skill_dir=SKILL)
    inst.install(project, skill_dir=SKILL)
    entries = settings(project)["hooks"]["Stop"]
    assert entries[0] == {"hooks": [theirs]}
    assert len(entries) == 2 and len(ours(entries[1:])) == 1


def test_a_second_user_install_from_a_folder_of_another_name_doubles_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(inst, "SKILL_DIR", tmp_path / "my-checkout")
    script = str((tmp_path / "my-checkout" / "scripts" / "state_hook.py").resolve())
    # Windows: the same file written with other slashes and another case
    written = script.upper().replace("\\", "/") if os.name == "nt" else script
    theirs = {"type": "command", "command": "python", "args": [str(tmp_path / "other/scripts/state_hook.py"), "stop"]}
    by_hand = {"type": "command", "command": f'python "{written}" stop --user'}
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [theirs, by_hand]}]}}), encoding="utf-8")
    inst.install_user_hooks(path)
    inst.install_user_hooks(path)
    hooks = json.loads(path.read_text(encoding="utf-8"))["hooks"]
    assert hooks["Stop"][0] == {"hooks": [theirs]} and len(hooks["Stop"]) == 2
    assert all(len(hooks[event]) == 1 for event in ("SessionStart", "PreCompact", "PreToolUse", "PostToolUse"))


def test_changed_files_are_backed_up_and_the_backup_is_named(project, capsys):
    write_stop_entry(project, {"type": "command", "command": "echo"})
    (project / "CLAUDE.md").write_bytes(b"# Mine\r\n")
    old = (project / ".claude/settings.json").read_bytes()
    inst.install(project, skill_dir=SKILL)
    out = capsys.readouterr().out
    for backup, content in ((project / ".claude/settings.json.project-state.bak", old),
                            (project / "CLAUDE.md.project-state.bak", b"# Mine\r\n")):
        assert backup.read_bytes() == content and str(backup) in out


@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_a_changed_file_keeps_its_line_ends(project, end):
    path = project / "CLAUDE.md"
    path.write_bytes(f"# Rules{end}keep{end}".encode())
    inst.install(project, skill_dir=SKILL)
    data = path.read_bytes()
    assert b"project-state:begin" in data
    assert data.count(b"\r\n") == (data.count(b"\n") if end == "\r\n" else 0)


def test_no_backup_when_nothing_changes(project):
    inst.install(project, skill_dir=SKILL)
    inst.install(project, skill_dir=SKILL)
    assert not list(project.rglob("*.project-state.bak"))


def test_state_only_writes_no_project_hooks(project):
    inst.install(project, hooks=False)
    assert (project / ".claude" / "state" / "STATE.md").is_file()
    assert "project-state:begin" in (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert not (project / ".claude" / "settings.json").exists()


def test_user_hooks_merge_into_user_settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}}))
    inst.install_user_hooks(path)
    inst.install_user_hooks(path)  # idempotent
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["model"] == "opus"
    script = str((SKILL / "scripts" / "state_hook.py").resolve())
    for event, args in (("SessionStart", ["session-start", "--track"]), ("Stop", ["stop"]),
                        ("PreCompact", ["pre-compact"]), ("PreToolUse", ["track-bash"]), ("PostToolUse", ["track"])):
        mine = ours(data["hooks"][event])
        assert len(mine) == 1
        assert mine[0]["hooks"][0]["args"] == [script, *args, "--user"]
    assert len(data["hooks"]["Stop"]) == 2  # the foreign Stop hook is kept


def test_registers_per_session_tracking_hooks(project):
    inst.install(project, skill_dir=SKILL)
    hooks = settings(project)["hooks"]
    assert ours(hooks["SessionStart"])[0]["hooks"][0]["args"][1:] == ["session-start", "--track"]
    pre, post = ours(hooks["PreToolUse"])[0], ours(hooks["PostToolUse"])[0]
    assert pre["matcher"] == "Bash|Edit|Write|MultiEdit" and pre["hooks"][0]["args"][1] == "track-bash"
    assert post["matcher"] == "Edit|Write|MultiEdit|NotebookEdit|Bash" and post["hooks"][0]["args"][1] == "track"


def test_kiro_install_writes_hook_file_steering_and_state_but_no_claude_files(project):
    inst.install(project, skill_dir=SKILL, kiro=True)
    data = json.loads((project / ".kiro" / "hooks" / "project-state.json").read_text(encoding="utf-8"))
    assert data["version"] == "v1"
    triggers = [(h["trigger"], h.get("matcher")) for h in data["hooks"]]
    assert triggers == [("SessionStart", None), ("Stop", None), ("PreToolUse", "shell"),
                        ("PostToolUse", "write"), ("PostToolUse", "shell")]
    commands = [h["action"]["command"] for h in data["hooks"]]
    assert all("state_hook.py" in c and c.endswith("--kiro") for c in commands)
    assert "session-start --track --kiro" in commands[0]
    steering = (project / ".kiro" / "steering" / "project-state.md").read_text(encoding="utf-8")
    assert steering.startswith("---\ninclusion: always\n---\n") and ".claude/state/STATE.md" in steering
    assert (project / ".claude" / "state" / "STATE.md").exists()
    assert not (project / ".claude" / "settings.json").exists() and not (project / "CLAUDE.md").exists()


def test_kiro_install_keeps_other_hook_files_and_is_idempotent(project):
    other = project / ".kiro" / "hooks" / "lint.json"
    other.parent.mkdir(parents=True)
    other.write_text("{}")
    inst.install(project, skill_dir=SKILL, kiro=True)
    first = (project / ".kiro" / "hooks" / "project-state.json").read_text(encoding="utf-8")
    inst.install(project, skill_dir=SKILL, kiro=True)
    assert (project / ".kiro" / "hooks" / "project-state.json").read_text(encoding="utf-8") == first
    assert other.read_text() == "{}"


def test_kiro_steering_carries_the_update_procedure(project):
    inst.install(project, skill_dir=SKILL, kiro=True)
    steering = (project / ".kiro" / "steering" / "project-state.md").read_text(encoding="utf-8")
    for needle in ("Re-read", "this session's", "`updated:`", "`head:`", "evidence", "DECISIONS.md",
                   "Last session", "state_hook.py\" check", "Done when", "scripts/board.py\" load"):
        assert needle in steering, needle
    assert "{board}" not in steering and "{script}" not in steering and "{install}" not in steering
    assert "${" not in steering and "<" not in steering.replace("<!--", "")
    install_script = (SKILL / "scripts" / "install.py").resolve().as_posix()
    assert f'`python "{install_script}" --kiro` from the project root' in steering
