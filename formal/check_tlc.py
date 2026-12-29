"""Run the safe model and require each negative control to fail as intended."""

import argparse
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def check(jar):
    with TemporaryDirectory(prefix="opendune-tlc-") as directory:
        for name in ("Receipt.tla", "Receipt.cfg", "Unsafe.cfg", "IdOnly.cfg"):
            shutil.copyfile(Path(__file__).with_name(name), Path(directory) / name)
        command = [
            "java", "-Xmx100m", "-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC",
            "-cp", str(jar.resolve()), "tlc2.TLC", "-workers", "1", "-config",
        ]
        for config, code, evidence in (
            ("Receipt", 0, "625 distinct states found, 0 states left on queue."),
            ("Unsafe", 12, "Invariant AtMostOnce is violated."),
            ("IdOnly", 12, "Invariant BoundReply is violated."),
        ):
            result = subprocess.run(
                [*command, config + ".cfg", "Receipt.tla"],
                cwd=directory, text=True, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=120,
            )
            if result.returncode != code or evidence not in result.stdout:
                print(result.stdout)
                raise SystemExit(f"Unexpected TLC result for {config}.cfg (exit {result.returncode})")
            print(f"{config}.cfg: expected exit {code}, {evidence}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path, help="path to the TLA+ tools v1.7.4 JAR")
    check(parser.parse_args().jar)
