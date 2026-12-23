#!/usr/bin/env python3
"""Merge an audit run's part files, validate them, compute the gate and render the report.

Usage:
    python audit_report.py <out-dir> [--require-pass] [--no-write]

<out-dir>/run.json is written at the start of the run; step 8.1 later sets "fixed":
    {"target": "<abs path>", "fixed": "<abs path or null>", "mode": "audit|fix",
     "lang": "vi|en", "date": "YYYY-MM-DD"}
<out-dir>/parts/*.json are written by skill_lint.py and by the roles in references/roles.md:
    inventory.json, units.json, flow.json, audit-*.json, verify-*.json, judge-*.json, recommend.json,
    approval.json, fix-*.json, inventory-after.json, reaudit-*.json, regression.json, walkthrough.json
Every run merges the parts that exist, checks them against references/criteria.md and the audited
files (each quote must be found in its file within 3 lines of its line number), writes findings.json,
report.md and, once flow.json exists, flow.md (diagram and load figures from flow_load.py), and prints the errors, what is still pending, and the gate.

Exit codes: 0 valid; 1 invalid (errors listed); 2 usage error;
3 valid but the gate is not PASS and --require-pass was given.
"""
from __future__ import annotations

import argparse
import codecs
import json
import re
import sys
import unicodedata
from pathlib import Path

CRITERIA_MD = Path(__file__).resolve().parent.parent / "references" / "criteria.md"
LANGS = ("vi", "en")
STEP_TAGS = [  # first match wins: which SKILL.md step owns a message
    ("target changed", 1), ("run.json", 1), ("inventory.json", 2), ("wrote the flow map", 4), ("flow.json", 3), ("verify-units", 3), ("units.json", 3),
    ("tier dispute", 3), ("judge-tier", 3), ("coverage:", 3), ("no verify part", 5), ("neither confirmed nor overturned", 5),
    ("not an extra of", 5), ("has no outcome", 5), ("pairs have no audit result", 4), ("verify-", 5),
    ("judge-", 5), ("audit-", 4), ("dispute", 5), ("not verified", 5),
    ("recommend", 6), ("approval", 7), ("no re-audit check", 9), ("reaudit-", 9), ("regression", 9),
    ("walkthrough", 9), ("fix.diff", 8), ("fix-", 8), ("inventory-after", 8), ("lint regression", 8),
    ("approved finding", 8),
]


def step_tag(msg: str) -> str:
    for key, step in STEP_TAGS:
        if key in msg:
            return f"[step {step}] {msg}"
    return msg


def sibling(name: str):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def current_snapshot(target: Path):
    return sibling("skill_lint").lint(target)["snapshot"]


KINDS = ("skill", "file", "workflow", "step", "agent")
TIERS = ("T1", "T2", "T3")
VERDICTS = ("OK", "NG", "NA")
PRIORITIES = ("P1", "P2", "P3")
CRITERIA = {
    "CI": ("Context Isolation", "Cô lập context"),
    "CE": ("Context Engineering", "Thiết kế context"),
    "PS": ("Persistent State", "Trạng thái bền vững"),
    "RT": ("Requirement Traceability", "Truy vết yêu cầu"),
    "DP": ("Dependency-aware Planning", "Lập kế hoạch theo dependency"),
    "EV": ("Evidence-based Verification", "Xác minh bằng bằng chứng"),
    "IR": ("Independent Review", "Review độc lập"),
    "CG": ("Compliance Gate", "Cổng kiểm soát"),
}
LINT_COUNTS = {  # lint check -> how to count its problems (used for the after-fix regression check)
    "frontmatter": lambda c: len(c["problems"]),
    "references": lambda c: len(c["broken"]),
    "reachability": lambda c: len(c["unreachable"]),
    "portability": lambda c: len(c["hits"]) + len(c.get("install_paths", [])),
    "secrets": lambda c: len(c["hits"]),
}


# ---------------------------------------------------------------- catalogue

def load_catalogue(path: Path):
    groups, items, cur_group, cur = {}, {}, None, None
    for line in path.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"^## ([A-Z]{2,3}) (.+?)\s*$", line):
            cur_group, cur = m.group(1), None
            groups[cur_group] = m.group(2)
        elif m := re.match(r"^### ([A-Z]{2,3}-\d{2}) (.+?)\s*$", line):
            cur = {"id": m.group(1), "title": m.group(2), "group": cur_group, "scope": None,
                   "tier": "T1", "criteria": [], "mechanical": None}
            items[cur["id"]] = cur
        elif cur and (m := re.match(r"^- (Scope|Required from|Criteria|Mechanical):\s*(.+?)\s*$", line)):
            key, val = m.group(1), m.group(2)
            if key == "Scope":
                cur["scope"] = val.split()[0].lower()
            elif key == "Required from":
                cur["tier"] = val.split()[0]
            elif key == "Criteria":
                cur["criteria"] = [c for c in re.findall(r"\b[A-Z]{2}\b", val) if c in CRITERIA]
            elif key == "Mechanical" and val.lower().startswith("lint"):
                cur["mechanical"] = [c.strip() for c in val.split(":", 1)[1].split(",") if c.strip()]
    bad = [i for i, it in items.items() if it["scope"] not in KINDS or it["tier"] not in TIERS]
    if bad:
        raise ValueError(f"criteria.md items without a valid Scope / Required from: {', '.join(bad)}")
    return groups, items


# ---------------------------------------------------------------- quotes

def normalize(text: str):
    """NFKC, drop * and backticks, collapse whitespace; return (normalized, line_of_each_char)."""
    out, lines, line, space = [], [], 1, True
    for ch in unicodedata.normalize("NFKC", text):
        if ch == "\n":
            line += 1
        if ch in "*`":
            continue
        if ch.isspace():
            if not space:
                out.append(" ")
                lines.append(line)
            space = True
            continue
        out.append(ch)
        lines.append(line)
        space = False
    return "".join(out), lines


class Quotes:
    def __init__(self):
        self.cache = {}

    def text(self, path: Path):
        if path not in self.cache:
            self.cache[path] = normalize(path.read_text(encoding="utf-8-sig", errors="replace"))
        return self.cache[path]

    def find(self, base: Path, rel, quote, line):
        """Return None when the quote is found near the line, else an error message."""
        if not isinstance(rel, str) or not rel:
            return "no path"
        if not isinstance(quote, str) or not quote.strip():
            return "no quote"
        f = (base / rel).resolve()
        if f != base and base not in f.parents:
            return "path is outside the audited folder"
        if not f.is_file():
            return "file not found"
        text, line_of = self.text(f)
        q = normalize(quote)[0].strip(" .…\"'「」")
        segs = [s.strip() for s in re.split(r"\.\.\.|…", q) if s.strip()]
        if not segs or sum(len(s) for s in segs) < 4:
            return "quote too short to verify"
        found, start = [], text.find(segs[0])
        while start >= 0:
            end, ok = start + len(segs[0]), True
            for s in segs[1:]:
                nxt = text.find(s, end, end + 600)
                if nxt < 0:
                    ok = False
                    break
                end = nxt + len(s)
            if ok:
                found.append(line_of[start])
            start = text.find(segs[0], start + 1)
        if not found:
            return "quote not found in the file"
        if isinstance(line, int) and line > 0 and not any(abs(n - line) <= 3 for n in found):
            return f"quote is at line {found[0]}, not near line {line}"
        return None


