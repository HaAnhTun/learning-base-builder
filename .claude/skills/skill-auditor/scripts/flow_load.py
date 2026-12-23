"""Load figures, risk levels and the workflow diagram from a flow map (parts/flow.json).

Used by audit_report.py. The flow mapper records facts (what each step reads, applies, repeats);
this module does the arithmetic, so two runs on the same map give the same risks.
The figures predict where quality can drop; they do not measure it.
"""
from __future__ import annotations

import re

# The only place the thresholds live; flow.md prints them for the roles. (medium above, high above)
READ_LINES = (250, 500)
CONTEXT_LINES = (1000, 2000)
RULES = (20, 40)
MAX_OUTPUTS = 3
MIN_REPEATS = 5  # fewer independent items than this are fine one after another

TEXT = {
    "vi": {
        "title": "Sơ đồ workflow và dự đoán quá tải", "lines": "dòng", "rules": "rule", "total": "cộng dồn",
        "unknown": "có input không rõ kích thước", "none": "Không có step nào ở mức trung bình hoặc cao.",
        "head": "| Step | Context | Đọc (dòng) | Context cộng dồn | Mức | Rủi ro | Cách sửa đề cử |",
        "low": "thấp", "medium": "🟠 trung bình", "high": "🔴 cao",
        "legend": "Mức trung bình / cao khi vượt: đọc {r[0]} / {r[1]} dòng một step; context cộng dồn {c[0]} / {c[1]} dòng "
                  "(chỉ báo ở step vượt ngưỡng); {n[0]} / {n[1]} rule một lượt. Trung bình khi: lặp tuần tự trên các mục độc lập "
                  "(từ {m} mục hoặc không rõ số mục), input lúc chạy không giới hạn, hơn {o} output. Hai rủi ro trung bình trong một "
                  "step tính là cao. Đây là dự đoán từ văn bản của skill, không phải kết quả đo.",
        "risk": {"read": "đọc {v} dòng trong một step", "context": "context cộng dồn tới {v} dòng",
                 "rules": "áp dụng {v} rule trong một lượt", "repeat": "lặp tuần tự trên các mục độc lập: {v}",
                 "unbounded": "input không giới hạn: {v}", "outputs": "{v} output trong một step"},
        "fix": {"read": "chỉ đọc phần cần dùng, hoặc giao subagent đọc và trả bản tóm tắt",
                "context": "ghi kết quả ra file ở cuối phase rồi tiếp tục bằng context mới",
                "rules": "chia checklist theo nhóm, mỗi lượt (hoặc mỗi subagent) một nhóm",
                "repeat": "chạy song song theo lô có giới hạn, mỗi mục một output, rồi gộp",
                "unbounded": "đặt giới hạn cho input: mục, từ khóa tìm kiếm hoặc bộ lọc",
                "outputs": "tách thành nhiều step, mỗi step một output kiểm được"},
    },
    "en": {
        "title": "Workflow diagram and overload prediction", "lines": "lines", "rules": "rules", "total": "total",
        "unknown": "has an input of unknown size", "none": "No step is at medium or high.",
        "head": "| Step | Context | Reads (lines) | Context total | Level | Risk | Suggested fix |",
        "low": "low", "medium": "🟠 medium", "high": "🔴 high",
        "legend": "Medium / high above: {r[0]} / {r[1]} lines read in one step; {c[0]} / {c[1]} lines in the context (reported only at "
                  "the step that crosses it); {n[0]} / {n[1]} rules in one pass. Medium when: independent items are repeated one after "
                  "another ({m} or more, or an unknown number), a runtime input has no bound, more than {o} outputs. Two medium risks in "
                  "one step count as high. This is a prediction from the skill's text, not a measurement.",
        "risk": {"read": "reads {v} lines in one step", "context": "context grows to {v} lines",
                 "rules": "applies {v} rules in one pass", "repeat": "repeats independent items one after another: {v}",
                 "unbounded": "input without a bound: {v}", "outputs": "{v} outputs in one step"},
        "fix": {"read": "read only the slice it needs, or have a subagent read and return a summary",
                "context": "write the results to a file at the phase end and go on in a fresh context",
                "rules": "split the checklist into groups, one group per pass or per subagent",
                "repeat": "run bounded batches in parallel, one output per item, then merge",
                "unbounded": "bound the input: a section, a search or a filter",
                "outputs": "split into steps with one checkable output each"},
    },
}


