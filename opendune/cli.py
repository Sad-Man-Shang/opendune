"""The same commands serve interactive agents and headless CI."""
import argparse
from pathlib import Path
import sys

from .contracts import artifact, canonical, digest, load, require, requirements
from .runner import replay, verify
from .verdict import preflight


def parser():
    p = argparse.ArgumentParser(prog="opendune", description=__doc__)
    commands = p.add_subparsers(dest="op", required=True)
    for name in ("pin", "map", "doctor", "check-intent", "run", "replay"):
        sub = commands.add_parser(name)
        sub.add_argument("plan", type=Path)
        if name in {"doctor", "check-intent", "run", "replay"}:
            sub.add_argument("--requirements", required=True, type=Path)
        if name in {"doctor", "run", "replay"}:
            sub.add_argument("--candidate", required=True, type=Path)
        if name in {"check-intent", "run", "replay"}:
            sub.add_argument("--pin", required=True)
        if name in {"run", "replay"}:
            sub.add_argument("--receipt", required=True, type=Path)
        if name == "replay":
            sub.add_argument("--seal", required=True)
        if name == "run":
            sub.add_argument("--candidate-sha256")
            sub.add_argument("--requirements-sha256")
    sub = commands.add_parser("guard", help="check a JVM dependency boundary")
    sub.add_argument("policy", type=Path)
    sub.add_argument("classes", type=Path)
    return p


def dispatch(args):
    if args.op == "guard":
        from .boundary import guard
        return guard(args.policy, args.classes)
    plan = load(args.plan)
    if args.op == "pin":
        return {"pin": plan.pin, "inputs": plan.inputs}
    if args.op == "map":
        return {"feature": plan.spec["feature"],
                "paths": [{"case": k, "path": v["path"]} for k, v in plan.cases.items()]}
    if args.op == "check-intent":
        require(args.pin == plan.pin, "policy pin mismatch")
        require(plan.spec["version"] == 2, "check-intent requires a version 2 plan")
        claims = requirements(args.requirements, plan)
        result = preflight(plan, claims) or {"preflight": "aligned", "release_authorized": False}
        return {**result, "executed": False, "pin": plan.pin,
                "requirements_sha256": digest(canonical(claims))}
    if args.op == "doctor":
        claims = requirements(args.requirements, plan)
        return {"preflight": "inputs-readable", "executed": False,
                "requirements_sha256": digest(canonical(claims)),
                "candidate_sha256": artifact(args.candidate), "computed_pin": plan.pin,
                "cases": list(plan.cases)}
    common = args.plan, args.pin, args.requirements, args.candidate, args.receipt
    if args.op == "run":
        return verify(*common, args.candidate_sha256, args.requirements_sha256)
    return replay(*common, args.seal)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        output = dispatch(args)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        output = {"verdict": "HOLD", "reason": str(exc), "release_authorized": False}
    print(canonical(output).decode())
    return {"PASS": 0, "REJECT": 1, "HOLD": 2}.get(output.get("verdict"), 0)
