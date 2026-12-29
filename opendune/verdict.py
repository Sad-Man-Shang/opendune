"""The scorer is pure. Boolean True and integer 1 intentionally differ."""
import re
from .contracts import canonical, exact, facts, require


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


def score(plan, claims, events):
    require(type(events) is list and len(events) == len(plan.cases), "missing observations")
    seen = set()
    findings = []
    for (name, item), event in zip(plan.cases.items(), events):
        exact(event, ("case", "nonce", "observed"))
        nonce = event["nonce"]
        require(event["case"] == name and type(nonce) is str and re.fullmatch("[0-9a-f]{32}", nonce)
                and nonce not in seen, "wrong case or reused challenge")
        seen.add(nonce)
        for difference in classify(item["goal"], claims[name], event["observed"]):
            findings.append({"case": name, **difference})
    return {"verdict": "REJECT" if findings else "PASS", "findings": findings,
            "checked": len(events), "release_authorized": False}