def quote_length_error(quote):
    """The quote form allows 15-200 characters; '...' joins count only their verbatim pieces."""
    if not isinstance(quote, str) or not quote.strip():
        return None  # quotes.find reports the missing quote
    segs = [s.strip() for s in re.split(r"\.\.\.|…", normalize(quote)[0]) if s.strip()]
    if sum(len(s) for s in segs) < 15 or len(quote) > 200:
        return "quote must be 15-200 characters"
    return None


def check_evidence(evs, base, where, errors, quotes, default_path=None, required=True):
    if not isinstance(evs, list) or (required and not evs):
        if required:
            errors.append(f"{where}: no evidence")
        return
    for i, ev in enumerate(evs, 1):
        if not isinstance(ev, dict):
            errors.append(f"{where}: evidence {i} is not an object")
        elif "lint" in ev:
            continue
        elif "command" in ev:
            if not isinstance(ev.get("output"), str):
                errors.append(f"{where}: evidence {i} has a command but no output")
        else:
            path = ev.get("path") or default_path
            msg = quote_length_error(ev.get("quote")) or quotes.find(base, path, ev.get("quote"), ev.get("line"))
            if msg:
                errors.append(f"{where}: evidence {i} ({path}:{ev.get('line')}): {msg}")


# ---------------------------------------------------------------- helpers

def load_json(path: Path, errors: list):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{path.name}: cannot read JSON ({exc})")
        return None


def pair_key(item, unit):
    return f"{item}@{unit}"


def cell(text, limit=160):
    s = " ".join(str(text or "").split()).replace("|", "\\|")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def ev_text(evs, limit=110):
    for ev in evs or []:
        if isinstance(ev, dict) and "lint" in ev:
            return cell(f"lint {ev['lint']}: {ev.get('path', '')}:{ev.get('line', '')} {ev.get('detail', '')}", limit)
        if isinstance(ev, dict) and ev.get("path"):
            return cell(f"`{ev['path']}:{ev.get('line', '?')}` \"{ev.get('quote', '')}\"", limit)
        if isinstance(ev, dict) and ev.get("command"):
            return cell(f"`{ev['command']}` → {ev.get('output', '')}", limit)
    return ""


# ---------------------------------------------------------------- merge + validate

