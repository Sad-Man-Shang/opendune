"""Unit tests use synthetic command responses only. No SDK, daemon or device required."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import driver


NONCE = "ab" * 16
BOOT = "aaaabbbb-1111-2222-3333-aaaabbbbcccc"
PROOF = {
    "nonce": NONCE,
    "client_uid": 10102, "client_pid": 849, "caller_uid": 10102, "caller_pid": 849,
    "provider_uid": 10102, "provider_pid": 862, "dropped": True,
    "before_count": 1, "before_id": 8, "before_linked": True,
    "retry_id": 8, "replayed": True, "denied": True,
    "reopened": True, "after_linked": True, "after_count": 1, "after_id": 8,
}
GOAL = json.loads(Path(__file__).with_name("requirements.json").read_text())[driver.CASE]
PACKAGE = driver.PACKAGE
BASE = "/data/app/~~AbC-2==/" + PACKAGE + "-wZ_9==/base.apk"
PIN = hashlib.sha256(b"synthetic").hexdigest()


def report(**changes):
    payload = json.dumps(dict(PROOF, **changes))
    return "INSTRUMENTATION_RESULT: opendune=" + payload + "\nINSTRUMENTATION_CODE: -1\n"


class ProofTests(unittest.TestCase):
    def test_good_and_contradictory_observations(self):
        self.assertEqual(driver.observations(report(), NONCE), GOAL)
        problems = [
            ({"caller_uid": 10001}, "same_uid"),
            ({"provider_pid": 849}, "different_pid"),
            ({"caller_pid": 1000}, "different_pid"),
            ({"before_count": 0}, "receipt_dropped"),
            ({"retry_id": 9}, "retry_replayed"),
            ({"after_count": 2}, "effect_count"),
            ({"denied": False}, "cross_scope_denied"),
            ({"after_id": 10}, "persisted_after_reopen"),
            ({"reopened": False}, "persisted_after_reopen"),
        ]
        for change, key in problems:
            with self.subTest(change=change):
                facts = driver.observations(report(**change), NONCE)
                self.assertNotEqual(facts[key], GOAL[key])

    def test_malformed_or_ambiguous_output_is_not_evidence(self):
        valid = report()
        for bad in ("", valid + valid, valid + "unexpected", report(extra=42),
                    report(nonce="ef" * 16), report(dropped=1), report(after_id=True),
                    report(client_uid=0), report(before_count=-1), report(after_id=2**53),
                    valid.replace("CODE: -1", "CODE: 0"),
                    valid.replace("{", '{"denied":false,'),
                    valid.replace('"dropped": true, ', '')):
            with self.subTest(output=bad), self.assertRaises(ValueError):
                driver.observations(bad, NONCE)


class LabTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.apk = Path(folder.name, "input.apk")
        self.apk.write_bytes(b"synthetic")
        self.raw = json.dumps({"candidate": str(self.apk), "case": driver.CASE,
                               "nonce": NONCE}).encode()
        env = patch.dict(os.environ, {
            "OPENDUNE_SERIAL": "emulator-5558", "OPENDUNE_ADB_PORT": "5147",
            "OPENDUNE_AVD": "DuneDemo34", "OPENDUNE_BOOT_ID": BOOT,
            "OPENDUNE_APK_SHA256": PIN, "OPENDUNE_ADB": sys.executable,
            "ANDROID_SERIAL": "never-select", "ADB_SERVER_SOCKET": "tcp:ignore:9000",
            "HOME": folder.name, "ANDROID_USER_HOME": folder.name,
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.commands = []
        self.installed = self.ran = False
        self.proof = report()
        self.readings = {
            "shell cat /proc/sys/kernel/random/boot_id": BOOT,
            "shell getprop ro.boot.qemu": "1",
            "shell getprop ro.build.version.sdk": "34",
            "emu avd name": "DuneDemo34\r\nOK",
            "shell am get-current-user": "0",
            "shell settings get global airplane_mode_on": "1",
            "shell settings get global wifi_on": "0",
            "shell cmd wifi status": "Wifi is disabled\nWifi scanning is always available",
            "shell pm path " + PACKAGE: "package:" + BASE,
            "shell sha256sum " + BASE: PIN + "  " + BASE,
        }
        self.after_probe = {}
        mock_run = patch.object(driver.subprocess, "run", side_effect=self.fake)
        mock_run.start()
        self.addCleanup(mock_run.stop)

    def fake(self, argv, **kwargs):
        self.assertEqual(argv[:7], [sys.executable, "-H", "127.0.0.1", "-P", "5147",
                                    "-s", "emulator-5558"])
        self.assertNotIn("ADB_SERVER_SOCKET", kwargs["env"])
        self.assertNotIn("ANDROID_SERIAL", kwargs["env"])
        self.assertEqual(kwargs["env"]["ANDROID_USER_HOME"], os.environ["HOME"])
        command = " ".join(argv[7:])
        self.commands.append(command)
        if command == "shell pm list packages -u":
            value = "package:android" + ("\npackage:" + PACKAGE if self.installed else "")
        elif argv[7] == "install":
            self.assertFalse(self.installed)
            self.assertIn("-R", argv)
            self.assertNotEqual(Path(argv[-1]), self.apk)
            self.assertEqual(Path(argv[-1]).read_bytes(), b"synthetic")
            self.installed = True
            value = "Performing Streamed Install\nSuccess"
        elif command == "shell am instrument -w -r -e nonce " + NONCE + " " + PACKAGE + "/.ReceiptProbe":
            self.assertTrue(self.installed)
            self.ran = True
            self.readings.update(self.after_probe)
            value = self.proof
        elif command == "uninstall " + PACKAGE:
            self.assertTrue(self.installed)
            self.installed = False
            value = "Success"
        else:
            value = self.readings[command]
        return subprocess.CompletedProcess(argv, 0, value.encode() + b"\n", b"")

    def test_full_lifecycle(self):
        self.assertEqual(driver.run(self.raw), {"case": driver.CASE, "nonce": NONCE, "observed": GOAL})
        self.assertTrue(self.ran)
        self.assertFalse(self.installed)
        self.assertEqual(self.commands.count("shell sha256sum " + BASE), 2)

    def test_invalid_request_or_pin_before_any_commands(self):
        for raw in (self.raw.replace(NONCE.encode(), b"bad;cmd"),
                    self.raw.replace(b"binder-receipt", b"other"),
                    self.raw.replace(b"{", b'{"nonce":0,'),
                    self.raw.replace(str(self.apk).encode(), b"relative.apk")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                driver.run(raw)
        for key, value in (("SERIAL", "physical"), ("SERIAL", "emulator-5554 -d"),
                           ("ADB_PORT", ""), ("AVD", ""), ("BOOT_ID", "unknown"),
                           ("APK_SHA256", "1" * 64)):
            with self.subTest(key=key), patch.dict(os.environ, {"OPENDUNE_" + key: value}):
                with self.assertRaises(driver.Invalid):
                    driver.run(self.raw)
        self.assertEqual(self.commands, [])

    def test_refuse_unsafe_lab_before_install(self):
        for cmd in list(self.readings)[:8]:
            with self.subTest(cmd=cmd), patch.dict(self.readings, {cmd: "unexpected"}):
                with self.assertRaises(driver.Invalid):
                    driver.run(self.raw)
        self.assertFalse(any(c.startswith(("install ", "uninstall ")) for c in self.commands))

    def test_existing_package_untouched(self):
        self.installed = True
        with self.assertRaises(driver.Invalid):
            driver.run(self.raw)
        self.assertTrue(self.installed)
        self.assertFalse(self.ran)
        self.assertFalse(any(c.startswith(("install ", "uninstall ")) for c in self.commands))

    def test_bad_install_hash_prevents_probe_and_cleanup(self):
        self.readings["shell sha256sum " + BASE] = "0" * 64 + "  " + BASE
        with self.assertRaises(driver.Invalid):
            driver.run(self.raw)
        self.assertFalse(self.ran)
        self.assertTrue(self.installed)

    def test_invalid_proof_still_cleans_verified_package(self):
        self.proof = report(nonce="cc" * 16)
        with self.assertRaises(driver.Invalid):
            driver.run(self.raw)
        self.assertTrue(self.ran)
        self.assertFalse(self.installed)

    def test_boot_or_digest_change_blocks_cleanup(self):
        for key in ("shell cat /proc/sys/kernel/random/boot_id", "shell sha256sum " + BASE):
            with self.subTest(key=key), patch.dict(self.readings):
                self.installed = self.ran = False
                self.after_probe = {key: "changed"}
                with self.assertRaises(driver.Invalid):
                    driver.run(self.raw)
                self.assertTrue(self.ran and self.installed)
        self.assertNotIn("uninstall " + PACKAGE, self.commands)


if __name__ == "__main__":
    unittest.main()
