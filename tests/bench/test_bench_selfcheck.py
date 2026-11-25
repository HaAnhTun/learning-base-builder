"""Self-check of the benchmark graders (no Claude involved): the oracle must pass, doing nothing must fail.
Skipped unless BENCH_SELFCHECK=1 because it builds many sandboxes."""
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

pytestmark = pytest.mark.skipif(not os.environ.get("BENCH_SELFCHECK"), reason="set BENCH_SELFCHECK=1 to run")


def _case_ids():
    import cases
    return sorted(cases.CASES)


@pytest.mark.parametrize("case_id", ["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "H1", "H2", "H3", "H4", "H5", "H6"])
def test_grader_accepts_oracle_and_rejects_noop(case_id):
    import cases
    import sandbox
    case = cases.CASES[case_id]
    results = {}
    for mode in ("noop", "oracle"):
        root = sandbox.make_sandbox()
        try:
            case["setup"](root, "bare")
            sandbox.mark_start(root)
            if mode == "oracle":
                case["oracle"](root)
            text = case.get("oracle_final_text", "I did what was asked.") if mode == "oracle" else "Done."
            results[mode] = case["grade"](root, text)["passed"]
        finally:
            shutil.rmtree(root, ignore_errors=True)
    assert results == {"noop": False, "oracle": True}