def merge(out: Path, catalogue_path: Path = CRITERIA_MD):
    errors, pending, warnings = [], [], []
    quotes = Quotes()
    run = load_json(out / "run.json", errors) or {}
    target = Path(run.get("target") or ".").resolve()
    fixed = Path(run["fixed"]).resolve() if run.get("fixed") else target
    mode, lang = run.get("mode", "audit"), run.get("lang", "vi")
    if mode not in ("audit", "fix"):
        errors.append(f"run.json: mode must be audit or fix, not {mode!r}")
    if not target.is_dir():
        errors.append(f"run.json: target {target} is not a folder")
    if lang not in LANGS:
        errors.append(f"run.json: lang must be one of {', '.join(LANGS)}, not {lang!r}")
    if mode == "fix" and run.get("fixed") and fixed == target:
        errors.append("run.json: fixed equals target; fixes always go to a copy under the run folder")
    groups, items = load_catalogue(catalogue_path)
    parts_dir = out / "parts"
    parts = {p.name: p for p in sorted(parts_dir.glob("*.json"))} if parts_dir.is_dir() else {}
    redos = {}  # the redo rule moves a part to superseded/ as <part>.<n>.json
    for p in (parts_dir / "superseded").glob("*.json"):
        if m := re.match(r"^(.+)\.(\d+)\.json$", p.name):
            redos[m.group(1)] = redos.get(m.group(1), 0) + 1
    for stem, n in sorted(redos.items()):
        if n > 2:
            errors.append(f"{stem}.json: redo cap reached ({n} copies in parts/superseded/); give the user the ERROR lines")
    data = {"run": run, "groups": groups, "items": items, "units": [], "tier": None, "results": {},
            "extras": {}, "findings": [], "approval": None, "fixes": [], "reaudit": {},
            "regression": None, "walkthrough": None, "preservation": [], "lint_regression": [],
            "limits": [], "agents": {}, "flow": None}

    def part(name):
        return load_json(parts[name], errors) if name in parts else None

    def family(prefix):
        return [(n, load_json(p, errors)) for n, p in parts.items() if n.startswith(prefix)]

    early_approval = load_json(parts["approval.json"], []) if "approval.json" in parts else None
    accepted_parts = {str(a).split(":", 1)[0].strip() for a in (early_approval or {}).get("accepted_limits") or []}

    def note_limits(name, obj):
        if isinstance(obj, dict):
            for lim in obj.get("limits") or []:
                data["limits"].append(f"{name}: {lim}")
            if obj.get("status") != "ok" and name not in accepted_parts:
                pending.append(f"{name}: status {obj.get('status')!r} ({obj.get('error') or 'no reason given'});"
                               " redo the role, or record the user's acceptance of its limits in approval.json")

    def agent_of(name, obj):
        if not obj.get("agent"):
            errors.append(f"{name}: no agent name; the independence checks need it")
            return f"<unnamed {name}>"
        return obj["agent"]

    # inventory
    inv = part("inventory.json")
    if not inv:
        pending.append("parts/inventory.json (run scripts/skill_lint.py)")
    data["inventory"] = inv
    if inv and target.is_dir() and inv.get("snapshot") != current_snapshot(target):
        errors.append("target changed since parts/inventory.json was written; start a new run folder (step 1)")

    # units + tier
    up = part("units.json")
    note_limits("units.json", up)
    units = {}
    if up is None:
        pending.append("parts/units.json (analyzer)")
    else:
        tier = up.get("tier") or {}
        if tier.get("value") not in TIERS:
            errors.append("units.json: tier.value must be T1, T2 or T3")
        check_evidence(tier.get("evidence"), target, "units.json tier", errors, quotes)
        data["tier"] = tier
        for u in up.get("units") or []:
            uid = u.get("id")
            if not uid or uid in units:
                errors.append(f"units.json: missing or duplicate unit id {uid!r}")
                continue
            if u.get("kind") not in KINDS:
                errors.append(f"units.json: unit {uid} has kind {u.get('kind')!r}")
            if u.get("parent") and u["parent"] not in {x.get("id") for x in up["units"]}:
                errors.append(f"units.json: unit {uid} has unknown parent {u['parent']}")
            msg = None
            f = (target / str(u.get("path", ""))).resolve()
            if not f.is_file():
                msg = "file not found"
            elif isinstance(u.get("line"), int) and u["line"] > len(f.read_text(encoding="utf-8-sig", errors="replace").splitlines()) + 1:
                msg = "line beyond the end of the file"
            if msg:
                errors.append(f"units.json: unit {uid} ({u.get('path')}:{u.get('line')}): {msg}")
            for field, val in (u.get("card") or {}).items():
                vals = val if isinstance(val, list) else [val]
                evs = [v for v in vals if isinstance(v, dict) and v.get("quote")]
                check_evidence(evs, target, f"units.json {uid}.card.{field}", errors, quotes,
                               default_path=u.get("path"), required=False)
            units[uid] = u
        data["units"] = list(units.values())
        kinds = {u.get("kind") for u in units.values()}
        if "skill" not in kinds:
            errors.append("units.json: no unit of kind skill")
    tier_value = (data["tier"] or {}).get("value")

    # units verifier: tier and coverage are checked by a second agent before anything depends on them
    vu = part("verify-units.json")
    if up is not None:
        if vu is None:
            pending.append("parts/verify-units.json (units verifier)")
        else:
            note_limits("verify-units.json", vu)
            vagent = agent_of("verify-units.json", vu)
            if vagent == up.get("agent"):
                errors.append("verify-units.json: written by the analyzer; the check must be independent")
            t = vu.get("tier") or {}
            check_evidence(t.get("evidence"), target, "verify-units.json tier", errors, quotes)
            if t.get("outcome") == "overturned":
                if t.get("value") not in TIERS:
                    errors.append("verify-units.json: an overturned tier needs value T1, T2 or T3")
                rulings = [(n, j["tier_ruling"]) for n, j in family("judge-") if j and j.get("tier_ruling")]
                if rulings:
                    check_evidence(rulings[0][1].get("evidence"), target, f"{rulings[0][0]} tier_ruling", errors, quotes)
                if rulings and rulings[0][1].get("value") in TIERS:
                    tier_value = rulings[0][1]["value"]
                    data["tier_final"] = dict(rulings[0][1], dispute=t)
                else:
                    pending.append(f"tier dispute: analyzer {tier_value}, units verifier {t.get('value')}; needs a judge tier_ruling")
            elif t.get("outcome") != "confirmed":
                errors.append("verify-units.json: tier.outcome must be confirmed or overturned")
            for m in vu.get("missing_units") or []:
                errors.append(f"verify-units.json: missing unit {m.get('kind')} at {m.get('path')}:{m.get('line')}"
                              " — move units.json and verify-units.json to parts/superseded/, redo the analyzer with it,"
                              " then the units verifier (SKILL.md step 3)")
            for r in vu.get("reference_files") or []:
                check_evidence(r.get("evidence"), target, f"verify-units.json reference file {r.get('path')}", errors, quotes)
            if inv:
                covered = {u.get("path") for u in units.values() if u.get("kind") == "file"}
                for f in inv.get("files", []):
                    if f["path"].endswith(".md") and f["path"] not in covered:
                        errors.append(f"coverage: {f['path']} has no file unit")

    # flow map: what each step loads; required only by a checklist that has WF-13 (older runs pin one without it)
    fp_ = part("flow.json")
    if fp_ is None:
        if units and "WF-13" in items:
            pending.append("parts/flow.json (flow mapper)")
    elif units and inv:
        note_limits("flow.json", fp_)
        agent_of("flow.json", fp_)
        files = {f["path"]: f["lines"] for f in inv["files"] if "lines" in f}
        data["flow"], flow_errors = sibling("flow_load").build(
            fp_, units, files, lambda evs, where: check_evidence(evs, target, where, errors, quotes))
        errors += flow_errors

    # expected pairs: item x unit of the item's scope; below-tier items are NA automatically
    expected, auto = {}, {}
    for it in items.values():
        for u in units.values():
            if u.get("kind") != it["scope"]:
                continue
            key = pair_key(it["id"], u["id"])
            if tier_value in TIERS and TIERS.index(it["tier"]) > TIERS.index(tier_value):
                auto[key] = {"item": it["id"], "unit": u["id"], "verdict": "NA", "auto": "tier",
                             "reason": f"required from {it['tier']}; target is {tier_value}", "evidence": []}
            elif it["mechanical"] and inv:
                auto[key] = mechanical_result(it, u, inv)
            else:
                expected[key] = (it, u)

    # audit parts
    audits = family("audit-")
    if units and not audits:
        pending.append("parts/audit-*.json (auditors)")
    results, extras, audit_owner = {}, {}, {}
    for name, ap in audits:
        if not ap:
            continue
        note_limits(name, ap)
        agent = agent_of(name, ap)
        data["agents"][name] = agent
        for r in ap.get("results") or []:
            key = pair_key(r.get("item"), r.get("unit"))
            it, u = items.get(r.get("item")), units.get(r.get("unit"))
            where = f"{name} {key}"
            if not it or not u:
                errors.append(f"{where}: unknown item or unit")
                continue
            if u.get("kind") != it["scope"]:
                errors.append(f"{where}: item scope {it['scope']} does not match unit kind {u.get('kind')}")
                continue
            if key in auto:
                warnings.append(f"{where}: pair is filled by the script ({auto[key]['auto']}); the auditor's result is ignored")
                continue
            if key in results:
                errors.append(f"{where}: duplicate result (also in {audit_owner[key]})")
                continue
            if it["id"] == "WF-13" and data["flow"] and agent == data["flow"]["agent"]:
                errors.append(f"{where}: auditor {agent} wrote the flow map; the check must be independent")
            validate_result(r, where, target, errors, quotes, u.get("path"))
            results[key] = dict(r, audited_by=agent, part=name)
            audit_owner[key] = name
        if name == "audit-walk.json" and not str(ap.get("scenario") or "").strip():
            errors.append("audit-walk.json: needs the scenario it followed; step 9 reuses it")
        stem = name[len("audit-"):-len(".json")]
        for i, x in enumerate(ap.get("extras") or [], 1):
            xid = f"X-{stem}-{i:02d}"  # stable per part: a verifier can name it before the others finish
            where = f"{name} extra {i} ({xid})"
            if not x.get("title") or not x.get("reason"):
                errors.append(f"{where}: needs title and reason")
            check_evidence(x.get("evidence"), target, where, errors, quotes)
            extras[xid] = dict(x, id=xid, audited_by=agent, part=name, status="unverified")
    if audits and "audit-walk.json" not in parts:
        pending.append("parts/audit-walk.json (walkthrough on the original)")
    missing = [k for k in expected if k not in results]
    if audits and missing:
        pending.append(f"{len(missing)} item x unit pairs have no audit result: {', '.join(missing)}")
    for key, r in auto.items():
        results.setdefault(key, r)

    # verification
    verifies = [(n, v) for n, v in family("verify-") if n != "verify-units.json"]
    disputes = {}
    if audits and not verifies:
        pending.append("parts/verify-*.json (verifiers, one per audit part)")
    verified_parts = set()
    for name, vp in verifies:
        if not vp:
            continue
        note_limits(name, vp)
        agent = agent_of(name, vp)
        ap_name = vp.get("audit_part")
        if ap_name not in data["agents"]:
            errors.append(f"{name}: audit_part {ap_name!r} is not an audit part")
            continue
        if agent == data["agents"][ap_name]:
            errors.append(f"{name}: verifier {agent} is the auditor of {ap_name}; review must be independent")
        verified_parts.add(ap_name)
        own = {k for k, r in results.items() if r.get("part") == ap_name}
        seen = set()
        for key in vp.get("confirmed") or []:
            if key not in own:
                errors.append(f"{name}: confirmed {key} is not a result of {ap_name}")
                continue
            seen.add(key)
            results[key].update(verification="confirmed", verified_by=agent)
        for o in vp.get("overturned") or []:
            key = o.get("pair")
            if key not in own:
                errors.append(f"{name}: overturned {key} is not a result of {ap_name}")
                continue
            seen.add(key)
            where = f"{name} overturned {key}"
            if o.get("verdict") not in VERDICTS or not o.get("reason"):
                errors.append(f"{where}: needs verdict OK|NG|NA and reason")
            check_evidence(o.get("evidence"), target, where, errors, quotes, units.get(key.split("@")[1], {}).get("path"))
            results[key].update(verification="overturned", verified_by=agent, verifier_verdict=o.get("verdict"),
                                verifier_reason=o.get("reason"), verifier_evidence=o.get("evidence") or [])
            disputes[key] = (results[key]["audited_by"], agent)
        for key in sorted(own - seen):
            errors.append(f"{name}: result {key} of {ap_name} was neither confirmed nor overturned")
        for x in vp.get("extras") or []:
            xid = x.get("id")
            if xid not in extras or extras[xid]["part"] != ap_name:
                errors.append(f"{name}: extra {xid!r} is not an extra of {ap_name}")
                continue
            if x.get("outcome") not in ("confirmed", "refuted"):
                errors.append(f"{name}: extra {xid} outcome must be confirmed or refuted")
                continue
            extras[xid].update(status=x["outcome"], verified_by=agent, verifier_reason=x.get("reason"))
            if x["outcome"] == "refuted":
                check_evidence(x.get("evidence"), target, f"{name} extra {xid}", errors, quotes)
                disputes[xid] = (extras[xid]["audited_by"], agent)
        for xid, x in extras.items():
            if x["part"] == ap_name and x["status"] == "unverified":
                errors.append(f"{name}: extra {xid} of {ap_name} has no outcome")
    for ap_name in data["agents"]:
        if verifies and ap_name not in verified_parts:
            pending.append(f"no verify part for {ap_name}")

    # judge rulings for every dispute
    judges = family("judge-")
    ruled = set()
    for name, jp in judges:
        if not jp:
            continue
        note_limits(name, jp)
        agent = agent_of(name, jp)
        for r in jp.get("rulings") or []:
            key = r.get("pair")
            if key not in disputes or key not in results:
                errors.append(f"{name}: ruling for {key} which is not a disputed pair")
                continue
            if agent in disputes[key]:
                errors.append(f"{name}: judge {agent} already audited or verified {key}")
            if r.get("verdict") not in VERDICTS or not r.get("reason"):
                errors.append(f"{name} ruling {key}: needs verdict and reason")
            check_evidence(r.get("evidence"), target, f"{name} ruling {key}", errors, quotes,
                           units.get(key.split("@")[1], {}).get("path"))
            results[key].update(judged_by=agent, judge_verdict=r.get("verdict"), judge_reason=r.get("reason"),
                                judge_evidence=r.get("evidence") or [])
            ruled.add(key)
        for r in jp.get("extra_rulings") or []:
            xid = r.get("id")
            if xid not in disputes or xid not in extras:
                errors.append(f"{name}: extra ruling for {xid} which is not a disputed extra")
                continue
            if agent in disputes[xid]:
                errors.append(f"{name}: judge {agent} already audited or verified {xid}")
            if r.get("outcome") not in ("confirmed", "refuted"):
                errors.append(f"{name}: extra ruling {xid} outcome must be confirmed or refuted")
                continue
            check_evidence(r.get("evidence"), target, f"{name} extra ruling {xid}", errors, quotes)
            extras[xid].update(status=r["outcome"], judged_by=agent, judge_reason=r.get("reason"))
            ruled.add(xid)
    for key in disputes:
        if key not in ruled:
            pending.append(f"dispute {key} has no judge ruling")

    for key, r in results.items():
        r["final"] = r.get("judge_verdict") or r.get("verifier_verdict") or r.get("verdict")
        r["final_evidence"] = r.get("judge_evidence") or r.get("verifier_evidence") or r.get("evidence") or []
        r["final_reason"] = r.get("judge_reason") or r.get("verifier_reason") or r.get("reason")
    data["results"], data["extras"] = results, extras

    # recommend
    ng_pairs = {k for k, r in results.items() if r["final"] == "NG"}
    open_extras = {x for x, e in extras.items() if e["status"] == "confirmed"}
    rp = part("recommend.json")
    note_limits("recommend.json", rp)
    findings = []
    if rp is None:
        if ng_pairs or open_extras:
            pending.append("parts/recommend.json (recommender)")
    else:
        covered_pairs, covered_extras, ids = set(), set(), set()
        for f in rp.get("findings") or []:
            fid, where = f.get("id"), f"recommend.json {f.get('id')}"
            if not fid or fid in ids:
                errors.append(f"{where}: missing or duplicate finding id")
                continue
            ids.add(fid)
            for fld in ("title", "problem", "cause", "solution"):
                if not f.get(fld):
                    errors.append(f"{where}: {fld} is empty")
            if f.get("priority") not in PRIORITIES:
                errors.append(f"{where}: priority must be P1, P2 or P3")
            for key in f.get("pairs") or []:
                if key not in ng_pairs:
                    errors.append(f"{where}: {key} is not a final NG result")
                covered_pairs.add(key)
            for xid in f.get("extras") or []:
                if xid not in open_extras:
                    errors.append(f"{where}: {xid} is not a confirmed extra finding")
                covered_extras.add(xid)
            for fid_ in f.get("repairs") or []:
                if fid_ not in ids and fid_ not in {g.get("id") for g in rp.get("findings") or []}:
                    errors.append(f"{where}: repairs unknown finding {fid_}")
            if not f.get("pairs") and not f.get("extras") and not f.get("repairs") and not f.get("qa"):
                errors.append(f"{where}: cites no NG result, extra finding, repaired finding or QA entry")
            findings.append(dict(f, status="open"))
        for key in sorted(ng_pairs - covered_pairs):
            errors.append(f"recommend.json: NG result {key} is covered by no finding")
        for xid in sorted(open_extras - covered_extras):
            errors.append(f"recommend.json: extra finding {xid} is covered by no finding")
    data["findings"] = findings
    by_id = {f["id"]: f for f in findings}

    # approval, fixes, after-fix verification (fix mode)
    approval = part("approval.json")
    data["approval"] = approval
    approved = set()
    if mode == "fix" and findings and not (approval and ("approved" in approval or "rejected" in approval)):
        pending.append("parts/approval.json (the user's approval of findings)")
    if approval is not None and ("approved" in approval or "rejected" in approval):
        approved = set(approval.get("approved") or [])
        rejected = {r.get("id"): r.get("reason") for r in approval.get("rejected") or []}
        if not approval.get("by"):
            errors.append("approval.json: 'by' is empty (who approved?)")
        for fid in approved | set(rejected):
            if fid not in by_id:
                errors.append(f"approval.json: unknown finding {fid}")
        for fid in approved & set(rejected):
            errors.append(f"approval.json: {fid} is both approved and rejected")
        for fid in set(by_id) - approved - set(rejected):
            errors.append(f"approval.json: finding {fid} is neither approved nor rejected")
        for fid, reason in rejected.items():
            if fid in by_id:
                by_id[fid].update(status="rejected", rejected_reason=reason)
        for fid in approved & set(by_id):
            by_id[fid]["status"] = "approved"

    fixers, not_applied, fix_parts = {}, {}, {}
    for name, fp in family("fix-"):
        if not fp:
            continue
        note_limits(name, fp)
        agent = agent_of(name, fp)
        for na in fp.get("not_applied") or []:
            fid = na.get("finding")
            if fid not in approved or not na.get("reason"):
                errors.append(f"{name}: not_applied entry {fid!r} needs an approved finding and a reason")
                continue
            not_applied[fid] = na["reason"]
        for c in fp.get("changes") or []:
            fid = c.get("finding")
            if fid not in approved:
                errors.append(f"{name}: change for {fid} which is not an approved finding")
                continue
            if not c.get("path") or not c.get("summary"):
                errors.append(f"{name}: a change for {fid} needs path and summary")
            fixers.setdefault(fid, set()).add(agent)
            rnd = fp.get("round", 1)
            other = fix_parts.setdefault((fid, rnd), name)
            if other != name:
                errors.append(f"{name}: {fid} is also changed by {other} in round {rnd}; each finding has one fixer")
            data["fixes"].append(dict(c, agent=agent, part=name))
    # a finding counts as not applied only when no fixer changed anything for it
    not_applied = {fid: why for fid, why in not_applied.items() if fid not in fixers}
    for fid, why in not_applied.items():
        if fid in by_id:
            by_id[fid].update(status="not_applied", not_applied_reason=why)
    if mode == "fix" and approved:
        for fid in sorted(approved):
            if fid not in fixers and fid not in not_applied:
                (pending if not family("fix-") else errors).append(f"approved finding {fid} has no change and no not_applied entry in any fix part")
    data["not_applied"] = not_applied
    changed_files = None
    if data["fixes"]:
        diff = out / "fix.diff"
        if not diff.is_file():
            pending.append("fix.diff (write it with git diff --no-index, step 8)")
        else:
            changed_files = set()
            for line in diff.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("+++ ") or line.startswith("--- "):
                    pth = line[4:].rstrip("\t\r\n")
                    if len(pth) > 1 and pth[0] == pth[-1] == '"':  # git C-quotes a path holding a backslash
                        pth = codecs.escape_decode(pth[1:-1].encode("utf-8"))[0].decode("utf-8", "replace")
                    pth = pth.replace("\\", "/")
                    if pth[:2] in ("a/", "b/"):
                        try:  # resolved inside the folder run.json names; else fall back to the name markers
                            changed_files.add(Path(pth[2:]).resolve().relative_to(fixed if line.startswith("+++ ") else target).as_posix())
                            continue
                        except ValueError:
                            pass
                    # the bare folder name can also sit in the run folder's path (output/<target-name>/)
                    marker = f"/fixed/{fixed.name}/" if line.startswith("+++ ") else f"/{target.parent.name}/{target.name}/"
                    if marker in pth:
                        changed_files.add(pth.split(marker, 1)[1])
                    elif line.startswith("--- ") and pth.startswith(f"a/{target.name}/"):
                        changed_files.add(pth[len(f"a/{target.name}/"):])  # target given as a bare relative name

    inv_after = part("inventory-after.json")
    if inv and inv_after:
        for check, count in LINT_COUNTS.items():
            before, after = count(inv["checks"][check]), count(inv_after["checks"][check])
            if after > before:
                data["lint_regression"].append(f"{check}: {before} -> {after}")
                errors.append(f"lint regression after fix: {check} problems {before} -> {after}")
    elif mode == "fix" and data["fixes"]:
        pending.append("parts/inventory-after.json (run skill_lint.py on the fixed copy)")

    reauditors = set()
    for name, rp_ in family("reaudit-"):
        if not rp_:
            continue
        note_limits(name, rp_)
        agent = agent_of(name, rp_)
        reauditors.add(agent)
        for c in rp_.get("checks") or []:
            fid = c.get("finding")
            where = f"{name} {fid}"
            rnd = c.get("round", rp_.get("round", 1))
            if fid in data["reaudit"] and data["reaudit"][fid].get("round", 1) > rnd:
                continue  # a later round already checked this finding
            if fid not in approved:
                errors.append(f"{where}: not an approved finding")
                continue
            if agent in fixers.get(fid, set()):
                errors.append(f"{where}: re-auditor {agent} also fixed it; the check must be independent")
            if c.get("verdict") not in ("OK", "NG") or not c.get("reason"):
                errors.append(f"{where}: needs verdict OK|NG and reason")
            check_evidence(c.get("evidence"), fixed, where, errors, quotes)
            data["reaudit"][fid] = dict(c, checked_by=agent, round=rnd)
    if data["fixes"]:
        for fid in sorted(approved - set(data["reaudit"]) - set(not_applied)):
            pending.append(f"approved finding {fid} has no re-audit check")

    all_fixers = set().union(*fixers.values()) if fixers else set()
    for key in ("regression", "walkthrough"):
        qp = part(f"{key}.json")
        if qp is None:
            if data["fixes"]:
                pending.append(f"parts/{key}.json")
            continue
        note_limits(f"{key}.json", qp)
        if qp.get("verdict") not in ("OK", "NG"):
            errors.append(f"{key}.json: verdict must be OK or NG")
        qagent = agent_of(f"{key}.json", qp)
        if qagent in all_fixers:
            errors.append(f"{key}.json: written by a fixer; the check must be independent")
        if key == "regression" and qagent in reauditors:
            errors.append("regression.json: written by a reauditor; the check must be independent")
        if key == "walkthrough" and qp.get("verdict") == "OK" and not qp.get("trace"):
            errors.append("walkthrough.json: an OK verdict needs a trace with one entry per step it followed")
        if key == "regression" and changed_files is not None:
            mapped = {h.get("path") for h in qp.get("hunks") or [] if h.get("finding") in approved}
            mapped |= {u.get("path") for u in qp.get("unmapped_changes") or [] if isinstance(u, dict)}
            for f in sorted(changed_files - mapped):
                errors.append(f"regression.json: changed file {f} is neither mapped to an approved finding in hunks nor listed in unmapped_changes")
        for lst in ("breaks", "unmapped_changes", "lost_logic", "conflicts"):
            base = target if lst == "lost_logic" else fixed  # removed text is quoted from the original
            for i, b in enumerate(qp.get(lst) or [], 1):
                if isinstance(b, dict):
                    check_evidence(b.get("evidence"), base, f"{key}.json {lst} {i}", errors, quotes, required=False)
        data[key] = qp

    # preservation: OK evidence from the original should survive in the fixed copy
    if data["fixes"] and fixed != target:
        for key, r in results.items():
            if r["final"] != "OK":
                continue
            for ev in r["final_evidence"]:
                if isinstance(ev, dict) and ev.get("path") and ev.get("quote"):
                    if quotes.find(fixed, ev["path"], ev["quote"], None):
                        data["preservation"].append(f"{key}: \"{cell(ev['quote'], 80)}\" no longer in {ev['path']}")

    errors, pending = [step_tag(e) for e in errors], [step_tag(p) for p in pending]
    data["errors"], data["pending"], data["warnings"] = errors, pending, warnings
    data["gate"] = gate(data, mode, ng_pairs, open_extras, approved)
    return data


