"""Compare identity-sensitive decisions with a summary-only check."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def cli(code, *args):
    proc = subprocess.run([sys.executable, "-B", "-m", "opendune", *args],
                          capture_output=True, cwd=ROOT)
    data = json.loads(proc.stdout)
    if proc.returncode != code:
        raise RuntimeError(data)
    return data


def demo():
    print("Revoke personal/17. All three photos are labeled sunset.")
    plan = [HERE / "plan.json", "--pin", (HERE / "plan.sha256").read_text().strip()]
    spec = HERE / "requirements.json"
    with tempfile.TemporaryDirectory() as tmp:
        wrong = Path(tmp, "wrong.json")
        claim = json.loads(spec.read_bytes())
        claim["cases"]["revoke-one"]["writes"][0]["key"] = ["personal", "71"]
        wrong.write_text(json.dumps(claim))
        blocked = cli(1, "check-intent", *plan, "--requirements", wrong)
        if blocked["executed"] or blocked["phase"] != "requirements":
            raise RuntimeError("wrong requirement reached a driver")
        print("REJECT  requirement targets personal/71. No candidate ran.")
        plan += ["--requirements", spec]
        review = cli(0, "check-intent", *plan)
        summaries, snapshots = [], []
        for i, (file, code) in enumerate([("twin", 1), ("restore", 1), ("bound", 0)]):
            receipt = Path(tmp, f"{i}.json")
            candidate = HERE / (file + ".sql")
            args = [*plan, "--candidate", candidate, "--receipt", receipt]
            decision = cli(code, "run", *args, "--requirements-sha256",
                           review["requirements_sha256"], "--candidate-sha256",
                           hashlib.sha256(candidate.read_bytes()).hexdigest())
            if decision != cli(code, "replay", *args, "--seal", decision["receipt_sha256"]):
                raise RuntimeError("replay mismatch")
            observation = json.loads(receipt.read_bytes())["observations"][0]
            summaries.append(observation["observed"]["private_count"])
            snapshots.append(observation["trace"]["after"])
            changed = ["/".join(e["key"]) for e in observation["trace"]["writes"]]
            print(f"{decision['verdict']:6}  {file:8} private={summaries[-1]}  "
                  f"writes={', '.join(changed)}")
        if summaries != [1, 1, 1] or snapshots[0] == snapshots[2] or snapshots[1] != snapshots[2]:
            raise RuntimeError("controls no longer exercise the same failure")
    print("The last two end in the same state. Their committed writes differ.")


if __name__ == "__main__":
    demo()
