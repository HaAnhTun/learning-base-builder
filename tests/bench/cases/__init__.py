"""Benchmark cases T1-T8, one module per case. CASES maps the case id to its definition
(prompt, setup, grade, oracle, expects); see tests/bench/README.md."""
import importlib

CASES = {}
for _n in range(1, 9):
    _case = importlib.import_module(f".t{_n}", __name__).CASE
    CASES[_case["id"]] = _case
