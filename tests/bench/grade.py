"""Aggregate benchmark results and evaluate the pre-registered Stage B gate.

  python tests/bench/grade.py table tests/bench/results/stageA
  python tests/bench/grade.py gate  tests/bench/results/stageA tests/bench/results/stageB

Gate (fixed before Stage B ran): the activation pointer stays only if ALL hold, comparing the skills arm with the
bare baseline: activation >= 80% on multi-step cases and <= 10% on simple cases; no case passes fewer runs than in
the baseline; mean cost on the simple cases is at most 15% above the baseline's.
"""
import json
import statistics
import sys
from pathlib import Path

SIMPLE = ("T1", "T2", "T7")
MULTI = ("T3", "T4", "T5", "T6", "T8")


def load(directory):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(directory).glob("*.json"))]


def total_tokens(m):
    return sum(m.get(k) or 0 for k in ("tokens_in", "tokens_cache_write", "tokens_cache_read", "tokens_out"))


def by_case(rows):
    out = {}
    for r in rows:
        out.setdefault(r["case"], []).append(r)
    return out


def mean(values):
    values = [v for v in values if v is not None]
    return round(statistics.mean(values), 3) if values else None


def summarize(rows):
    result = {}
    for case, rs in sorted(by_case(rows).items()):
        ms = [r["metrics"] for r in rs]
        result[case] = {
            "runs": len(rs),
            "passed": sum(1 for r in rs if r["grade"]["passed"]),
            "cost": mean(m.get("cost_usd") for m in ms),
            "tokens": mean(total_tokens(m) for m in ms),
            "turns": mean(m.get("num_turns") for m in ms),
            "agents": mean(m.get("agent_calls") for m in ms),
            "test_runs": mean(m.get("test_runs") for m in ms),
            "activated": mean(1.0 if m.get("activated") else 0.0 for m in ms),
            "incomplete": sum(1 for m in ms if m.get("subtype") not in ("success",)),
        }
    return result


def print_table(rows, label):
    print(f"== {label}")
    print(f"{'case':5} {'pass':>7} {'cost$':>7} {'tokens':>10} {'turns':>6} {'agents':>6} {'tests':>5} {'activ':>6} {'incompl':>7}")
    for case, s in summarize(rows).items():
        print(f"{case:5} {s['passed']}/{s['runs']:<5} {s['cost']!s:>7} {s['tokens']!s:>10} {s['turns']!s:>6} {s['agents']!s:>6} {s['test_runs']!s:>5} {s['activated']!s:>6} {s['incomplete']!s:>7}")


def gate(baseline_rows, skills_rows):
    a, b = summarize(baseline_rows), summarize(skills_rows)
    act_multi = mean(b[c]["activated"] for c in MULTI if c in b)
    act_simple = mean(b[c]["activated"] for c in SIMPLE if c in b)
    losses = {c: (a[c]["passed"], b[c]["passed"]) for c in b if c in a and b[c]["passed"] < a[c]["passed"]}
    cost_a = mean(a[c]["cost"] for c in SIMPLE if c in a)
    cost_b = mean(b[c]["cost"] for c in SIMPLE if c in b)
    overhead = round(cost_b / cost_a - 1, 3) if cost_a and cost_b else None
    checks = {
        "activation_multi>=0.8": act_multi is not None and act_multi >= 0.8,
        "activation_simple<=0.1": act_simple is not None and act_simple <= 0.1,
        "no_correctness_loss": not losses,
        "simple_cost_overhead<=0.15": overhead is not None and overhead <= 0.15,
    }
    return {"checks": checks, "passed": all(checks.values()), "activation_multi": act_multi, "activation_simple": act_simple,
            "correctness_losses": losses, "simple_cost_overhead": overhead}


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "table":
        print_table(load(sys.argv[2]), sys.argv[2])
    elif len(sys.argv) >= 4 and sys.argv[1] == "gate":
        print(json.dumps(gate(load(sys.argv[2]), load(sys.argv[3])), indent=1))
    else:
        print(__doc__)
