"""Check all six grant transfers with and without an extra notification, then optionally run TLC."""
import argparse
from itertools import permutations
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opendune.effects import inspect_trace


def row(key, active):
    return {"key": [key], "value": {"active": active}}


def check_paths():
    revoke = row("source", False)
    publish = row("target", True)
    record = row("metric", True)
    send = row("notification", True)
    before = [row("source", True), row("target", False)]
    case = {"before": before, "writes": [revoke, record, publish], "precedes": [[1, 3]]}
    passes = 0
    for order in permutations(case["writes"]):
        for notify in (False, True):
            steps = list(order) + ([send] if notify else [])
            state = {"source": True, "target": False}
            legal = True
            for event in steps:
                state[event["key"][0]] = event["value"]["active"]
                legal &= not (state["source"] and state["target"]) and not state.get("notification")
            trace = {"before": before, "after": [row(k, v) for k, v in state.items()],
                     "writes": [{"seq": i, **op} for i, op in enumerate(steps, 1)],
                     "total": len(steps)}
            issues = inspect_trace("handoff", case, trace)
            if legal != (not issues):
                raise SystemExit(f"scorer disagreed with prefix safety for {steps}")
            passes += int(legal)
    if passes != 3:
        raise SystemExit("expected exactly three safe orders")
    print("All 12 handoffs agree with the prefix check. Three orders are safe.")


def check_tlc(jar):
    with TemporaryDirectory(prefix="opendune-handoff-") as path:
        shutil.copyfile(Path(__file__).with_name("Handoff.tla"), Path(path, "Handoff.tla"))
        for mode, code, evidence in (("safe", 0, "9 distinct states found, 0 states left on queue."),
                                     ("publishFirst", 12, "Invariant Exclusive is violated."),
                                     ("notify", 12, "Invariant Silent is violated.")):
            cfg = f'SPECIFICATION Spec\nCONSTANT Mode = "{mode}"\nINVARIANTS Exclusive Silent Complete\n'
            Path(path, "Handoff.cfg").write_text(cfg)
            result = subprocess.run(["java", "-Xmx100m", "-XX:ActiveProcessorCount=1",
                                     "-XX:+UseSerialGC", "-cp", str(jar.resolve()), "tlc2.TLC",
                                     "-workers", "1", "Handoff.tla"], text=True, cwd=path,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            if result.returncode != code or evidence not in result.stdout:
                print(result.stdout)
                raise SystemExit("unexpected model result for " + mode)
            print(mode, evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc", type=Path, help="path to TLA+ tools 1.7.4")
    args = parser.parse_args()
    check_paths()
    if args.tlc:
        check_tlc(args.tlc)