def _level(value, limits):
    return "high" if value > limits[1] else "medium" if value > limits[0] else "low"


def _is_count(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def build(part, units, files, check):
    """Return (flow, errors). units: id -> unit; files: path -> line count;
    check(evidence, where) validates one evidence list (audit_report.check_evidence)."""
    errors, entries = [], {}
    step_ids = [i for i, u in units.items() if u.get("kind") == "step"]
    agents = {i for i, u in units.items() if u.get("kind") == "agent"}
    for s in part.get("steps") or []:
        uid = s.get("unit")
        if uid not in step_ids:
            errors.append(f"flow.json: unknown step {uid!r}")
        elif uid in entries:
            errors.append(f"flow.json: duplicate step {uid}")
        else:
            entries[uid] = s
    errors += [f"flow.json: step {i} has no entry" for i in step_ids if i not in entries]

    steps, held = [], {}  # held: (workflow, context) -> set of (path, line) already loaded
    for uid in step_ids:
        if uid not in entries:
            continue
        s, unit, where = entries[uid], units[uid], f"flow.json {uid}"
        wf = unit.get("parent")
        skill = units.get((units.get(wf) or {}).get("parent")) or {}
        entry_file = {(skill.get("path"), n) for n in range(1, files.get(skill.get("path"), 0) + 1)}
        main_ctx = s.get("context") or "main"

        def loaded(ctx):
            return held.setdefault((wf, ctx), set(entry_file) if ctx == "main" else set())

        if s.get("fresh"):
            check(s["fresh"], f"{where} fresh")
            held.pop((wf, main_ctx), None)
        before = {ctx: len(loaded(ctx)) for ctx in {"main", main_ctx}}
        own = {main_ctx: set()}
        for r in s.get("reads") or []:
            path, span, ctx = r.get("path"), r.get("lines"), r.get("context") or main_ctx
            check(r.get("evidence"), f"{where} read {path}")
            if path not in files:
                errors.append(f"{where}: read {path!r} is not a text file of the target; a file that exists only at run time goes in runtime_inputs")
                continue
            first, last = 1, files[path]
            if span is not None:
                if not (isinstance(span, list) and len(span) == 2 and all(_is_count(n) for n in span) and 1 <= span[0] <= span[1] <= last):
                    errors.append(f"{where}: read {path} has lines {span}; use [first, last] within 1-{last}, or null for the whole file")
                    continue
                first, last = span
            before.setdefault(ctx, len(loaded(ctx)))
            own.setdefault(ctx, set()).update((path, n) for n in range(first, last + 1))
        for ctx, got in own.items():
            if ctx != "main" and ctx not in agents:
                errors.append(f"{where}: context {ctx!r} is neither main nor an agent unit")
            loaded(ctx).update(got)
        lines, total = max(len(g) for g in own.values()), len(loaded(main_ctx))

        risks = []

        def risk(kind, level, value):
            if level != "low":
                risks.append({"kind": kind, "level": level, "value": value})

        risk("read", _level(lines, READ_LINES), lines)
        grown = [len(loaded(ctx)) for ctx in own
                 if _level(len(loaded(ctx)), CONTEXT_LINES) != _level(before.get(ctx, 0), CONTEXT_LINES)]
        if grown:
            risk("context", _level(max(grown), CONTEXT_LINES), max(grown))
        rules = s.get("rules")
        if rules:
            check(rules.get("evidence"), f"{where} rules")
            if _is_count(rules.get("count")):
                risk("rules", _level(rules["count"], RULES), rules["count"])
            else:
                errors.append(f"{where}: rules.count must be a number")
        rep = s.get("repeats")
        if rep:
            check(rep.get("evidence"), f"{where} repeats")
            count = rep.get("count")
            if not (isinstance(rep.get("independent"), bool) and isinstance(rep.get("parallel"), bool) and (count is None or _is_count(count))):
                errors.append(f"{where}: repeats needs independent and parallel as true or false, and count as a number or null")
            elif rep["independent"] and not rep["parallel"] and (count is None or count >= MIN_REPEATS):
                risk("repeat", "medium", f"{rep.get('over')} ({'?' if count is None else count})")
        open_inputs = []
        for x in s.get("runtime_inputs") or []:
            check(x.get("evidence"), f"{where} runtime input {x.get('name')}")
            if not isinstance(x.get("bounded"), bool):
                errors.append(f"{where}: runtime input {x.get('name')!r} needs bounded as true or false")
            elif not x["bounded"]:
                open_inputs.append(str(x.get("name")))
        if open_inputs:
            risk("unbounded", "medium", ", ".join(open_inputs))
        outputs = len((unit.get("card") or {}).get("outputs") or [])
        if outputs > MAX_OUTPUTS:
            risk("outputs", "medium", outputs)
        nexts = s.get("next") or []
        errors += [f"{where}: next step {n.get('to')!r} is unknown" for n in nexts if n.get("to") not in step_ids]
        level = "high" if len(risks) > 1 or any(r["level"] == "high" for r in risks) else "medium" if risks else "low"
        steps.append({"unit": uid, "workflow": wf, "workflow_title": (units.get(wf) or {}).get("title"),
                      "title": unit.get("title"), "context": main_ctx, "lines": lines, "total": total,
                      "rules": (rules or {}).get("count"), "unknown_size": bool(open_inputs),
                      "next": nexts, "risks": risks, "level": level})
    return {"agent": part.get("agent"), "steps": steps}, errors


def _label(text, limit=60):
    s = re.sub(r"[\"`<>|\[\]{}]", " ", " ".join(str(text or "").split()))
    s = " ".join(s.split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _node(uid):
    return re.sub(r"\W", "_", str(uid))


def render(flow, lang):
    """Markdown lines: the legend, one Mermaid diagram per workflow, the table of medium and high steps."""
    T = TEXT.get(lang, TEXT["vi"])
    lines = [f"### {T['title']}", "",
             T["legend"].format(r=READ_LINES, c=CONTEXT_LINES, n=RULES, m=MIN_REPEATS, o=MAX_OUTPUTS), ""]
    risky = [s for s in flow["steps"] if s["level"] != "low"]
    if risky:
        lines += [T["head"], "|---|---|---|---|---|---|---|"]
        for s in sorted(risky, key=lambda s: s["level"] != "high"):
            risks = "; ".join(T["risk"][r["kind"]].format(v=_label(r["value"], 90)) for r in s["risks"])
            fixes = "; ".join(T["fix"][r["kind"]] for r in s["risks"])
            lines.append(f"| {s['unit']} {_label(s['title'])} | {s['context']} | {s['lines']} | {s['total']} | {T[s['level']]} | {risks} | {fixes} |")
    else:
        lines.append(T["none"])
    lines.append("")
    by_wf = {}
    for s in flow["steps"]:
        by_wf.setdefault(s["workflow"], []).append(s)
    for wf, steps in by_wf.items():
        lines += [f"**{wf} {_label(steps[0]['workflow_title'], 90)}**", "", "```mermaid", "flowchart TD"]
        for s in steps:
            facts = [f"{s['lines']} {T['lines']}, {T['total']} {s['total']}"]
            if s["rules"]:
                facts.append(f"{s['rules']} {T['rules']}")
            if s["unknown_size"]:
                facts.append(T["unknown"])
            if s["context"] != "main":
                facts.append(s["context"])
            lines.append(f"  {_node(s['unit'])}[\"{s['unit']} {_label(s['title'])}<br/>{' · '.join(facts)}\"]:::{s['level']}")
        for s in steps:
            for n in s["next"]:
                when = f"|\"{_label(n['when'], 40)}\"|" if n.get("when") else ""
                lines.append(f"  {_node(s['unit'])} -->{when} {_node(n.get('to'))}")
        lines += ["  classDef low fill:#e8f5e9,stroke:#2e7d32,color:#111", "  classDef medium fill:#fff3e0,stroke:#ef6c00,color:#111",
                  "  classDef high fill:#ffebee,stroke:#c62828,color:#111", "```", ""]
    return lines
