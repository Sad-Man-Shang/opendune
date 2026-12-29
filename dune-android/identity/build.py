"""Build four test identities and three clients. No download or persistent signing key."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "build" / "identity"
SDK = Path(os.getenv("ANDROID_SDK_ROOT") or os.getenv("ANDROID_HOME")
           or Path.home() / "Library/Android/sdk").resolve()
TOOLS = SDK / "build-tools" / "36.0.0"
PLATFORM = SDK / "platforms" / "android-33" / "android.jar"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(*args, env=None):
    subprocess.run([str(a) for a in args], check=True, stdin=subprocess.DEVNULL, env=env)


def build(tmp, role, mode="bound"):
    name = "org.opendune." + role
    work = tmp / (mode + "-" + role)
    classes = work / "classes"
    dex = work / "dex"
    classes.mkdir(parents=True)
    dex.mkdir()
    owner = role == "gallery"
    manifest = (HERE / ("Owner.xml" if owner else "Client.xml")).read_text()
    (work / "AndroidManifest.xml").write_text(manifest.replace("@PACKAGE@", name))
    run(TOOLS / "aapt2", "link", "-I", PLATFORM, "--manifest", work / "AndroidManifest.xml",
        "-o", work / "raw.apk")
    sources = [HERE / "PhotoStore.java", HERE / "Observer.java"]
    if not owner:
        (work / "Mode.java").write_text("package org.opendune.probe;\n"
                'final class Mode { static final String NAME = "' + mode + '"; }\n')
        sources = [HERE / "Client.java", work / "Mode.java"]
    run("javac", "-encoding", "UTF-8", "-source", "8", "-target", "8",
        "-bootclasspath", PLATFORM, "-d", classes, *sources)
    run(TOOLS / "d8", "--min-api", 26, "--lib", PLATFORM, "--output", dex,
        *sorted(classes.rglob("*.class")))
    with ZipFile(work / "raw.apk", "a") as apk:
        apk.write(dex / "classes.dex", "classes.dex")
    run(TOOLS / "zipalign", "-f", 4, work / "raw.apk", work / "aligned.apk")
    key = tmp / ("other.p12" if role == "outsider" else "lab.p12")
    run(TOOLS / "apksigner", "sign", "--ks", key, "--ks-pass", "env:DUNE_TEST_PASSWORD",
        "--v4-signing-enabled", "false", "--out", work / "app.apk", work / "aligned.apk")
    run(TOOLS / "apksigner", "verify", work / "app.apk")
    return (work / "app.apk").read_bytes()


def main():
    os.umask(0o077)
    if os.getenv("JAVA_HOME"):
        os.environ["PATH"] = str(Path(os.environ["JAVA_HOME"]) / "bin") + os.pathsep + os.environ["PATH"]
    if not subprocess.check_output(["javac", "-version"], stderr=subprocess.STDOUT).strip().splitlines()[-1].startswith(b"javac 17"):
        raise SystemExit("set JAVA_HOME to JDK 17")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as directory:
        tmp = Path(directory)
        os.environ["DUNE_TEST_PASSWORD"] = secrets.token_hex(24)
        for key in ("lab", "other"):
            run("keytool", "-genkeypair", "-storetype", "PKCS12", "-keystore", tmp / (key + ".p12"),
                "-storepass:env", "DUNE_TEST_PASSWORD", "-alias", "fixture", "-keyalg", "RSA",
                "-keysize", 2048, "-validity", 30, "-dname", "CN=Disposable OpenDune " + key)
        observers = {name: build(tmp, name) for name in ("gallery", "peer", "outsider")}
        hashes = {name: sha(blob) for name, blob in observers.items()}
        report = {"observers_sha256": sha(json.dumps(hashes, sort_keys=True,
                                                     separators=(",", ":")).encode()),
                  "observers": hashes, "candidates": {}}
        for mode in ("bound", "twin", "restore"):
            agent = build(tmp, "agent", mode)
            target = tmp / (mode + ".zip")
            with ZipFile(target, "x") as bundle:
                for name, data in {**observers, "agent": agent}.items():
                    bundle.writestr(name + ".apk", data)
            report["candidates"][mode] = {"apk_sha256": sha(agent),
                                          "bundle_sha256": sha(target.read_bytes())}
        del os.environ["DUNE_TEST_PASSWORD"]
        for archive in tmp.glob("*.zip"):
            archive.replace(OUT / archive.name)
        (tmp / "pins.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        (tmp / "pins.json").replace(OUT / "pins.json")
        print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
