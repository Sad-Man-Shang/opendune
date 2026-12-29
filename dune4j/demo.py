"""Run the lost-reply probe against the supplied, trusted Java source."""
import json
from pathlib import Path
import re
import subprocess
import sys


def main():
    request = json.load(sys.stdin)
    if set(request) != {"case", "nonce", "candidate"} or request["case"] != "lost-reply":
        raise ValueError("expected a lost-reply request")
    if not re.fullmatch(r"[0-9a-f]+", request["nonce"]):
        raise ValueError("invalid nonce")
    source = Path(request["candidate"])
    if not source.is_absolute() or source.is_symlink() or not source.is_file():
        raise ValueError("candidate must be an absolute, regular file")
    script = Path(__file__).resolve().with_name("smoke.sh")
    process = subprocess.run(
        ["sh", str(script), "--observe", str(source)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, check=True,
    )
    print(json.dumps({"case": request["case"], "nonce": request["nonce"],
                      "observed": json.loads(process.stdout)}, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"dune4j: {exc}")