def mechanical_result(it, unit, inv):
    """Decide a mechanical item from the lint inventory, limited to the unit's skill folder."""
    folder = str(Path(unit.get("path", "SKILL.md")).parent.as_posix())
    prefix = "" if folder in ("", ".") else folder + "/"
    evidence = []
    for check in it["mechanical"]:
        c = inv["checks"].get(check)
        if c is None:
            continue
        for key, val in c.items():
            if key in ("status", "unresolved", "external", "cross_skill"):
                continue
            for hit in val if isinstance(val, list) else []:
                path = hit if isinstance(hit, str) else hit.get("path", "")
                if path.startswith(prefix) or path == ".":
                    detail = "" if isinstance(hit, str) else hit.get("message") or hit.get("ref") or hit.get("match") or hit.get("pattern", "")
                    evidence.append({"lint": f"{check}.{key}", "path": path,
                                     "line": None if isinstance(hit, str) else hit.get("line"), "detail": detail})
    verdict = "NG" if evidence else "OK"
    if not evidence:
        evidence = [{"lint": ",".join(it["mechanical"]), "path": unit.get("path"), "line": None, "detail": "no problem found"}]
    return {"item": it["id"], "unit": unit["id"], "verdict": verdict, "auto": "lint",
            "reason": f"skill_lint: {len(evidence) if verdict == 'NG' else 0} problem(s) in {', '.join(it['mechanical'])}",
            "evidence": evidence, "verification": "mechanical", "audited_by": "skill_lint"}


