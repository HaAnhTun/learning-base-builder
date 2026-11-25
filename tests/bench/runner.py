"""Run benchmark sessions: fresh sandbox -> `claude -p` (stream-json) -> metrics -> hidden grader.

Usage (from the repo root):
  python tests/bench/runner.py --cases T1,T2 --arm bare --runs 2 --out tests/bench/results/stageA
  python tests/bench/runner.py --cases all --arm skills --runs 2 --out tests/bench/results/stageB \\
      --pointer tests/bench/pointer.txt --investigator .claude/agents/investigator.md

Each session is capped by --budget (API-equivalent USD, default 3); a session that hits the cap is recorded as
incomplete. Sessions run with `--setting-sources project,local`, so personal plugins and user settings do not leak in.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cases  # noqa: E402
import sandbox  # noqa: E402

TOOLS = "Read,Glob,Grep,Edit,Write,Bash,Agent,Skill,TodoWrite"  # no PowerShell tool: its compound commands need approval
ALLOWED = ",".join([
    "Read", "Glob", "Grep", "Edit", "Write", "Agent", "Skill", "TodoWrite",
    "Bash(python:*)", "Bash(python3:*)", "Bash(git:*)", "Bash(cd:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(mkdir:*)",
    "Bash(head:*)", "Bash(tail:*)", "Bash(wc:*)", "Bash(find:*)", "Bash(grep:*)", "Bash(sed:*)", "Bash(echo:*)",
    "Bash(pwd:*)", "Bash(cp:*)", "Bash(mv:*)", "Bash(touch:*)", "Bash(sort:*)", "Bash(diff:*)", "Bash(tree:*)",
])
TEST_CMD = re.compile(r"unittest|pytest|validate_survey")
SKILL_PATH = re.compile(r"\.claude[\\/]+skills[\\/]+([a-z-]+)[\\/]+SKILL\.md")


def claude_exe():
    """Resolve the real claude executable; on Windows `claude` is an npm .cmd shim that mangles multi-line prompts."""
    found = shutil.which("claude")
    if not found:
        raise SystemExit("claude executable not found on PATH")
    shim = Path(found)
    if shim.suffix.lower() in (".cmd", ".bat"):
        exe = shim.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        if exe.exists():
            return str(exe)
    return found


def parse_stream(lines):
    """Turn stream-json lines into a metrics dict (no content of the model's work, only behaviour)."""
    m = {"tool_calls": {}, "agent_calls": 0, "agent_types": [], "test_runs": 0, "skill_tool_calls": [],
         "skill_files_read": [], "state_edits": 0, "session_start_hooks": 0, "final_text": "", "init_skills": None}
    for raw in lines:
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            m["init_skills"] = ev.get("skills")
            m["model"] = ev.get("model")
        elif kind == "system" and "hook" in str(ev.get("subtype", "")) and ev.get("hook_event") == "SessionStart":
            m["session_start_hooks"] += 1
        elif kind == "assistant":
            for part in ev.get("message", {}).get("content", []):
                if part.get("type") != "tool_use":
                    continue
                name, inp = part.get("name"), part.get("input") or {}
                m["tool_calls"][name] = m["tool_calls"].get(name, 0) + 1
                if name in ("Agent", "Task"):
                    m["agent_calls"] += 1
                    m["agent_types"].append(inp.get("subagent_type") or inp.get("description") or "?")
                elif name == "Skill":
                    m["skill_tool_calls"].append(inp.get("skill") or inp.get("command") or "?")
                elif name == "Bash" and TEST_CMD.search(inp.get("command", "")):
                    m["test_runs"] += 1
                elif name == "Read":
                    hit = SKILL_PATH.search(str(inp.get("file_path", "")))
                    if hit:
                        m["skill_files_read"].append(hit.group(1))
                if name in ("Edit", "Write") and str(inp.get("file_path", "")).replace("\\", "/").endswith(".claude/state/STATE.md"):
                    m["state_edits"] += 1
        elif kind == "result":
            usage = ev.get("usage") or {}
            m.update({
                "subtype": ev.get("subtype"), "is_error": ev.get("is_error"), "num_turns": ev.get("num_turns"),
                "cost_usd": ev.get("total_cost_usd"), "duration_ms": ev.get("duration_ms"),
                "tokens_in": usage.get("input_tokens", 0), "tokens_cache_write": usage.get("cache_creation_input_tokens", 0),
                "tokens_cache_read": usage.get("cache_read_input_tokens", 0), "tokens_out": usage.get("output_tokens", 0),
                "final_text": ev.get("result") or "",
            })
    m["activated"] = "agent-orchestration" in m["skill_files_read"] or "agent-orchestration" in m["skill_tool_calls"]
    return m


def run_one(case_id, arm, run_idx, out_dir, budget=3.0, effort="high", pointer=None, investigator=None, timeout=2400):
    case = cases.CASES[case_id]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{case_id}_{arm}_{run_idx}"
    root = sandbox.make_sandbox()
    record = {"case": case_id, "arm": arm, "run": run_idx, "budget": budget}
    try:
        case["setup"](root, arm)
        if arm == "skills" and not (root / ".claude" / "skills").exists():
            sandbox.install_skills(root, pointer=pointer, investigator=investigator)
        sandbox.mark_start(root)
        cmd = [claude_exe(), "-p", case["prompt"], "--output-format", "stream-json", "--verbose", "--include-hook-events",
               "--setting-sources", "project,local", "--permission-mode", "acceptEdits", "--tools", TOOLS, "--allowedTools", ALLOWED,
               "--no-session-persistence", "--strict-mcp-config", "--max-budget-usd", str(budget), "--effort", effort]
        t0 = time.time()
        try:
            proc = subprocess.run(cmd, cwd=str(root), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout)
            stream, record["exit_code"] = proc.stdout, proc.returncode
        except subprocess.TimeoutExpired as exc:
            stream, record["exit_code"] = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""), "timeout"
        record["wall_s"] = round(time.time() - t0, 1)
        (out_dir / f"{tag}.jsonl").write_text(stream, encoding="utf-8")
        record["metrics"] = parse_stream(stream.splitlines())
        try:
            record["grade"] = case["grade"](root, record["metrics"].get("final_text", ""))
        except Exception as exc:  # a broken session can leave the sandbox unusable; record it as failed
            record["grade"] = {"passed": False, "checks": {}, "notes": f"grader error: {exc!r}"}
    finally:
        shutil.rmtree(root, ignore_errors=True)
    (out_dir / f"{tag}.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="all")
    ap.add_argument("--arm", choices=["bare", "skills"], required=True)
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--out", required=True)
    ap.add_argument("--budget", type=float, default=3.0)
    ap.add_argument("--effort", default="high")
    ap.add_argument("--parallel", type=int, default=2)
    ap.add_argument("--pointer", help="file with the activation line(s) added to the CLAUDE.md block (skills arm)")
    ap.add_argument("--investigator", help="file with the investigator agent definition (skills arm)")
    args = ap.parse_args()
    ids = list(cases.CASES) if args.cases == "all" else args.cases.split(",")
    pointer = Path(args.pointer).read_text(encoding="utf-8") if args.pointer else None
    investigator = Path(args.investigator).read_text(encoding="utf-8") if args.investigator else None
    jobs = [(cid, i) for cid in ids for i in range(1, args.runs + 1)]
    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        futures = [pool.submit(run_one, cid, args.arm, i, args.out, args.budget, args.effort, pointer, investigator) for cid, i in jobs]
        for fut in futures:
            r = fut.result()
            mt, gr = r["metrics"], r["grade"]
            print(f"{r['case']} {r['arm']} run{r['run']}: passed={gr['passed']} cost={mt.get('cost_usd')} turns={mt.get('num_turns')} "
                  f"agents={mt.get('agent_calls')} tests={mt.get('test_runs')} activated={mt.get('activated')} wall={r['wall_s']}s", flush=True)


if __name__ == "__main__":
    main()
