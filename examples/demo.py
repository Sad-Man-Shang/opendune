"""Walk through three releases of the same feature. No network, device or API key."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/exports"


def cli(code, *args):
    proc = subprocess.run([sys.executable, "-B", "-m", "opendune", *args], cwd=ROOT,
                          stdout=subprocess.PIPE, check=False)
    report = json.loads(proc.stdout)
    if proc.returncode != code:
        raise RuntimeError(report)
    return report


def main():
    plan = DEMO / "plan.json"
    pin = (DEMO / "plan.sha256").read_text().strip()
    print("A failed export still says COPIED. Where is the bug?")
    examples = [("stale-requirement", "latest", "requirement"),
                ("requirements", "latest", "implementation"),
                ("requirements", "bound", None)]
    with tempfile.TemporaryDirectory() as tmp:
        for i, (spec, query, expected) in enumerate(examples):
            receipt = Path(tmp) / f"{i}.json"
            args = [plan, "--pin", pin, "--requirements", DEMO / (spec + ".json"),
                    "--candidate", DEMO / (query + ".sql"), "--receipt", receipt]
            run = cli(int(bool(expected)), "run", *args)
            again = cli(int(bool(expected)), "replay", *args, "--seal", run["receipt_sha256"])
            if again != run or [f["kind"] for f in run["findings"]] != ([expected] if expected else []):
                raise RuntimeError("verification drift")
            detail = "all five paths"
            if expected:
                f = run["findings"][0]
                detail = f"{expected:14} {f['case']}   expected {f['goal']}, saw {f['observed']}"
            print(f"{i + 1}. {run['verdict']:6}  {detail}")
    print("Three receipts replayed offline. No release permission granted.")


if __name__ == "__main__":
    main()
