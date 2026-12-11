#!/usr/bin/env python3
"""Install the project-state files and hooks into a project (stdlib only).

Usage: python install.py [project_dir]                 state files + hooks in the project's .claude/settings.json
       python install.py --state-only [project_dir]  state files only (the user-level hooks cover the project)
       python install.py --user-hooks                the hooks, run as `<sub> --user`, in ~/.claude/settings.json
       python install.py --kiro [project_dir]        state files + .kiro/hooks/project-state.json + a steering file

Creates .claude/state/{STATE.md,DECISIONS.md} when missing, merges its hooks into
.claude/settings.json without touching other keys, and writes the working-agreement block into CLAUDE.md.
Safe to run again: it replaces its own entries and never overwrites existing state.
"""
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
BLOCK_RE = re.compile(r"<!-- project-state:begin -->.*?<!-- project-state:end -->", re.S)
HOOK_SCRIPT = "${CLAUDE_PROJECT_DIR}/.claude/skills/project-state/scripts/state_hook.py"
HOOKS = {  # event: (matcher, arguments after the script)
    "SessionStart": ("startup|resume|clear|compact", ["session-start", "--track"]),
    "Stop": (None, ["stop"]),
    "PreCompact": (None, ["pre-compact"]),
    # per-session tracking, so stop judges only this session's own edits when several sessions share the project
    "PreToolUse": ("Bash", ["track-bash"]),
    "PostToolUse": ("Edit|Write|MultiEdit|NotebookEdit|Bash", ["track"]),
}


def _head(project_dir):
    try:
        proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=project_dir, capture_output=True,
                              text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else "unknown"


def _is_ours(entry):
    return any("state_hook.py" in " ".join(h.get("args", [])) for h in entry.get("hooks", []))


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
        entries = [e for e in hooks.get(event, []) if not _is_ours(e)]
        args = [script, *sub_args, *extra_args]
        entry = {"hooks": [{"type": "command", "command": "python", "args": args, "timeout": 15}]}
        if matcher:
            entry = {"matcher": matcher, **entry}
        hooks[event] = entries + [entry]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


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
    path.write_text(text, encoding="utf-8")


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
    update = (Path(skill_dir) / "assets" / "KIRO-update.md").read_text(encoding="utf-8")
    body += "\n" + update.replace("{script}", script).rstrip()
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
    if hooks and not kiro:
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
    _write_claude_md(project_dir / "CLAUDE.md", (assets / "CLAUDE-block.md").read_text(encoding="utf-8"))
    script = project_dir / HOOK_SCRIPT.replace("${CLAUDE_PROJECT_DIR}/", "")
    if hooks and not script.is_file():  # the registered hooks would fail to start; installing still succeeded
        print(f"WARNING: the hooks call {script.relative_to(project_dir).as_posix()}, which does not exist under "
              f"{project_dir}. Copy the project-state skill folder there, or the hooks do nothing.")


if __name__ == "__main__":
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
    print(f"project-state installed in {Path(target).resolve()}")
