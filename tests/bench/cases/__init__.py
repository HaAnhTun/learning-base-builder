"""Benchmark cases, one module per case: T1-T8 (baseline) and H1-H6 (harder). CASES maps the case id to its
definition (prompt, setup, grade, oracle, expects); see tests/bench/README.md."""
import importlib

CASES = {}
for _name in [f"t{n}" for n in range(1, 9)] + [f"h{n}" for n in range(1, 7)]:
    _case = importlib.import_module(f".{_name}", __name__).CASE
    CASES[_case["id"]] = _case
