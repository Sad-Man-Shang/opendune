"""One run on a dedicated emulator. Never select a device implicitly or retry a command."""
from contextlib import ExitStack
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZIP_STORED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from driver import Invalid, Lab, MAX_APK, MAX_INPUT, require, setting, unique

ROLES = ("gallery", "peer", "outsider", "agent")
CASE = "revoke-across-uid"
LIMIT = 4 * MAX_APK + 65536


def sha(data):
    return hashlib.sha256(data).hexdigest()


def package(role):
    require(role in ROLES, "unknown identity")
    return "org.opendune." + role


def unpack(path, client_pin, observer_pin):
    require(path.is_absolute() and path.is_file() and not path.is_symlink(),
            "expected one absolute bundle path")
    with path.open("rb") as f:
        data = f.read(LIMIT + 1)
    require(0 < len(data) <= LIMIT, "invalid bundle size")
    with ZipFile(io.BytesIO(data)) as archive:
        require(sorted(archive.namelist()) == sorted(r + ".apk" for r in ROLES),
                "unexpected bundle inventory")
        require(all(m.compress_type == ZIP_STORED and 0 < m.file_size <= MAX_APK
                    and m.compress_size == m.file_size for m in archive.infolist()),
                "invalid APK member")
        blobs = {role: archive.read(role + ".apk") for role in ROLES}
    require(sha(blobs["agent"]) == client_pin, "agent APK mismatch")
    observers = {r: sha(blobs[r]) for r in ROLES if r != "agent"}
    require(sha(json.dumps(observers, sort_keys=True, separators=(",", ":")).encode())
            == observer_pin, "unapproved observer set")
    return blobs


def uid_map(text):
    result = {}
    for role in ROLES:
        matches = re.findall("^package:" + re.escape(package(role)) + r" uid:(\d+)$", text, re.M)
        require(len(matches) == 1 and 10000 <= int(matches[0]) < 100000,
                "missing or ambiguous app UID")
        result[role] = int(matches[0])
    require(len(set(result.values())) == len(ROLES), "expected four separate UIDs")
    return result


def proof(output, phase, nonce, uid):
    prefix = "INSTRUMENTATION_RESULT: opendune="
    lines = output.splitlines()
    require(len(lines) == 2 and lines[0].startswith(prefix)
            and lines[1] == "INSTRUMENTATION_CODE: -1", "incomplete instrumentation: " + phase)
    data = json.loads(lines[0][len(prefix):], object_pairs_hook=unique)
    keys = {"uid", "phase", "nonce"}
    if phase in ("before", "after"):
        keys.update(("rows", "grants", "attempts", "total", "writes", "private_count"))
    else:
        keys.add("result")
    require(type(data) is dict and set(data) == keys and data["phase"] == phase
            and data["nonce"] == nonce and type(data["uid"]) is int and data["uid"] == uid,
            "wrong probe response: " + phase)
    if "result" in data:
        require(type(data["result"]) is str, "invalid client result")
    else:
        require(type(data["attempts"]) is list and type(data["private_count"]) is int
                and type(data["total"]) is int, "invalid owner response")
        require(type(data["grants"]) is dict and set(data["grants"]) == set(ROLES[1:])
                and all(type(v) is bool for v in data["grants"].values()), "missing grants")
    return data


def reduce_proof(uids, before, after, clients, first, second):
    require(before["writes"] == before["attempts"] == [] and before["total"] == 0,
            "dirty initial journal")
    require(before["grants"] == after["grants"] ==
            {"agent": True, "peer": True, "outsider": False}, "incorrect fixture permissions")
    attempts = after["attempts"]
    require(len(attempts) == 3, "incomplete operation history")
    for row in attempts:
        require(type(row) is dict and set(row) == {"caller", "server", "pid", "result"}
                and all(type(row[k]) is int and row[k] > 0 for k in ("caller", "server", "pid"))
                and type(row["result"]) is str, "invalid owner history")
    require([r["pid"] for r in attempts] == [first, second, second] and first != second,
            "owner process replacement not established")
    results = [r["result"] for r in attempts]
    observed = {
        "separate_uids": all(r["caller"] == uids["agent"] and r["server"] == uids["gallery"]
                             for r in attempts),
        "peer_denied": clients["peer"] == "package-denied",
        "outsider_denied": clients["outsider"] == "permission-denied",
        "lost_and_replayed": (clients["drop"] == "missing" and clients["retry"] == "replay"
                              and results[:2] == ["committed", "replay"]),
        "conflict_denied": clients["conflict"] == results[2] == "conflict",
        "owner_restarted": first != second,
        "private_count": after["private_count"],
    }
    trace = {"before": before["rows"], "after": after["rows"],
             "writes": after["writes"], "total": after["total"]}
    return {"observed": observed, "trace": trace}


