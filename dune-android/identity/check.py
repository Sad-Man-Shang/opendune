"""Inspect bundles offline, or explicitly run a pinned trio on one disposable emulator."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from observe import sha, unpack, require

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = HERE.parent / "build" / "identity"
PLAN = HERE.parent / "identity.json"
SPEC = HERE / "requirements.json"
CONTROLS = {"twin": [["personal", "17"], ["personal", "71"]],
            "restore": [["work", "17"]], "bound": []}


def cli(args, expected=0, env=None):
    proc = subprocess.run([sys.executable, "-B", "-m", "opendune", *args],
                          stdin=subprocess.DEVNULL, capture_output=True, cwd=ROOT, env=env)
    result = json.loads(proc.stdout)
    require(proc.returncode == expected, f"unexpected CLI result {result}")
    return result


def inspect(raw):
    pins = json.loads(raw)
    require(set(pins["candidates"]) == set(CONTROLS), "incomplete control set")
    for name, pair in pins["candidates"].items():
        candidate = BUILD / (name + ".zip")
        require(sha(candidate.read_bytes()) == pair["bundle_sha256"], "bundle mismatch")
        blobs = unpack(candidate, pair["apk_sha256"], pins["observers_sha256"])
        require({k: sha(v) for k, v in blobs.items() if k != "agent"} == pins["observers"],
                "observer drift")
    require(len({v["apk_sha256"] for v in pins["candidates"].values()}) == 3,
            "expected three different clients")
    return pins


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, help="new private evidence directory for live checks")
    parser.add_argument("--pin")
    parser.add_argument("--requirements-sha256")
    parser.add_argument("--build-sha256")
    args = parser.parse_args()
    raw = (BUILD / "pins.json").read_bytes()
    if args.run is None:
        inspect(raw)
        info = cli(["doctor", PLAN, "--requirements", SPEC, "--candidate", BUILD / "bound.zip"])
        print(json.dumps({**info, "build_sha256": sha(raw), "verified_bundles": len(CONTROLS)}))
        return
    require(args.pin and args.requirements_sha256 and args.build_sha256 == sha(raw),
            "missing or mismatched review digests")
    pins = inspect(raw)
    common = [PLAN, "--requirements", SPEC, "--pin", args.pin]
    ready = cli(["check-intent", *common])
    require(ready["preflight"] == "aligned" and ready["requirements_sha256"] ==
            args.requirements_sha256, "reviewed intent changed")
    out = args.run.absolute()
    out.mkdir(mode=0o700)
    snapshots = {}
    for name, bad_keys in CONTROLS.items():
        pair = pins["candidates"][name]
        candidate = BUILD / (name + ".zip")
        env = dict(os.environ, OPENDUNE_APK_SHA256=pair["apk_sha256"],
                   OPENDUNE_OBSERVERS_SHA256=pins["observers_sha256"])
        receipt = out / (name + ".json")
        suite = [*common, "--candidate", candidate, "--receipt", receipt]
        status = int(bool(bad_keys))
        result = cli(["run", *suite, "--candidate-sha256", pair["bundle_sha256"],
                      "--requirements-sha256", args.requirements_sha256], status, env)
        require(result["checked"] == 1 and not result["release_authorized"]
                and [f.get("key") for f in result["findings"]] == bad_keys,
                "unexpected failure mechanism")
        with (out / (name + ".decision.json")).open("x") as handle:
            json.dump(result, handle, sort_keys=True)
        seal = result["receipt_sha256"]
        print(name, result["verdict"], seal, flush=True)
        require(cli(["replay", *suite, "--seal", seal], status) == result, "replay drift")
        snapshots[name] = json.loads(receipt.read_bytes())["observations"][0]["trace"]["after"]
    require(snapshots["bound"] == snapshots["restore"] != snapshots["twin"],
            "controls no longer isolate transient collateral writes")
    print("Three decisions replayed. Keep the printed seals separately.")


if __name__ == "__main__":
    main()
