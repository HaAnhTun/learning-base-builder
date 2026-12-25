#!/usr/bin/env python3
"""Install the project-state files and hooks into a project (stdlib only).

Usage: python install.py [project_dir]                 state files + hooks in the project's .claude/settings.json
       python install.py --state-only [project_dir]  state files only (the user-level hooks cover the project)
       python install.py --user-hooks                the hooks, run as `<sub> --user`, in ~/.claude/settings.json
       python install.py --kiro [project_dir]        state files + .kiro/hooks/project-state.json + a steering file

Creates .claude/state/{STATE.md,DECISIONS.md} when missing, merges its hooks into
.claude/settings.json without touching other keys, and writes the working-agreement block into CLAUDE.md.
Safe to run again: it replaces its own entries and never overwrites existing state. A settings.json or CLAUDE.md it
changes is first copied to `<name>.project-state.bak` beside it. Its own entries are the hooks whose script is in a
project-state folder or is the one being installed.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from state_hook import OWN_HOOK  # noqa: E402  (one owner for how this skill's hook is recognized)

SKILL_DIR = Path(__file__).resolve().parent.parent
BLOCK_RE = re.compile(r"<!-- project-state:begin -->.*?<!-- project-state:end -->", re.S)
HOOK_SCRIPT = "${CLAUDE_PROJECT_DIR}/.claude/skills/project-state/scripts/state_hook.py"
HOOKS = {  # event: (matcher, arguments after the script)
    "SessionStart": ("startup|resume|clear|compact", ["session-start", "--track"]),
    "Stop": (None, ["stop"]),
    "PreCompact": (None, ["pre-compact"]),
    # per-session tracking, so stop judges only this session's own edits when several sessions share the project
    # (PreToolUse on the edit tools guards the state files: no secret, and a copy of another session's STATE.md)
    "PreToolUse": ("Bash|Edit|Write|MultiEdit", ["track-bash"]),
    "PostToolUse": ("Edit|Write|MultiEdit|NotebookEdit|Bash", ["track"]),
}


def _head(project_dir):
    try:
        proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=project_dir, capture_output=True,
                              text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else "unknown"


def _path_key(path):
    return os.path.normcase(os.path.normpath(path))  # on Windows slashes and case do not tell two paths apart


def _is_ours(hook, script):
    """True for a hook that runs this skill: a script in a project-state folder, or exactly the one being installed
    (the skill folder may carry another name)."""
    command, args = hook.get("command", ""), hook.get("args", [])
    if OWN_HOOK.search(" ".join([command, *args])):
        return True
    words = [*args, *(quoted or bare for quoted, bare in re.findall(r'"([^"]*)"|(\S+)', command))]
    return _path_key(script) in map(_path_key, words)


def _without_ours(entries, script):
    """The entries minus this skill's hooks; an entry goes only when none of its hooks is left."""
    kept = []
    for entry in entries:
        hooks = entry.get("hooks", [])
        others = [h for h in hooks if not _is_ours(h, script)]
        if len(others) == len(hooks):
            kept.append(entry)
        elif others:
            kept.append({**entry, "hooks": others})
    return kept


def _replace_text(path, text):
    """Write `text` when it differs from the file, after a copy of the old version. The file keeps its line ends."""
    newline = None  # a new file gets the line ends of the platform
    if path.exists():
        newline = "\r\n" if b"\r\n" in path.read_bytes() else "\n"
        if path.read_text(encoding="utf-8") == text:
            return
        backup = path.with_name(path.name + ".project-state.bak")
        shutil.copyfile(path, backup)
        print(f"previous version kept in {backup}")
    with path.open("w", encoding="utf-8", newline=newline) as f:
        f.write(text)


def _merge_settings(path, script=HOOK_SCRIPT, extra_args=()):
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"{path} is not valid JSON ({exc}); fix it first") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{path} must hold a JSON object")
    else:
        data = {}
    hooks = data.setdefault("hooks", {})
    for event, (matcher, sub_args) in HOOKS.items():
        entries = _without_ours(hooks.get(event, []), script)
        args = [script, *sub_args, *extra_args]
        entry = {"hooks": [{"type": "command", "command": "python", "args": args, "timeout": 15}]}
        if matcher:
            entry = {"matcher": matcher, **entry}
        hooks[event] = entries + [entry]
    path.parent.mkdir(parents=True, exist_ok=True)
    _replace_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _write_claude_md(path, block):
    block = block.strip()
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if BLOCK_RE.search(text):
            text = BLOCK_RE.sub(lambda _m: block, text)
        else:
            text = text.rstrip("\n") + "\n\n" + block + "\n"
    else:
        text = block + "\n"
    _replace_text(path, text)


KIRO_HOOKS = [  # (trigger, matcher, arguments after the script); Kiro has no PreCompact
    ("SessionStart", None, ["session-start", "--track"]),
    ("Stop", None, ["stop"]),
    ("PreToolUse", "shell", ["track-bash"]),
    ("PostToolUse", "write", ["track"]),
    ("PostToolUse", "shell", ["track"]),
]


