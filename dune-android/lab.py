"""Inspect, run or replay a finite cold-boot series using only private API 34 emulators."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from identity.cold import (Budget, DISKS, Guest, digest, private_work, require,
                           sdk_files, shutdown, verify_samples)
from opendune.contracts import canonical, load, read, requirements
from opendune.runner import replay
from opendune.verdict import preflight

PLAN = HERE / "identity.json"
CLAIM = HERE / "identity/requirements.json"
CHECK = HERE / "identity/check.py"
BUILD = HERE / "build/identity"
EXPECTED = {"twin": [["personal", "17"], ["personal", "71"]],
            "restore": [["work", "17"]], "bound": []}


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def write(path, data):
    with path.open("xb") as f:
        f.write(canonical(data) + b"\n")
        f.flush()
        os.fsync(f.fileno())


def local_review():
    plan = load(PLAN)
    spec = requirements(CLAIM, plan)
    require(preflight(plan, spec) is None, "requirements do not match")
    pins = read(BUILD / "pins.json")
    for mode in EXPECTED:
        require(digest(BUILD / (mode + ".zip")) == pins["candidates"][mode]["bundle_sha256"],
                "replaced bundle")
    sources = [Path(__file__).resolve(), CHECK, HERE / "identity/cold.py",
               *sorted((ROOT / "opendune").glob("*.py"))]
    return {"pin": plan.pin, "claims": fingerprint(spec), "build": digest(BUILD / "pins.json"),
            "scripts": {f.relative_to(ROOT).as_posix(): digest(f) for f in sources}}


def review(sdk):
    subprocess.run([sys.executable, "-B", CHECK], cwd=ROOT, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, timeout=60, check=True)
    return {"local": local_review(), "sdk": sdk_files(sdk)}


def run_checks(device, path, bindings):
    require(device.admitted, "not admitted")
    require(bindings == local_review(), "source or bundle drift before dispatch")
    cmd = [sys.executable, "-B", CHECK, "--pin", bindings["pin"],
           "--requirements-sha256", bindings["claims"], "--build-sha256", bindings["build"],
           "--run", path]
    child = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, env=device.env,
                             start_new_session=True)
    end = time.monotonic() + 1000
    try:
        while child.poll() is None:
            device.budget.check()
            require(time.monotonic() < end and device.server.poll() is None
                    and device.vm.poll() is None, "lost guest or check timeout")
            time.sleep(1)
        require(child.returncode == 0, "trio failed or held, do not redispatch this run")
    finally:
        shutdown(child)
    device.clean()
    return {mode: digest(path / (mode + ".json")) for mode in EXPECTED}


def audit_trio(path, review_data, seals):
    require(set(seals) == set(EXPECTED), "unexpected evidence inventory")
    seen = set()
    states = {}
    for mode, keys in EXPECTED.items():
        receipt = path / (mode + ".json")
        result = replay(PLAN, review_data["pin"], CLAIM, BUILD / (mode + ".zip"), receipt, seals[mode])
        decision = read(path / (mode + ".decision.json"))
        require(canonical(decision) == canonical(result) and result["checked"] == 1
                and result["verdict"] == ("REJECT" if keys else "PASS")
                and not result["release_authorized"]
                and [f.get("key") for f in result["findings"]] == keys, "control mismatch")
        event = read(receipt)["observations"][0]
        require(event["nonce"] not in seen, "repeated challenge")
        seen.add(event["nonce"])
        states[mode] = event["trace"]["after"]
    require(states["bound"] == states["restore"] != states["twin"], "counterexample drift")
    return seen


def audit(path, seal):
    require(not (path / "failure.json").exists(), "series has a failure record")
    file = path / "series.json"
    require(digest(file) == seal, "series seal mismatch")
    data = read(file)
    require(fingerprint(data["review"]) == data["review_sha256"]
            and data["review"]["local"] == local_review(), "review drift")
    require(data["release_authorized"] is False and data["cleaned"] is True
            and 1 <= data["target"] <= 10 and data["target"] == len(data["boots"])
            and set(data["seed_disks"]) == set(DISKS), "incomplete series")
    ids = {data["seed"]["boot"]}
    seen = set()
    assisted, actions = 0, 0
    require(type(data.get("allow_system_wait", False)) is bool, "invalid recovery configuration")
    for index, item in enumerate(data["boots"], 1):
        require(re.fullmatch("[a-f0-9]{64}", item["boot"]) and item["boot"] not in ids
                and item["kernel_ms"] > 0 and item["cleaned"] is True,
                "invalid boot record")
        waits = verify_samples(item["samples"])
        require(not waits or data.get("allow_system_wait", False), "unapproved recovery")
        assisted += int(waits > 0)
        actions += waits
        ids.add(item["boot"])
        nonces = audit_trio(path / f"boot-{index:02d}", data["review"]["local"], item["receipts"])
        require(seen.isdisjoint(nonces), "challenge reused across boots")
        seen.update(nonces)
    print(json.dumps({"verified_boots": len(ids) - 1, "replayed": len(seen),
                      "boots_without_wait": len(ids) - 1 - assisted,
                      "boots_with_wait": assisted, "automatic_waits": actions,
                      "series_sha256": seal, "release_authorized": False}), flush=True)


def run(sdk, path, count, expected, allow_wait=False):
    require(1 <= count <= 10, "choose one to ten boots")
    reviewed = review(sdk)
    require(fingerprint(reviewed) == expected, "unreviewed lab inputs")
    path.mkdir(mode=0o700)
    try:
        collect(sdk, path, count, expected, reviewed, allow_wait)
    except (Exception, KeyboardInterrupt) as exc:
        # Keep the partial record, including any consumed reservation. Never overwrite a run.
        completed = len(list(path.glob("boot-??.json")))
        write(path / "failure.json", {"verdict": "HOLD", "target": count,
              "completed": completed, "reason": str(exc) if type(exc) is ValueError else type(exc).__name__,
              "inspect_effects": (path / f"boot-{completed + 1:02d}").exists(),
              "release_authorized": False})
        raise


def collect(sdk, path, count, expected, reviewed, allow_wait):
    budget = Budget(path)
    info = {"review": reviewed, "review_sha256": expected, "target": count,
            "boots": [], "allow_system_wait": allow_wait, "release_authorized": False}
    write(path / "start.json", info)
    start = time.monotonic()
    with private_work() as seed:
        budget.admit()
        print("Preparing an empty offline data disk", flush=True)
        with private_work() as home:
            guest = Guest(sdk, home, budget)
            guest.prepare(seed, None)
            with guest.powered() as record:
                info["seed"] = record
                info["seed_disks"] = guest.seal(seed)
        print("Sealed after power-off", flush=True)
        reclaimed = [home]
        boot_ids = {info["seed"]["boot"]}
        for index in range(1, count + 1):
            budget.admit()
            require(not any(p.exists() for p in reclaimed), "late lab file detected")
            print(f"Cold boot {index}/{count}", flush=True)
            target = path / f"boot-{index:02d}"
            begin = time.monotonic()
            with private_work() as home:
                guest = Guest(sdk, home, budget)
                guest.prepare(seed, info["seed_disks"])
                with guest.powered() as record:
                    require(record["boot"] not in boot_ids, "boot reused")
                    boot_ids.add(record["boot"])
                    print("Checking launcher stability", flush=True)
                    record["samples"] = guest.settle(allow_wait)
                    print("Running four-UID controls", flush=True)
                    record["receipts"] = run_checks(guest, target, reviewed["local"])
            require(not home.exists(), "guest not reclaimed")
            reclaimed.append(home)
            record.update(cleaned=True, elapsed_ms=int((time.monotonic() - begin) * 1000))
            audit_trio(target, reviewed["local"], record["receipts"])
            info["boots"].append(record)
            write(path / f"boot-{index:02d}.json", record)
            print(f"Completed {index}/{count}, guest reclaimed", flush=True)
        require({k: digest(seed / k) for k in DISKS} == info["seed_disks"], "seed changed")
    require(review(sdk) == reviewed, "lab inputs changed")
    require(not seed.exists() and not any(p.exists() for p in reclaimed), "late lab file detected")
    info.update(min_free_mib=budget.minimum, peak_load=round(budget.peak, 2), cleaned=True,
                elapsed_ms=int((time.monotonic() - start) * 1000))
    write(path / "series.json", info)
    audit(path, digest(path / "series.json"))


def interrupt(signum, frame):
    raise InterruptedError("interrupted, inspect incomplete series")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="command", required=True)
    cmds.add_parser("inspect", help="hash reviewed inputs, no ADB call")
    live = cmds.add_parser("run", help="launch a new disposable lab")
    live.add_argument("directory", type=Path)
    live.add_argument("--review", required=True)
    live.add_argument("--boots", type=int, required=True)
    live.add_argument("--allow-system-wait", action="store_true",
                      help="allow a bounded Wait on recognized system dialogs before testing")
    saved = cmds.add_parser("audit", help="replay a sealed series without an emulator")
    saved.add_argument("directory", type=Path)
    saved.add_argument("--seal", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == "audit":
        return audit(args.directory, args.seal)
    sdk = Path(os.getenv("ANDROID_SDK_ROOT") or os.getenv("ANDROID_HOME")
               or Path.home() / "Library/Android/sdk").resolve()
    if args.command == "inspect":
        manifest = review(sdk)
        print(json.dumps({"review_sha256": fingerprint(manifest), "inputs": manifest,
                          "executed": False}, sort_keys=True))
        return
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    run(sdk, args.directory.absolute(), args.boots, args.review, args.allow_system_wait)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError, KeyboardInterrupt) as exc:
        print(json.dumps({"verdict": "HOLD", "reason": str(exc), "release_authorized": False}),
              file=sys.stderr)
        raise SystemExit(2)