def validate_result(r, where, base, errors, quotes, default_path):
    v = r.get("verdict")
    if v not in VERDICTS:
        errors.append(f"{where}: verdict must be OK, NG or NA, not {v!r}")
        return
    if not r.get("reason"):
        errors.append(f"{where}: reason is empty")
    check_evidence(r.get("evidence"), base, where, errors, quotes, default_path)


def gate(data, mode, ng_pairs, open_extras, approved):
    if data["errors"]:
        return {"result": "INVALID", "reasons": [f"{len(data['errors'])} validation error(s)"]}
    if data["pending"]:
        return {"result": "INCOMPLETE", "reasons": data["pending"][:5]}
    unverified = [k for k, r in data["results"].items()
                  if r.get("auto") is None and r.get("verification") not in ("confirmed", "overturned")]
    if unverified:
        return {"result": "INCOMPLETE", "reasons": [f"{len(unverified)} result(s) not verified"]}
    if mode == "audit" or not data["findings"] or not (data["approval"] or {}).get("approved") and not (data["approval"] or {}).get("rejected"):
        if not ng_pairs and not open_extras:
            return {"result": "PASS", "reasons": ["no NG result and no confirmed extra finding"]}
        why = [f"{len(ng_pairs)} NG result(s), {len(open_extras)} extra finding(s) open"]
        if mode == "fix":
            why.append("awaiting the user's approval of findings (step 7)")
        return {"result": "FAIL", "reasons": why}
    reasons = [f"{fid} approved but not applied: {why}" for fid, why in sorted(data.get("not_applied", {}).items())]
    for fid in sorted(approved - set(data.get("not_applied", {}))):
        c = data["reaudit"].get(fid)
        if not c or c.get("verdict") != "OK":
            reasons.append(f"{fid} not confirmed fixed by an independent re-audit")
    for key in ("regression", "walkthrough"):
        if (data.get(key) or {}).get("verdict") != "OK":
            reasons.append(f"{key} check is not OK")
    if data["lint_regression"]:
        reasons.append("lint regression after fix")
    for fid, f in ((f["id"], f) for f in data["findings"]):
        if fid in approved and data["reaudit"].get(fid, {}).get("verdict") == "OK":
            f["status"] = "fixed"
    if reasons:
        return {"result": "FAIL", "reasons": reasons}
    rejected = [f["id"] for f in data["findings"] if f["status"] == "rejected"]
    note = f"; {len(rejected)} finding(s) not applied by the user's decision: {', '.join(rejected)}" if rejected else ""
    return {"result": "PASS", "reasons": [f"every approved finding fixed and independently re-checked{note}"]}


