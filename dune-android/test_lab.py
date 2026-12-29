"""Simulate the lab control plane without running an emulator or an ADB server."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import hashlib
import unittest
from unittest.mock import Mock, patch

import lab
from identity import cold


def samples():
    return [dict(at_ms=i * 20000, home=True, focus="same", probe_ms=1200) for i in range(4)]


class Readiness(unittest.TestCase):
    def test_requires_four_matching_home_samples_over_a_minute(self):
        self.assertTrue(cold.stable(samples()))
        self.assertFalse(cold.stable(samples()[1:]))
        for problem in (dict(at_ms=59999), dict(home=False), dict(focus="other"),
                        dict(probe_ms=0), dict(probe_ms=5500)):
            batch = samples()
            batch[-1].update(problem)
            self.assertFalse(cold.stable(batch))
            self.assertTrue(cold.stable(batch + samples()))

    def test_no_ambient_serial_or_proxy_in_guest(self):
        hostile = {"ANDROID_SERIAL": "unknown", "ADB_SERVER_SOCKET": "tcp:unknown:5037",
                   "HTTPS_PROXY": "invalid", "ADB_VENDOR_KEYS": "unused"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", hostile):
            folder = Path(tmp)
            guest = cold.Guest(folder, folder, Mock())
            self.assertTrue(set(guest.env).isdisjoint(hostile))
            self.assertEqual(guest.env["OPENDUNE_SERIAL"], "emulator-5586")
            self.assertEqual(guest.env["OPENDUNE_ADB_PORT"], "5047")
            self.assertEqual(guest.env["HOME"], tmp)
            self.assertIn("fastboot.forceColdBoot=yes", (guest.avd / "config.ini").read_text())

    def test_wrong_guest_is_rejected_before_settings_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            guest = cold.Guest(Path(tmp), Path(tmp), Mock())
            with patch.object(guest, "shell", return_value="0") as shell:
                with self.assertRaisesRegex(ValueError, "wrong lab target"):
                    guest.settle()
                shell.assert_called_once_with("getprop", "ro.boot.qemu")

    def test_boot_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            guest = cold.Guest(Path(tmp), Path(tmp), Mock())
            guest.boot_id = "1" * 36
            values = ["1", "ranchu", "34", guest.name, "0", "abcabcab-1234-1234-1234-0123456789ab"]
            with patch.object(guest, "shell", side_effect=values), patch.object(
                    guest, "command", return_value=guest.name + "\nOK"):
                with self.assertRaisesRegex(ValueError, "changed boot"):
                    guest.identity()

    def test_disk_floor_and_overload(self):
        with patch.object(cold.shutil, "disk_usage") as usage, patch.object(
                cold.os, "getloadavg") as load, patch.object(cold.os, "cpu_count", return_value=8):
            usage.return_value.free = 4095 * 1048576
            load.return_value = (1, 1, 1)
            with self.assertRaisesRegex(ValueError, "4096"):
                cold.Budget(".").admit()
            usage.return_value.free = 2047 * 1048576
            with self.assertRaisesRegex(ValueError, "floor"):
                cold.Budget(".").check()
            usage.return_value.free = 8000 * 1048576
            load.return_value = (22, 1, 1)
            with self.assertRaisesRegex(ValueError, "floor"):
                cold.Budget(".").check()

    def test_scratch_cleanup_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cold, "SCRATCH", Path(tmp)):
            with self.assertRaisesRegex(ValueError, "test"):
                with cold.private_work() as work:
                    (work / "owned").touch()
                    raise ValueError("test")
            self.assertFalse(work.exists())

    def test_occupied_port_no_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            guest = cold.Guest(Path(tmp), Path(tmp), Mock())
            with patch.object(cold, "check_ports", side_effect=OSError("busy")), patch.object(
                    cold.subprocess, "Popen") as start:
                with self.assertRaises(OSError):
                    with guest.powered():
                        self.fail("not admitted")
                start.assert_not_called()

    def test_private_server_uses_supported_port_and_no_all_interfaces_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            guest = cold.Guest(Path(tmp), Path(tmp), Mock())
            with patch.object(cold, "check_ports"), patch.object(cold.subprocess, "Popen") as start:
                start.return_value.poll.return_value = 1
                with self.assertRaisesRegex(ValueError, "server exited"):
                    with guest.powered():
                        self.fail("not admitted")
                self.assertEqual(start.call_count, 1)
                self.assertEqual(start.call_args[0][0][1:], [
                    "-P", "5047", "--one-device", "OPENDUNE_NO_USB", "server", "nodaemon"])

    def test_untrusted_seed_no_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            guest = cold.Guest(Path(tmp), Path(tmp), Mock())
            (Path(tmp) / cold.DISKS[0]).write_text("not read-only")
            with self.assertRaisesRegex(ValueError, "seed drift"):
                guest.prepare(Path(tmp), {cold.DISKS[0]: "0" * 64})
            self.assertFalse((guest.avd / cold.DISKS[0]).exists())


class SystemWait(unittest.TestCase):
    window = "mCurrentFocus=Window{abc123 u0 Application Not Responding: com.android.systemui}"
    xml = """<hierarchy rotation="0"><node package="android" resource-id="android:id/alertTitle"
        text="System UI isn't responding" /><node package="android" resource-id="android:id/aerr_close"
        clickable="true" bounds="[40,500][500,550]" />
        <node package="android" resource-id="android:id/aerr_wait" class="android.widget.Button"
        clickable="true" enabled="true" text="Wait" bounds="[40,550][500,650]" /></hierarchy>
        UI hierarchy dumped to: /dev/tty"""

    def probes(self):
        return [dict(home=False, focus=hashlib.sha256(self.window.encode()).hexdigest(),
                     anr="com.android.systemui", at_ms=i * 20000, probe_ms=1200)
                for i in range(3)]

    def test_only_exact_button_on_system_dialog(self):
        self.assertEqual(cold.wait_button(self.window, self.xml), (270, 600))
        for old, new in (("Wait", "Close"), ("System UI", "App"), ("android:id/aerr_wait", "other"),
                         ('package="android"', 'package="app"'), ("[500,650]", "[550,650]"),
                         ('enabled="true"', 'enabled="false"'), ("[500,550]", "[500,625]"),
                         ('rotation="0"', 'rotation="1"'), ("</hierarchy>", "")):
            with self.subTest(change=old), self.assertRaises(ValueError):
                cold.wait_button(self.window, self.xml.replace(old, new))
        with self.assertRaises(ValueError):
            cold.wait_button(self.window.replace("systemui", "other"), self.xml)

    def test_change_in_focus_blocks_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            guest = cold.Guest(Path(tmp), Path(tmp), Mock())
            guest.clean = Mock()
            guest.identity = Mock()
            guest.focus = Mock(side_effect=[self.window, self.window, "other"])
            guest.command = Mock(return_value=self.xml)
            guest.shell = Mock()
            guest.recover(self.window, self.probes())
            guest.shell.assert_not_called()
            self.assertFalse(guest.used)

    def test_one_wait_before_dispatch_and_no_coordinate_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            guest = cold.Guest(Path(tmp), Path(tmp), Mock())
            guest.clean = Mock()
            guest.identity = Mock()
            guest.focus = Mock(return_value=self.window)
            guest.command = Mock(return_value=self.xml)
            guest.shell = Mock()
            history = self.probes()
            with self.assertRaises(ValueError):
                guest.recover(self.window, history[:2])
            guest.recover(self.window, history)
            self.assertEqual(history[-1]["wait"], "com.android.systemui")
            with self.assertRaises(ValueError):
                guest.recover(self.window, history)
            guest.admitted = True
            guest.used.clear()
            with self.assertRaises(ValueError):
                guest.recover(self.window, history)
            guest.shell.assert_called_once_with("input", "tap", "270", "600")

    def test_recovery_requires_four_new_clean_samples(self):
        before = self.probes()
        before[-1]["wait"] = before[-1]["anr"]
        clean = [dict(s, at_ms=s["at_ms"] + 60000) for s in samples()]
        self.assertEqual(cold.verify_samples(before + clean), 1)
        self.assertEqual(cold.verify_samples(clean), 0)
        for bad in (before + clean[:-1], before[1:] + clean,
                    [dict(before[0], wait=before[0]["anr"])] + before[1:] + clean):
            with self.assertRaises(ValueError):
                cold.verify_samples(bad)


class Series(unittest.TestCase):
    def test_bad_pin_before_reserving_output(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(lab, "review", return_value={}):
            path = Path(tmp) / "series"
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                lab.run(Path(tmp), path, 1, "0" * 64)
            self.assertFalse(path.exists())

    def test_audit_requires_external_seal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            lab.write(path / "series.json", {"success": True})
            with self.assertRaisesRegex(ValueError, "seal"):
                lab.audit(path, "0" * 64)
            lab.write(path / "failure.json", {"verdict": "HOLD"})
            with self.assertRaisesRegex(ValueError, "failure record"):
                lab.audit(path, lab.digest(path / "series.json"))

    def test_reuse_of_boot_or_challenge_fails_audit(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                lab, "local_review", return_value={}), patch.object(
                lab, "audit_trio", return_value={"same"}):
            path = Path(tmp)
            review = {"local": {}}
            base = dict(samples=samples(), receipts={}, kernel_ms=1, cleaned=True)
            for n, second in enumerate(("a", "b")):
                folder = path / str(n)
                folder.mkdir()
                data = dict(review=review, review_sha256=lab.fingerprint(review),
                            seed_disks=dict.fromkeys(cold.DISKS, "unused"),
                            release_authorized=False, cleaned=True, target=2, seed={"boot": "c" * 64},
                            boots=[dict(base, boot=k * 64) for k in ("a", second)])
                lab.write(folder / "series.json", data)
                with self.assertRaisesRegex(ValueError, "boot record|challenge reused"):
                    lab.audit(folder, lab.digest(folder / "series.json"))

    def test_failed_control_stops_series_and_reclaims_workspace(self):
        seen = []

        @contextmanager
        def powered():
            seen.append(True)
            yield {"boot": str(len(seen))}

        with tempfile.TemporaryDirectory() as tmp, patch.object(cold, "SCRATCH", Path(tmp)), patch.object(
                lab, "review", return_value={"local": {}}) as review, patch.object(
                lab, "Budget"), patch.object(lab, "Guest") as guest, patch.object(
                lab, "run_checks", side_effect=ValueError("control held")) as run:
            guest.return_value.powered.side_effect = powered
            guest.return_value.seal.return_value = {}
            path = Path(tmp) / "series"
            with self.assertRaisesRegex(ValueError, "control held"):
                lab.run(Path(tmp), path, 10, lab.fingerprint(review.return_value))
            self.assertEqual(len(seen), 2)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(list(Path(tmp).iterdir()), [path])
            self.assertTrue((path / "start.json").exists())
            self.assertFalse((path / "series.json").exists())
            self.assertEqual(lab.read(path / "failure.json")["completed"], 0)
            self.assertEqual(lab.read(path / "failure.json")["verdict"], "HOLD")


if __name__ == "__main__":
    unittest.main()
