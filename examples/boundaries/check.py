"""Compile a clean boundary and one hidden violation, then require different decisions."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
jdk = os.getenv("JDK17_HOME") or os.getenv("JAVA_HOME")
javac = str(Path(jdk) / "bin/javac") if jdk else "javac"
for case, status in [("good", 0), ("bad", 1)]:
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([javac, "-J-XX:ActiveProcessorCount=1", "-J-Xmx128m", "-d", tmp,
                        *sorted((HERE / "shared").glob("*.java")), HERE / case / "Profile.java"],
                       check=True)
        proc = subprocess.run([sys.executable, "-B", "-m", "opendune", "guard",
                               HERE / "policy.json", tmp], cwd=HERE.parents[1],
                              stdout=subprocess.PIPE, text=True)
        print(proc.stdout.strip())
        result = json.loads(proc.stdout)
        if proc.returncode != status or (status and result["findings"][0]["chain"] !=
                                        ["app.ui.Screen", "app.api.Profile", "app.storage.Database"]):
            raise SystemExit("boundary did not hold")