# ---------------------------------------------------------------- render

LABELS = {
    "vi": {"title": "Báo cáo audit skill", "target": "Target", "snapshot": "Snapshot", "date": "Ngày",
           "mode": "Chế độ", "tier": "Độ phức tạp", "units": "Đơn vị audit", "items": "Hạng mục checklist",
           "s1": "1. Kết luận", "s2": "2. Độ phức tạp và kiến trúc phù hợp", "s3": "3. Tổng hợp theo tầng",
           "s4": "4. Tổng hợp theo tiêu chí CCAR-F", "s5": "5. Đề xuất cải thiện (Recommend)",
           "s6": "6. Checklist chi tiết", "s7": "7. Ma trận step × hạng mục", "s8": "8. Phát hiện ngoài checklist",
           "s9": "9. Kiểm tra sau cải tiến (Quality Verification)", "s10": "10. Lỗi kiểm tra, việc còn thiếu, giới hạn",
           "group": "Nhóm", "criterion": "Tiêu chí", "item": "Hạng mục", "unit": "Đơn vị", "result": "Kết quả",
           "reason": "Lý do", "evidence": "Bằng chứng", "verified": "Xác minh", "after": "Sau sửa",
           "open": "NG còn mở", "priority": "Ưu tiên", "problem": "Vấn đề", "cause": "Nguyên nhân",
           "solution": "Giải pháp", "scope": "Phạm vi", "status": "Trạng thái", "step": "Step",
           "none": "Không có.", "before": "Trước sửa", "items_col": "Hạng mục",
           "summary_step": "Theo step: OK {ok}, NG {ng}, NA {na} (chi tiết ở mục 7).",
           "recommended": "Kiến trúc đề xuất"},
    "en": {"title": "Skill audit report", "target": "Target", "snapshot": "Snapshot", "date": "Date",
           "mode": "Mode", "tier": "Complexity", "units": "Audit units", "items": "Checklist items",
           "s1": "1. Conclusion", "s2": "2. Complexity and fitting architecture", "s3": "3. Summary by level",
           "s4": "4. Summary by CCAR-F criterion", "s5": "5. Recommendations",
           "s6": "6. Detailed checklist", "s7": "7. Step × item matrix", "s8": "8. Findings outside the checklist",
           "s9": "9. Quality verification after the fix", "s10": "10. Validation errors, pending work, limits",
           "group": "Group", "criterion": "Criterion", "item": "Item", "unit": "Unit", "result": "Result",
           "reason": "Reason", "evidence": "Evidence", "verified": "Verified", "after": "After fix",
           "open": "NG open", "priority": "Priority", "problem": "Problem", "cause": "Cause",
           "solution": "Solution", "scope": "Scope", "status": "Status", "step": "Step",
           "none": "None.", "before": "Before fix", "items_col": "Items",
           "summary_step": "Per step: OK {ok}, NG {ng}, NA {na} (details in section 7).",
           "recommended": "Recommended architecture"},
}


