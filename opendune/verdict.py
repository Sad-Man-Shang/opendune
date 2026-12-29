"""The scorer is pure. Boolean True and integer 1 intentionally differ."""
import re
from .contracts import canonical, exact, facts, require
from .effects import inspect_trace, intent_findings


def classify(goal, claim, observed):
    exact(facts(observed), goal)
    exact(facts(claim), goal)
    conflicts = []
    for field in sorted(goal):
        g, s, o = (canonical(x[field]) for x in (goal, claim, observed))
        if g == s == o:
            continue
        if g == s:
            layer = "implementation"
        elif s == o:
            layer = "requirement"
        else:
            layer = "disagreement"
        conflicts.append({"field": field, "kind": layer, "goal": goal[field],
                          "requirement": claim[field], "observed": observed[field]})
    return conflicts


def preflight(plan, claims):
    if plan.spec["version"] == 2:
        conflicts = intent_findings(plan, claims)
        if conflicts:
            return {"verdict": "REJECT", "phase": "requirements", "findings": conflicts,
                    "checked": 0, "release_authorized": False}
    return None


def inspect_event(plan, claims, name, event):
    v2 = plan.spec["version"] == 2
    fields = ("case", "nonce", "observed")
    exact(event, fields + ("trace",) if v2 else fields)
    nonce = event["nonce"]
    require(event["case"] == name and type(nonce) is str and re.fullmatch("[0-9a-f]{32}", nonce),
            "wrong case or challenge")
    item = plan.cases[name]
    claim = claims["cases"][name]["goal"] if v2 else claims[name]
    findings = [{"case": name, **diff}
                for diff in classify(item["goal"], claim, event["observed"])]
    if v2:
        findings.extend(inspect_trace(name, item, event["trace"]))
    return findings


def score(plan, claims, events):
    rejected = preflight(plan, claims)
    if rejected:
        require(events == [], "unexpected dispatch for a rejected requirement")
        return rejected
    require(type(events) is list and len(events) == len(plan.cases), "missing observations")
    seen = set()
    findings = []
    for name, event in zip(plan.cases, events):
        findings.extend(inspect_event(plan, claims, name, event))
        require(event["nonce"] not in seen, "reused challenge")
        seen.add(event["nonce"])
    return {"verdict": "REJECT" if findings else "PASS", "findings": findings,
            "checked": len(events), "release_authorized": False}
