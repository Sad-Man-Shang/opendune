"""Synthetic ADB transcript controls. No device is selected or contacted."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

from identity import observe as lab

NONCE = "ab" * 16
UIDS = {role: 10110 + i for i, role in enumerate(lab.ROLES)}
LIST = "\n".join(f"package:{lab.package(r)} uid:{u}" for r, u in UIDS.items())
GRANTS = {"agent": True, "peer": True, "outsider": False}
BEFORE = {"attempts": [], "total": 0, "rows": [], "writes": [],
          "grants": GRANTS, "private_count": 0}
AFTER = {**BEFORE, "attempts": [
    {"caller": UIDS["agent"], "server": UIDS["gallery"], "pid": pid, "result": result}
    for pid, result in ((400, "committed"), (600, "replay"), (600, "conflict"))],
    "private_count": 1}
CLIENTS = {"drop": "missing", "retry": "replay", "conflict": "conflict",
           "peer": "package-denied", "outsider": "permission-denied"}
BLOBS = {role: role.encode() for role in lab.ROLES}
GOAL = json.loads((Path(__file__).parent / "identity.json").read_bytes())["cases"][0]["goal"]


def proof(role, phase):
    obj = {"uid": UIDS[role], "phase": phase, "nonce": NONCE}
    if role == "gallery":
        obj.update(BEFORE if phase == "before" else AFTER)
    else:
        obj["result"] = CLIENTS[role if phase == "denied" else phase]
    return "INSTRUMENTATION_RESULT: opendune=" + json.dumps(obj) + "\nINSTRUMENTATION_CODE: -1"


class Transcript(lab.GalleryLab):
    def __init__(self):
        self.steps = []
        self.pids = iter([400, 600])
        self.stopped = False

    def check_lab(self):
        self.steps.append("preflight")

    def check_boot(self):
        self.steps.append("check")

    def installed(self, role, pin):
        self.steps.append("verify-" + role)
        lab.require(pin == lab.sha(BLOBS[role]), "not the installed APK")

    def absent(self, role):
        self.steps.append("absent-" + role)

    def adb(self, *args, **kwargs):
        if args[0] == "install":
            lab.require("-R" in args and "-t" in args and "--user" in args, "unguarded install")
            self.steps.append("install-" + Path(args[-1]).stem)
            return "Success"
        if args[0] == "uninstall":
            self.steps.append("remove-" + args[-1].split(".")[-1])
            return "Success"
        if args[0:4] == ("shell", "pm", "list", "packages"):
            return LIST
        if args[0:3] == ("shell", "am", "instrument"):
            role = args[-1].split("/")[0].split(".")[-1]
            phase = args[-2]
            self.steps.append(phase)
            return proof(role, phase)
        if args[0:2] == ("shell", "pidof"):
            return str(next(self.pids))
        if args == ("shell", "am", "force-stop", "--user", "0", "org.opendune.gallery"):
            self.stopped = True
            self.steps.append("stop")
            return ""
        if args == ("shell", "ps", "-A", "-o", "PID,NAME") and self.stopped:
            return "PID NAME\n100 system_server"
        raise AssertionError(args)


class AndroidIdentity(unittest.TestCase):
    def test_immutable_members(self):
        observers = {r: lab.sha(b) for r, b in BLOBS.items() if r != "agent"}
        pins = lab.sha(BLOBS["agent"]), lab.sha(json.dumps(
            observers, sort_keys=True, separators=(",", ":")).encode())
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "controls.zip"
            for change in ("clean", "outsider", "agent", "extra", "compressed"):
                with ZipFile(file, "w", compression=ZIP_DEFLATED if change == "compressed" else 0) as z:
                    for role, data in BLOBS.items():
                        z.writestr(role + ".apk", b"different" if change == role else data)
                    if change == "extra":
                        z.writestr("extra.apk", b"extra")
                if change == "clean":
                    self.assertEqual(lab.unpack(file, *pins), BLOBS)
                else:
                    with self.subTest(change=change), self.assertRaises(lab.Invalid):
                        lab.unpack(file, *pins)

    def test_requires_four_distinct_uids(self):
        self.assertEqual(lab.uid_map(LIST), UIDS)
        for text in (LIST.splitlines()[0], LIST + "\n" + LIST, LIST.replace("10111", "10110")):
            with self.assertRaises(lab.Invalid):
                lab.uid_map(text)

    def test_probes_bound_to_phase_uid_and_nonce(self):
        text = proof("peer", "denied")
        for wrong in (text + "\n", text.replace("denied", "drop"),
                      text.replace(NONCE, "a" * 32), text.replace("10111", "10112"),
                      text.replace("-1", "0"), text + "\nextra"):
            if wrong == text + "\n":
                self.assertEqual(lab.proof(wrong, "denied", NONCE, UIDS["peer"])["uid"], UIDS["peer"])
                continue
            with self.assertRaises(lab.Invalid):
                lab.proof(wrong, "denied", NONCE, UIDS["peer"])

    def test_expected_transcript(self):
        device = Transcript()
        answer = device.run_once(BLOBS, NONCE)
        self.assertEqual(answer["observed"], GOAL)
        self.assertLess(device.steps.index("drop"), device.steps.index("stop"))
        self.assertLess(device.steps.index("stop"), device.steps.index("retry"))
        self.assertEqual([x for x in device.steps if x.startswith("remove-")],
                         ["remove-" + r for r in reversed(lab.ROLES)])

    def test_measured_wrong_grant_and_missing_history_are_distinct(self):
        bad = dict(CLIENTS, peer="committed")
        observed = lab.reduce_proof(UIDS, BEFORE, AFTER, bad, 400, 600)["observed"]
        self.assertFalse(observed["peer_denied"])
        dirty = deepcopy(AFTER)
        dirty["grants"]["outsider"] = True
        for after in (dirty, {**AFTER, "attempts": []}, {**AFTER, "attempts": [None] * 3}):
            with self.assertRaises(lab.Invalid):
                lab.reduce_proof(UIDS, BEFORE, after, CLIENTS, 400, 600)

    def test_restart_requires_independent_process_evidence(self):
        for first, second in ((400, 400), (500, 600), (400, 700)):
            with self.assertRaises(lab.Invalid):
                lab.reduce_proof(UIDS, BEFORE, AFTER, CLIENTS, first, second)

    def test_cleanup_on_probe_failure(self):
        device = Transcript()
        with patch.object(device, "measure", side_effect=lab.Invalid("missing evidence")):
            with self.assertRaisesRegex(lab.Invalid, "missing evidence"):
                device.run_once(BLOBS, NONCE)
        self.assertEqual(sum(s.startswith("remove-") for s in device.steps), 4)

    def test_preserve_foreign_installation(self):
        device = Transcript()

        def installed(role, pin):
            if role == "peer":
                raise lab.Invalid("wrong hash")

        with patch.object(device, "installed", installed), self.assertRaisesRegex(lab.Invalid, "wrong hash"):
            device.run_once(BLOBS, NONCE)
        self.assertNotIn("remove-peer", device.steps)
        self.assertIn("remove-gallery", device.steps)
        self.assertNotIn("install-agent", device.steps)

    def test_boot_change_blocks_uninstall(self):
        device = Transcript()
        # Use the real installed() check instead of its transcript shortcut.
        device.installed = lab.GalleryLab.installed.__get__(device)
        with patch.object(device, "check_boot", side_effect=lab.Invalid("boot changed")):
            with self.assertRaisesRegex(lab.Invalid, "boot changed"):
                device.remove("agent", lab.sha(BLOBS["agent"]))
        self.assertNotIn("remove-agent", device.steps)


if __name__ == "__main__":
    unittest.main()