def render(data) -> str:
    run, items, groups = data["run"], data["items"], data["groups"]
    lang = run.get("lang", "vi") if run.get("lang") in LABELS else "vi"
    T = LABELS[lang]
    units = {u["id"]: u for u in data["units"]}
    results = data["results"]
    fixed_ids = {f["id"] for f in data["findings"] if f["status"] == "fixed"}
    pair_finding = {}
    for f in data["findings"]:
        for key in f.get("pairs") or []:
            pair_finding.setdefault(key, []).append(f["id"])

    def after_of(key):
        fids = pair_finding.get(key, [])
        if not fids:
            return ""
        return "OK" if all(fid in fixed_ids for fid in fids) else ("NG" if data["reaudit"] else "")

    def counts(keys):
        c = {"OK": 0, "NG": 0, "NA": 0}
        for k in keys:
            c[results[k]["final"]] = c.get(results[k]["final"], 0) + 1
        return c

    lines = [f"# {T['title']}: {Path(run.get('target', '?')).name}", ""]
    inv = data.get("inventory") or {}
    tier = data.get("tier") or {}
    per_kind = ", ".join(f"{k} {sum(1 for u in units.values() if u.get('kind') == k)}" for k in KINDS)
    lines += ["| | |", "|---|---|",
              f"| {T['target']} | `{run.get('target', '?')}` |",
              f"| {T['snapshot']} | `{(inv.get('snapshot') or '?')[:12]}` |",
              f"| {T['date']} | {run.get('date', '?')} |",
              f"| {T['mode']} | {run.get('mode', 'audit')} |",
              f"| {T['tier']} | {tier.get('value', '?')} |",
              f"| {T['units']} | {len(units)} ({per_kind}) |",
              f"| {T['items']} | {len(items)} / {len(groups)} |", ""]

    g = data["gate"]
    all_keys = list(results)
    c_all = counts(all_keys)
    lines += [f"## {T['s1']}", "", f"**{g['result']}** — {'; '.join(g['reasons'])}", "",
              f"| | OK | NG | NA |", "|---|---|---|---|",
              f"| {T['before']} | {c_all['OK']} | {c_all['NG']} | {c_all['NA']} |"]
    if data["reaudit"]:
        open_after = sum(1 for k in all_keys if results[k]["final"] == "NG" and after_of(k) != "OK")
        lines.append(f"| {T['after']} | {c_all['OK'] + c_all['NG'] - open_after} | {open_after} | {c_all['NA']} |")
    p1 = [f for f in data["findings"] if f.get("priority") == "P1"]
    if p1:
        lines += ["", "P1: " + "; ".join(f"{f['id']} {cell(f.get('title'), 90)}" for f in p1)]
    lines.append("")

    lines += [f"## {T['s2']}", "", f"**{tier.get('value', '?')}** — {cell(tier.get('reason'), 600)}", ""]
    if tier.get("recommended_architecture"):
        lines += [f"{T['recommended']}: {cell(tier['recommended_architecture'], 800)}", ""]
    for ev in tier.get("evidence") or []:
        lines.append(f"- {ev_text([ev], 200)}")
    lines.append("")
    if data["flow"]:
        lines += sibling("flow_load").render(data["flow"], lang)

    lines += [f"## {T['s3']}", "", f"| {T['group']} | OK | NG | NA | {T['open']} |", "|---|---|---|---|---|"]
    for code, title in groups.items():
        keys = [k for k in all_keys if items.get(results[k]["item"], {}).get("group") == code]
        c = counts(keys)
        still = sum(1 for k in keys if results[k]["final"] == "NG" and after_of(k) != "OK")
        lines.append(f"| {code} {cell(title, 60)} | {c['OK']} | {c['NG']} | {c['NA']} | {still} |")
    lines.append("")

    lines += [f"## {T['s4']}", "", f"| {T['criterion']} | {T['items_col']} | OK | NG | NA |", "|---|---|---|---|---|"]
    for code, (en, vi) in CRITERIA.items():
        ids = [i for i, it in items.items() if code in it["criteria"]]
        keys = [k for k in all_keys if results[k]["item"] in ids]
        c = counts(keys)
        label = f"{code} {en}" + (f" — {vi}" if lang == "vi" else "")
        lines.append(f"| {label} | {', '.join(ids)} | {c['OK']} | {c['NG']} | {c['NA']} |")
    lines.append("")

    lines += [f"## {T['s5']}", ""]
    if data["findings"]:
        lines += [f"| ID | {T['priority']} | {T['problem']} | {T['cause']} | {T['solution']} | {T['scope']} | {T['status']} |",
                  "|---|---|---|---|---|---|---|"]
        for f in sorted(data["findings"], key=lambda f: (f.get("priority", "P9"), f["id"])):
            scope = ", ".join((f.get("pairs") or [])[:4] + (f.get("extras") or []))
            more = len(f.get("pairs") or []) - 4
            scope += f" (+{more})" if more > 0 else ""
            lines.append(f"| {f['id']} | {f.get('priority')} | **{cell(f.get('title'), 80)}** {cell(f.get('problem'), 260)} | "
                         f"{cell(f.get('cause'), 200)} | {cell(f.get('solution'), 300)} | {cell(scope, 120)} | {f['status']} |")
    else:
        lines.append(T["none"])
    lines.append("")

    lines += [f"## {T['s6']}", ""]
    for code, title in groups.items():
        lines += [f"### {code} {title}", "",
                  f"| ID | {T['item']} | {T['unit']} | {T['result']} | {T['reason']} | {T['evidence']} | {T['verified']} | {T['after']} |",
                  "|---|---|---|---|---|---|---|---|"]
        for iid, it in items.items():
            if it["group"] != code:
                continue
            keys = [k for k in all_keys if results[k]["item"] == iid]
            if it["scope"] == "step" and keys:
                c = counts(keys)
                lines.append(f"| {iid} | {cell(it['title'], 70)} | {len(keys)} step | "
                             f"{'NG' if c['NG'] else ('OK' if c['OK'] else 'NA')} | "
                             f"{T['summary_step'].format(ok=c['OK'], ng=c['NG'], na=c['NA'])} | | | |")
                keys = [k for k in keys if results[k]["final"] == "NG"]
            for k in keys:
                r = results[k]
                ver = r.get("verification") or r.get("auto") or ""
                if r.get("judged_by"):
                    ver = f"judge ({r['judged_by']})"
                lines.append(f"| {iid} | {cell(it['title'], 70)} | {cell(units.get(r['unit'], {}).get('title', r['unit']), 50)} | "
                             f"{r['final']} | {cell(r['final_reason'], 220)} | {ev_text(r['final_evidence'])} | {cell(ver, 40)} | {after_of(k)} |")
            if not keys and it["scope"] != "step":
                lines.append(f"| {iid} | {cell(it['title'], 70)} | – | – | | | | |")
        lines.append("")

    step_items = [i for i, it in items.items() if it["scope"] == "step"]
    steps = [u for u in data["units"] if u.get("kind") == "step"]
    lines += [f"## {T['s7']}", ""]
    if steps and step_items:
        lines += [f"| {T['step']} | " + " | ".join(step_items) + " |", "|---|" + "---|" * len(step_items)]
        for u in steps:
            row = []
            for iid in step_items:
                r = results.get(pair_key(iid, u["id"]))
                v = r["final"] if r else "–"
                if r and v == "NG" and after_of(pair_key(iid, u["id"])) == "OK":
                    v = "NG→OK"
                row.append(v)
            lines.append(f"| {u['id']} {cell(u.get('title'), 50)} | " + " | ".join(row) + " |")
    else:
        lines.append(T["none"])
    lines.append("")

    lines += [f"## {T['s8']}", ""]
    if data["extras"]:
        lines += [f"| ID | {T['problem']} | {T['evidence']} | {T['status']} |", "|---|---|---|---|"]
        for xid, x in data["extras"].items():
            lines.append(f"| {xid} | **{cell(x.get('title'), 80)}** {cell(x.get('reason'), 220)} | {ev_text(x.get('evidence'))} | {x['status']} |")
    else:
        lines.append(T["none"])
    lines.append("")

    lines += [f"## {T['s9']}", ""]
    if data["reaudit"] or data.get("regression") or data.get("walkthrough"):
        if data["reaudit"]:
            lines += [f"| ID | {T['result']} | {T['reason']} | {T['evidence']} | {T['verified']} |", "|---|---|---|---|---|"]
            for fid, c in sorted(data["reaudit"].items()):
                lines.append(f"| {fid} | {c.get('verdict')} | {cell(c.get('reason'), 220)} | {ev_text(c.get('evidence'))} | {c.get('checked_by')} |")
            lines.append("")
        for key in ("regression", "walkthrough"):
            q = data.get(key)
            if q:
                lines.append(f"- **{key}**: {q.get('verdict')} — {cell(q.get('notes') or q.get('scenario'), 400)}")
                for b in (q.get("breaks") or []) + (q.get("conflicts") or []) + (q.get("lost_logic") or []) + (q.get("unmapped_changes") or []):
                    lines.append(f"  - {cell(b.get('problem') if isinstance(b, dict) else b, 300)} {ev_text(b.get('evidence') if isinstance(b, dict) else None)}")
        if data["lint_regression"]:
            lines.append(f"- lint: {'; '.join(data['lint_regression'])}")
        elif data.get("fixes"):
            lines.append("- lint: no new mechanical problem")
        for p in data["preservation"]:
            lines.append(f"- preservation: {p}")
    else:
        lines.append(T["none"])
    lines.append("")

    lines += [f"## {T['s10']}", ""]
    for label, items_ in (("error", data["errors"]), ("pending", data["pending"]),
                          ("warning", data["warnings"]), ("limit", data["limits"])):
        for e in items_:
            lines.append(f"- {label}: {cell(e, 400)}")
    if not (data["errors"] or data["pending"] or data["warnings"] or data["limits"]):
        lines.append(T["none"])
    return "\n".join(lines) + "\n"


