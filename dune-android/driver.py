"""Pinned, single-emulator driver for the synthetic binder-receipt case."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

PACKAGE = "org.opendune.receipts"
CASE = "binder-receipt"
MAX_APK = 16 * 1024 * 1024
MAX_INPUT = 16384


class Invalid(ValueError):
    """No trustworthy observation is available."""


def require(condition, reason):
    if not condition:
        raise Invalid(reason)


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate key")
    return data


def request(raw):
    require(0 < len(raw) <= MAX_INPUT, "invalid input length")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(type(data) is dict and set(data) == {"case", "nonce", "candidate"}
            and all(type(v) is str for v in data.values()), "bad request")
    require(data["case"] == CASE and re.fullmatch("[0-9a-f]{16,128}", data["nonce"]),
            "bad case or nonce")
    path = Path(data["candidate"])
    require(path.is_absolute() and path.is_file() and not path.is_symlink(),
            "candidate must be a regular absolute file")
    return path, data["nonce"]


# Only complete raw instrumentation output from this probe is evidence.
NUMBERS = {
    "caller_uid", "caller_pid", "client_uid", "client_pid", "provider_uid",
    "provider_pid", "before_id", "before_count", "retry_id", "after_id", "after_count",
}
FLAGS = {"dropped", "before_linked", "replayed", "denied", "reopened", "after_linked"}


def observations(output, nonce):
    prefix = "INSTRUMENTATION_RESULT: opendune="
    lines = output.splitlines()
    require(len(lines) == 2 and lines[0].startswith(prefix)
            and lines[1] == "INSTRUMENTATION_CODE: -1", "incomplete instrumentation")
    p = json.loads(lines[0][len(prefix):], object_pairs_hook=unique)
    require(type(p) is dict and set(p) == NUMBERS | FLAGS | {"nonce"}
            and p["nonce"] == nonce, "wrong evidence or nonce")
    require(all(type(p[k]) is int and 0 <= p[k] < 2**53 for k in NUMBERS)
            and all(type(p[k]) is bool for k in FLAGS), "invalid proof value")
    require(all(p[k] > 0 for k in NUMBERS if k.endswith(("_uid", "_pid"))),
            "missing process identity")
    return {
        "same_uid": p["client_uid"] == p["caller_uid"] == p["provider_uid"],
        "different_pid": p["client_pid"] == p["caller_pid"] != p["provider_pid"],
        "receipt_dropped": p["dropped"] and p["before_count"] == 1 and p["before_linked"],
        "retry_replayed": p["replayed"] and p["retry_id"] == p["before_id"] > 0,
        "effect_count": p["after_count"],
        "cross_scope_denied": p["denied"],
        "persisted_after_reopen": (p["reopened"] and p["after_linked"]
                                   and p["after_id"] == p["before_id"] > 0
                                   and p["after_count"] == p["before_count"]),
    }


def setting(name, pattern):
    value = os.environ.get("OPENDUNE_" + name, "")
    require(re.fullmatch(pattern, value), "missing or invalid OPENDUNE_" + name)
    return value


def adb_executable():
    if "OPENDUNE_ADB" in os.environ:
        path = Path(os.environ["OPENDUNE_ADB"])
    else:
        sdk = os.getenv("ANDROID_SDK_ROOT") or os.getenv("ANDROID_HOME")
        path = Path(sdk, "platform-tools", "adb") if sdk else Path(shutil.which("adb") or "")
    require(path.is_absolute() and path.is_file() and os.access(path, os.X_OK),
            "set OPENDUNE_ADB to the absolute adb executable")
    return str(path)


class Lab:
    def __init__(self):
        serial = setting("SERIAL", r"emulator-[1-9][0-9]{3,4}")
        port = setting("ADB_PORT", r"[1-9][0-9]{3,4}")
        require(1024 <= int(serial[9:]) <= 65535 and 1024 <= int(port) <= 65535,
                "invalid port")
        self.avd = setting("AVD", r"[A-Za-z0-9_.-]{1,128}")
        self.boot = setting("BOOT_ID", r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
        self.pin = setting("APK_SHA256", r"[0-9a-f]{64}")
        self.command = [adb_executable(), "-H", "127.0.0.1", "-P", port, "-s", serial]
        self.env = os.environ.copy()
        for name in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS",
                     "ANDROID_ADB_SERVER_PORT", "ANDROID_SERIAL", "ADB_TRACE"):
            self.env.pop(name, None)

    def adb(self, *args, timeout=10):
        result = subprocess.run(self.command + list(args), stdin=subprocess.DEVNULL,
                                capture_output=True, env=self.env, timeout=timeout)
        require(result.returncode == 0, "adb command failed: " + args[0])
        return result.stdout.decode("utf-8").rstrip("\r\n")

    def shell(self, *args):
        return self.adb("shell", *args)

    def check_boot(self):
        require(self.shell("cat", "/proc/sys/kernel/random/boot_id") == self.boot,
                "boot identity changed")

    def check_lab(self):
        self.check_boot()
        require(self.shell("getprop", "ro.boot.qemu") == "1"
                and self.shell("getprop", "ro.build.version.sdk") == "34",
                "expected an API 34 emulator")
        require(self.adb("emu", "avd", "name").splitlines() == [self.avd, "OK"],
                "wrong AVD")
        require(self.shell("am", "get-current-user") == "0", "expected primary user")
        require(self.shell("settings", "get", "global", "airplane_mode_on") == "1"
                and self.shell("settings", "get", "global", "wifi_on") == "0"
                and self.shell("cmd", "wifi", "status").splitlines()[:1] == ["Wifi is disabled"],
                "expected airplane mode on and Wi-Fi off")

    def check_absent(self):
        packages = self.shell("pm", "list", "packages", "-u").splitlines()
        require("package:android" in packages and "package:" + PACKAGE not in packages,
                "package already present or package inventory unavailable")

    def check_installed(self):
        path = self.shell("pm", "path", PACKAGE)
        match = re.fullmatch(r"package:(/data/app/(?:[A-Za-z0-9_~=-]+/)?"
                             + re.escape(PACKAGE) + r"-[A-Za-z0-9_=-]+/base\.apk)", path)
        require(match, "unexpected installed APK path or split")
        base = match.group(1)
        require(self.shell("sha256sum", base).split() == [self.pin, base],
                "installed APK mismatch")
        self.check_boot()

    def exercise(self, apk, nonce):
        self.check_lab()
        self.check_absent()
        self.check_boot()
        result = self.adb("install", "--no-incremental", "-t", "-R", "--user", "0",
                          str(apk), timeout=45)
        require(result.splitlines()[-1:] == ["Success"], "install did not succeed")
        try:
            self.check_installed()
            output = self.adb("shell", "am", "instrument", "-w", "-r", "-e", "nonce",
                              nonce, PACKAGE + "/.ReceiptProbe", timeout=60)
            return observations(output, nonce)
        finally:
            # A reboot or package substitution disqualifies the result AND cleanup.
            self.check_boot()
            self.check_installed()
            require(self.adb("uninstall", PACKAGE, timeout=30) == "Success", "cleanup failed")
            self.check_boot()
            self.check_absent()


def run(raw):
    path, nonce = request(raw)
    lab = Lab()
    with path.open("rb") as source:
        blob = source.read(MAX_APK + 1)
    require(0 < len(blob) <= MAX_APK and hashlib.sha256(blob).hexdigest() == lab.pin,
            "candidate size or SHA-256 mismatch")
    # Install exactly the bytes we checked, even if the input path changes.
    with tempfile.TemporaryDirectory(prefix="opendune-") as directory:
        staged = Path(directory, "receipts.apk")
        staged.write_bytes(blob)
        observed = lab.exercise(staged, nonce)
    return {"case": CASE, "nonce": nonce, "observed": observed}


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.stdin.buffer.read(MAX_INPUT + 1)), separators=(",", ":")))
    except (ValueError, OSError, RecursionError, subprocess.SubprocessError) as exc:
        print("OpenDune Android:", str(exc) if isinstance(exc, Invalid)
              else type(exc).__name__, file=sys.stderr)
        sys.exit(2)