def _kiro_script(project_dir, skill_dir):
    """The hook script as Kiro runs it from the project root: relative when the skill is inside the project."""
    script = (Path(skill_dir) / "scripts" / "state_hook.py").resolve()
    try:
        return script.relative_to(Path(project_dir).resolve()).as_posix()
    except ValueError:
        return script.as_posix()


def _write_kiro(project_dir, skill_dir):
    """Kiro reads hooks from .kiro/hooks/*.json and always-on instructions from .kiro/steering/*.md; this owns
    only its own file in each folder."""
    script = _kiro_script(project_dir, skill_dir)
    board = script.removesuffix("state_hook.py") + "board.py"
    hooks = []
    for trigger, matcher, args in KIRO_HOOKS:
        hook = {"name": f"project-state {args[0]}", "trigger": trigger}
        if matcher:
            hook["matcher"] = matcher
        command = 'python "{}" {} --kiro'.format(script, " ".join(args))
        hook["action"] = {"type": "command", "command": command}
        hook["timeout"] = 15
        hooks.append(hook)
    hook_file = project_dir / ".kiro" / "hooks" / "project-state.json"
    hook_file.parent.mkdir(parents=True, exist_ok=True)
    hook_file.write_text(json.dumps({"version": "v1", "hooks": hooks}, indent=2) + "\n", encoding="utf-8")
    block = (Path(skill_dir) / "assets" / "CLAUDE-block.md").read_text(encoding="utf-8")
    body = "\n".join(line for line in block.strip().splitlines() if not line.startswith("<!-- project-state:"))
    # Kiro may not load the skill itself, so the always-on steering carries its update procedure too
    install_script = script.removesuffix("state_hook.py") + "install.py"
    update = (Path(skill_dir) / "assets" / "KIRO-update.md").read_text(encoding="utf-8")
    update = update.replace("{install}", install_script)
    body += "\n" + update.replace("{script}", script).replace("{board}", board).rstrip()
    steering = project_dir / ".kiro" / "steering" / "project-state.md"
    steering.parent.mkdir(parents=True, exist_ok=True)
    steering.write_text("---\ninclusion: always\n---\n" + body + "\n", encoding="utf-8")


def install_user_hooks(settings_path=None):
    """Register the hooks for every folder: an absolute script path, each call marked `--user`."""
    settings_path = Path(settings_path or Path.home() / ".claude" / "settings.json")
    _merge_settings(settings_path, str((SKILL_DIR / "scripts" / "state_hook.py").resolve()), ("--user",))
    return settings_path


def install(project_dir, skill_dir=SKILL_DIR, hooks=True, kiro=False):
    project_dir, skill_dir = Path(project_dir), Path(skill_dir)
    claude_md = project_dir / "CLAUDE.md"
    if not kiro and claude_md.exists():  # every check comes before the first write
        try:
            claude_md.read_text(encoding="utf-8")
        except ValueError as exc:
            raise ValueError(f"{claude_md} is not valid UTF-8 ({exc}); fix it first") from exc
    if hooks and not kiro:
        script = project_dir / HOOK_SCRIPT.replace("${CLAUDE_PROJECT_DIR}/", "")
        if not script.is_file():  # python exits 2 on a missing script, which blocks Bash calls and stops
            raise ValueError(f"{script} does not exist, so the hooks could not start; nothing was installed. Copy the "
                             "project-state skill folder there, or run install.py --user-hooks once and then "
                             "install.py --state-only in the project.")
        _merge_settings(project_dir / ".claude" / "settings.json")  # validates first; nothing else written if it raises

    state_dir = project_dir / ".claude" / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    assets = skill_dir / "assets"
    state = state_dir / "STATE.md"
    if not state.exists():
        text = (assets / "STATE.template.md").read_text(encoding="utf-8")
        state.write_text(text.replace("<today>", date.today().isoformat()).replace("<head>", _head(project_dir)),
                         encoding="utf-8")
    decisions = state_dir / "DECISIONS.md"
    if not decisions.exists():
        decisions.write_text((assets / "DECISIONS.template.md").read_text(encoding="utf-8"), encoding="utf-8")
    if kiro:
        _write_kiro(project_dir, skill_dir)
        return
    _write_claude_md(claude_md, (assets / "CLAUDE-block.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")  # printing a path must not stop an install halfway
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    positional = [a for a in sys.argv[1:] if not a.startswith("--")]
    try:
        if "--user-hooks" in flags:
            print(f"project-state user-level hooks installed in {install_user_hooks()}")
            sys.exit(0)
        target = positional[0] if positional else "."
        install(target, hooks="--state-only" not in flags, kiro="--kiro" in flags)
    except ValueError as exc:
        sys.exit(str(exc))
    except OSError as exc:
        sys.exit(f"{exc}; the install stopped halfway: files it had already written stay, a second run completes them")
    print(f"project-state installed in {Path(target).resolve()}")