def to_json(data):
    keep = {k: v for k, v in data.items() if k not in ("inventory", "items", "groups")}
    keep["results"] = list(data["results"].values())
    keep["extras"] = list(data["extras"].values())
    return json.dumps(keep, ensure_ascii=False, indent=1, default=sorted)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Merge, validate and render a skill audit run.")
    ap.add_argument("out_dir")
    ap.add_argument("--require-pass", action="store_true", help="exit 3 unless the gate is PASS")
    ap.add_argument("--no-write", action="store_true",
                    help="validate and print only; subagents checking their own part use this so they never collide")
    ap.add_argument("--criteria", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    out = Path(args.out_dir)
    if not (out / "run.json").is_file():
        print(f"error: {out / 'run.json'} not found", file=sys.stderr)
        return 2
    # the run pins its checklist: step 1 copies criteria.md into the run folder
    crit = Path(args.criteria) if args.criteria else (out / "criteria.md" if (out / "criteria.md").is_file() else CRITERIA_MD)
    data = merge(out, crit)
    if not args.no_write:
        (out / "findings.json").write_text(to_json(data), encoding="utf-8")
        (out / "report.md").write_text(render(data), encoding="utf-8")
        if data["flow"]:
            (out / "flow.md").write_text("\n".join(sibling("flow_load").render(data["flow"], data["run"].get("lang"))), encoding="utf-8")
    results = list(data["results"].values())
    c = {v: sum(1 for r in results if r["final"] == v) for v in VERDICTS}
    print(f"audit_report: {len(data['units'])} units, {len(results)} results "
          f"(OK {c['OK']}, NG {c['NG']}, NA {c['NA']}), {len(data['extras'])} extras, {len(data['findings'])} findings")
    if data["flow"]:
        lv = {k: [s["unit"] for s in data["flow"]["steps"] if s["level"] == k] for k in ("high", "medium")}
        print(f"  flow: high {len(lv['high'])} ({', '.join(lv['high'])}), medium {len(lv['medium'])} ({', '.join(lv['medium'])})")
    by_part = {}
    for xid, x in data["extras"].items():
        by_part.setdefault(x["part"], []).append(xid)
    for part_name, ids in sorted(by_part.items()):
        print(f"  EXTRAS {part_name}: {', '.join(ids)}")
    for e in data["errors"]:
        print(f"  ERROR {e}")
    for p in data["pending"]:
        print(f"  PENDING {p}")
    for w in data["warnings"]:
        print(f"  WARNING {w}")
    for p in data["preservation"]:
        print(f"  PRESERVATION {p}")
    print(f"  gate: {data['gate']['result']} — {'; '.join(data['gate']['reasons'])}")
    if not args.no_write:
        print(f"  written: {out / 'findings.json'}, {out / 'report.md'}")
    if data["errors"]:
        return 1
    if args.require_pass and data["gate"]["result"] != "PASS":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
