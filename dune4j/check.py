"""Prove that an ID-only ledger can write once and still fail verification."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
LEDGER = HERE / "src/main/java/org/opendune/dune4j/OperationLedger.java"


def cli(expected, *args):
    proc = subprocess.run([sys.executable, "-B", "-m", "opendune", *args],
                          cwd=HERE.parent, stdout=subprocess.PIPE)
    result = json.loads(proc.stdout)
    if proc.returncode != expected:
        raise RuntimeError(result)
    return result


def verify(source, receipt, failures):
    pin = (HERE / "plan.sha256").read_text().strip()
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    args = [HERE / "plan.json", "--candidate", source,
            "--requirements", HERE / "requirements.json"]
    preflight = cli(0, "doctor", *args)
    if (preflight["computed_pin"], preflight["candidate_sha256"]) != (pin, digest):
        raise RuntimeError("Review the changed plan or candidate")
    args += ["--pin", pin, "--receipt", receipt]
    code = int(bool(failures))
    run = cli(code, "run", *args, "--candidate-sha256", digest)
    replay = cli(code, "replay", *args, "--seal", run["receipt_sha256"])
    if run != replay or {(f["field"], f["kind"]) for f in run["findings"]} != failures:
        raise RuntimeError(run)
    print(json.dumps(run, sort_keys=True))


def main():
    binding = "existing.command().equals(command)"
    source = LEDGER.read_text(encoding="utf-8")
    if source.count(binding) != 1:
        raise RuntimeError("Review the ID-only mutation against the new implementation")
    with tempfile.TemporaryDirectory(prefix="dune4j-controls-") as work:
        folder = Path(work)
        mutant = folder / "OperationLedger.java"
        mutant.write_text(source.replace(binding, "true"), encoding="utf-8")
        verify(mutant, folder / "id-only.json", {("identityConflict", "implementation"),
                                                  ("intentConflict", "implementation")})
        verify(LEDGER, folder / "bound.json", set())


if __name__ == "__main__":
    main()
