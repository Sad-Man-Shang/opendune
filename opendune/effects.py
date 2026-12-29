"""Version 2 contracts for a reviewed intent and an independently observed write journal.

A key is a tuple of opaque strings. Never join components into a delimiter-separated id.
Snapshots are sets. Committed writes are ordered within each key, even on a no-op.
"""
from collections import defaultdict

from .contracts import SLUG, canonical, exact, facts, require


def revision(intent):
    exact(intent, ("revision", "state"))
    require(type(intent["revision"]) is str and SLUG.fullmatch(intent["revision"]),
            "invalid goal revision")
    require(intent["state"] in ("active", "needs-review", "retired"), "invalid goal state")


def row_key(event, *, journal=False):
    exact(event, ("key", "value", "seq") if journal else ("key", "value"))
    key = event["key"]
    require(type(key) is list and 1 <= len(key) <= 6 and
            all(type(part) is str and 1 <= len(part.encode()) <= 128 for part in key),
            "use 1 to 6 nonempty string key components")
    if event["value"] is not None:
        facts(event["value"])
    return tuple(key)


def snapshot(rows):
    require(type(rows) is list and len(rows) <= 256, "invalid snapshot")
    state = {}
    for row in rows:
        key = row_key(row)
        require(key not in state and row["value"] is not None, "duplicate or null snapshot row")
        state[key] = row["value"]
    return state


def histories(writes, *, journal=False):
    require(type(writes) is list and len(writes) <= 256, "invalid write list")
    grouped = defaultdict(list)
    for seq, update in enumerate(writes, 1):
        key = row_key(update, journal=journal)
        if journal:
            require(type(update["seq"]) is int and update["seq"] == seq,
                    "missing or reordered journal entry")
        grouped[key].append(update["value"])
    return dict(grouped)


def apply(state, changes):
    state = dict(state)
    for key, values in changes.items():
        for value in values:
            if value is None:
                require(key in state, "deletion has no prior row")
                del state[key]
            else:
                state[key] = value
    require(len(state) <= 256, "final snapshot too large")
    return state


def same(left, right):
    return left.keys() == right.keys() and all(
        canonical(left[k]) == canonical(right[k]) for k in left)


def validate_case(case):
    apply(snapshot(case["before"]), histories(case["writes"]))
    edges = case.get("precedes", [])
    require(type(edges) is list and len(edges) <= 256, "invalid precedence list")
    seen = set()
    for edge in edges:
        require(type(edge) is list and len(edge) == 2 and all(type(x) is int for x in edge)
                and 1 <= edge[0] < edge[1] <= len(case["writes"]),
                "precedence needs two forward 1-based goal positions")
        require(tuple(edge) not in seen, "duplicate precedence edge")
        seen.add(tuple(edge))


def occurrence_ids(writes):
    """Identify the nth write to this key independently of unrelated interleavings."""
    visits = defaultdict(int)
    for event in writes:
        key = tuple(event["key"])
        visits[key] += 1
        yield key, visits[key]


def validate_claims(data, plan):
    exact(data, ("revision", "status", "cases"))
    intent = plan.spec["intent"]
    require(intent["state"] == "active", "goal needs review or is retired")
    require(data["revision"] == intent["revision"], "requirement targets a different goal revision")
    require(data["status"] in ("ready", "incomplete", "proposed-change"), "invalid review status")
    require(data["status"] == "ready", "requirement needs review: " + data["status"])
    exact(data["cases"], plan.cases)
    for name, claim in data["cases"].items():
        case = plan.cases[name]
        exact(claim, ("goal", "writes"))
        exact(facts(claim["goal"]), case["goal"])
        apply(snapshot(case["before"]), histories(claim["writes"]))
    return data


def differences(name, case, actual, kind, *, journal=False):
    expected = histories(case["writes"])
    got = histories(actual, journal=journal)
    label = "observed" if journal else "requirement"
    findings = [{"case": name, "field": "writes", "kind": kind, "key": list(key),
                 "goal": expected.get(key, []), label: got.get(key, [])}
                for key in sorted(expected.keys() | got.keys())
                if canonical(expected.get(key, [])) != canonical(got.get(key, []))]
    # Only compare occurrences after proving that both histories contain the same events.
    if not findings and case.get("precedes"):
        goal = list(occurrence_ids(case["writes"]))
        positions = {ref: i for i, ref in enumerate(occurrence_ids(actual), 1)}
        for first, second in case["precedes"]:
            a, b = goal[first - 1], goal[second - 1]
            if positions[a] >= positions[b]:
                findings.append({"case": name, "kind": kind, "field": "precedes",
                                 "keys": [list(a[0]), list(b[0])], "goal": [first, second],
                                 label: [positions[a], positions[b]]})
    return findings


def intent_findings(plan, data):
    """An explicit conflict in a ready claim can be rejected without running a candidate."""
    validate_claims(data, plan)
    findings = []
    for name, case in plan.cases.items():
        claim = data["cases"][name]
        for field, value in sorted(case["goal"].items()):
            if canonical(value) != canonical(claim["goal"][field]):
                findings.append({"case": name, "kind": "requirement", "field": field,
                                 "goal": value, "requirement": claim["goal"][field]})
        findings.extend(differences(name, case, claim["writes"], "requirement"))
    return findings


def inspect_trace(name, case, trace):
    """Incomplete evidence is a HOLD. A consistent but wrong effect is a REJECT."""
    exact(trace, ("before", "writes", "total", "after"))
    before = snapshot(trace["before"])
    require(same(before, snapshot(case["before"])), "unexpected initial state")
    changes = histories(trace["writes"], journal=True)
    require(type(trace["total"]) is int and trace["total"] == len(trace["writes"]),
            "journal count mismatch")
    require(same(apply(before, changes), snapshot(trace["after"])),
            "journal and final snapshot disagree")
    return differences(name, case, trace["writes"], "implementation", journal=True)