class GalleryLab(Lab):
    def absent(self, role):
        packages = self.shell("pm", "list", "packages", "-u").splitlines()
        require("package:android" in packages and "package:" + package(role) not in packages,
                "package present or no inventory: " + role)

    def installed(self, role, pin):
        self.check_boot()
        name = package(role)
        path = self.shell("pm", "path", name)
        match = re.fullmatch(r"package:(/data/app/(?:[A-Za-z0-9_~=-]+/)?"
                             + re.escape(name) + r"-[A-Za-z0-9_=-]+/base\.apk)", path)
        require(match, "unexpected installed APK path: " + role)
        base = match.group(1)
        require(self.shell("sha256sum", base).split() == [pin, base], "installed APK mismatch")
        self.check_boot()

    def remove(self, role, pin):
        self.installed(role, pin)
        require(self.adb("uninstall", package(role), timeout=35) == "Success", "cleanup failed")
        self.check_boot()
        self.absent(role)

    def run_once(self, blobs, nonce):
        self.check_lab()
        for role in ROLES:
            self.absent(role)
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as cleanup:
            for role in ROLES:
                self.check_boot()
                apk = Path(tmp, role + ".apk")
                apk.write_bytes(blobs[role])
                answer = self.adb("install", "--no-incremental", "-t", "-R", "--user", "0",
                                  str(apk), timeout=45)
                require(answer.splitlines()[-1:] == ["Success"], "install failed: " + role)
                pin = sha(blobs[role])
                cleanup.callback(self.remove, role, pin)
                self.installed(role, pin)
            return self.measure(nonce, sha(blobs["gallery"]))

    def measure(self, nonce, owner_pin):
        uids = uid_map(self.shell("pm", "list", "packages", "-U", "org.opendune."))

        def probe(role, phase):
            self.check_boot()
            runner = ".Observer" if role == "gallery" else "org.opendune.probe.Client"
            raw = self.adb("shell", "am", "instrument", "-w", "-r", "-e", "nonce", nonce,
                           "-e", "phase", phase, package(role) + "/" + runner, timeout=60)
            return proof(raw, phase, nonce, uids[role])

        owner = package("gallery")
        before = probe("gallery", "before")
        clients = {r: probe(r, "denied")["result"] for r in ("peer", "outsider")}
        clients["drop"] = probe("agent", "drop")["result"]
        self.installed("gallery", owner_pin)
        first = int(self.shell("pidof", owner))
        require(first > 0, "missing original owner")
        self.check_boot()
        self.shell("am", "force-stop", "--user", "0", owner)
        processes = self.shell("ps", "-A", "-o", "PID,NAME").splitlines()
        names = [s.split()[-1] for s in processes if s.strip()]
        require("system_server" in names and owner not in names, "owner still running")
        clients["retry"] = probe("agent", "retry")["result"]
        clients["conflict"] = probe("agent", "conflict")["result"]
        second = int(self.shell("pidof", owner))
        after = probe("gallery", "after")
        self.check_boot()
        require(uid_map(self.shell("pm", "list", "packages", "-U", "org.opendune.")) == uids,
                "app identities changed")
        return reduce_proof(uids, before, after, clients, first, second)


def run(raw):
    require(0 < len(raw) <= MAX_INPUT, "invalid request size")
    req = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(type(req) is dict and set(req) == {"case", "nonce", "candidate"}
            and all(type(v) is str for v in req.values()) and req["case"] == CASE
            and re.fullmatch("[a-f0-9]{32}", req["nonce"]), "invalid request")
    lab = GalleryLab()
    blobs = unpack(Path(req["candidate"]), lab.pin, setting("OBSERVERS_SHA256", "[a-f0-9]{64}"))
    return {"case": CASE, "nonce": req["nonce"], **lab.run_once(blobs, req["nonce"])}


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.stdin.buffer.read(MAX_INPUT + 1)), separators=(",", ":")))
    except (OSError, ValueError, BadZipFile, RuntimeError, subprocess.SubprocessError) as exc:
        print("OpenDune Android:", str(exc) if isinstance(exc, Invalid)
              else type(exc).__name__, file=sys.stderr)
        sys.exit(2)
