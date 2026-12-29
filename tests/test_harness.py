import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from opendune.boundary import edges, check
from opendune.cli import main
from opendune.contracts import Invalid, artifact, digest, load, parse
from opendune.runner import replay, verify
from opendune.verdict import classify, score

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/exports"


class Harness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "source"
        shutil.copytree(DEMO, self.folder)
        self.file = self.folder / "plan.json"
        self.pin = (self.folder / "plan.sha256").read_text().strip()
        self.sql = self.folder / "bound.sql"
        self.driver = self.folder / "drive.py"
        self.out = self.folder / "receipt.json"
        self.claims = self.folder / "requirements.json"

    def args(self):
        return (self.file, self.pin, self.claims, self.sql, self.out)

    def test_correct_and_replay(self):
        decision = verify(*self.args())
        self.assertEqual(decision["verdict"], "PASS")
        self.assertFalse(decision["release_authorized"])
        self.assertEqual(decision["checked"], 5)
        with patch("opendune.runner.invoke", side_effect=AssertionError):
            self.assertEqual(replay(*self.args(), decision["receipt_sha256"]), decision)
        events = json.loads(self.out.read_bytes())["observations"]
        self.assertEqual(len({r["nonce"] for r in events}), decision["checked"])
        if os.name == "posix":
            self.assertEqual(self.out.stat().st_mode & 0o077, 0)

    def test_implementation_error(self):
        self.sql = self.folder / "latest.sql"
        bad = verify(*self.args())
        self.assertEqual(bad["verdict"], "REJECT")
        self.assertEqual(bad["findings"][0]["kind"], "implementation")
        self.assertEqual(bad["findings"][0]["case"], "lost-refusal")

    def test_bad_requirement_obeyed(self):
        self.sql = self.folder / "latest.sql"
        self.claims = self.folder / "stale-requirement.json"
        out = verify(*self.args())
        self.assertEqual(out["findings"][0]["kind"], "requirement")
        self.assertEqual(out["verdict"], "REJECT")

    def test_missing_file_or_operation_binding(self):
        queries = {
            "other-file": "SELECT result FROM receipts WHERE op=:op AND owner=:user",
            "earlier-operation": ("SELECT result FROM receipts WHERE owner=:user AND file=:file "
                                  "ORDER BY rowid DESC LIMIT 1"),
        }
        for case, query in queries.items():
            with self.subTest(case=case):
                self.sql = self.folder / (case + ".sql")
                self.sql.write_text(query)
                self.out = self.folder / (case + ".json")
                result = verify(*self.args())
                self.assertEqual(result["verdict"], "REJECT")
                self.assertEqual([(f["case"], f["field"]) for f in result["findings"]],
                                 [(case, "shown")])
                self.assertEqual(replay(*self.args(), result["receipt_sha256"]), result)

    def test_requirement_and_implementation_disagree(self):
        self.claims = self.folder / "stale-requirement.json"
        self.assertEqual(verify(*self.args())["findings"][0]["kind"], "disagreement")

    def test_pin_before_execution(self):
        self.driver.write_text("raise Exception()")
        with patch("opendune.runner.invoke", side_effect=AssertionError):
            with self.assertRaisesRegex(Invalid, "pin"):
                verify(*self.args())
        self.assertFalse(self.out.exists())

    def test_claim_changes_block_replay(self):
        seal = verify(*self.args())["receipt_sha256"]
        self.claims = self.folder / "stale-requirement.json"
        with self.assertRaisesRegex(Invalid, "unbound"):
            replay(*self.args(), seal)

    def test_receipt_edited(self):
        seal = verify(*self.args())["receipt_sha256"]
        self.out.write_bytes(self.out.read_bytes().replace(b'"PASS"', b'"REJECT"'))
        with self.assertRaisesRegex(Invalid, "seal"):
            replay(*self.args(), seal)
        with self.assertRaisesRegex(Invalid, "verdict"):
            replay(*self.args(), artifact(self.out))

    def test_artifact_pin_and_new_candidate(self):
        with self.assertRaisesRegex(Invalid, "candidate"):
            verify(*self.args(), expected="0" * 64)
        seal = verify(*self.args(), expected=artifact(self.sql))["receipt_sha256"]
        self.sql.write_text("SELECT 1")
        with self.assertRaisesRegex(Invalid, "unbound"):
            replay(*self.args(), seal)

    def test_timeout_is_a_hold_and_claim_is_spent(self):
        doc = json.loads(self.file.read_bytes())
        doc["timeout"] = 1
        self.file.write_text(json.dumps(doc))
        self.driver.write_text("import time\ntime.sleep(30)")
        self.pin = load(self.file).pin
        with self.assertRaisesRegex(Invalid, "timeout"):
            verify(*self.args())
        self.assertEqual(self.out.stat().st_size, 0)
        with self.assertRaisesRegex(Invalid, "already"):
            verify(*self.args())

    def test_stale_result_stops_without_retry(self):
        marker = self.folder / "marker"
        self.driver.write_text(
            "import json,sys,pathlib\n"
            f"with pathlib.Path({str(marker)!r}).open('a') as f: f.write('x')\n"
            "t=json.load(sys.stdin)\n"
            "print(json.dumps({'case':t['case'],'nonce':'old','observed':{}}))")
        self.pin = load(self.file).pin
        with self.assertRaisesRegex(Invalid, "stale"):
            verify(*self.args())
        self.assertEqual(marker.read_text(), "x")
        self.assertEqual(self.out.stat().st_size, 0)

    def test_signal_cannot_be_a_json_pass(self):
        self.driver.write_text("print('PASS')\nraise SystemExit(5)")
        self.pin = load(self.file).pin
        with self.assertRaisesRegex(Invalid, "driver failed"):
            verify(*self.args())

    def test_json_grammar(self):
        for raw in (b'{"x":2,"x":2}', b'NaN', b'Infinity', b'1e9999', b'{}{}', b'\xff', b''):
            with self.subTest(raw=raw), self.assertRaises(Invalid):
                parse(raw)

    def test_no_unknown_or_missing_fields(self):
        with self.assertRaises(Invalid):
            classify({"x": True}, {"x": True}, {})
        self.assertTrue(classify({"x": True}, {"x": True}, {"x": 1}))
        with self.assertRaises(Invalid):
            classify({"x": True}, {"x": True}, {"x": True, "hidden": False})

    def test_midrun_drift(self):
        def invoke(plan, case, candidate):
            candidate.write_text("changed")
            return {"case": case, "nonce": "a" * 32, "observed": plan.cases[case]["goal"]}
        with patch("opendune.runner.invoke", side_effect=invoke) as stub:
            with self.assertRaisesRegex(Invalid, "drift"):
                verify(*self.args())
            self.assertEqual(stub.call_count, 1)

    @unittest.skipUnless(os.name == "posix", "POSIX permits moving open files")
    def test_lost_or_replaced_receipt_stops_before_next_case(self):
        for replace in (False, True):
            self.out = self.folder / f"receipt-{replace}.json"

            def move_receipt(plan, case, candidate):
                self.out.rename(self.out.with_suffix(".moved"))
                if replace:
                    self.out.touch()
                return {"case": case, "nonce": "a" * 32, "observed": plan.cases[case]["goal"]}

            with self.subTest(replace=replace), patch("opendune.runner.invoke", move_receipt):
                with self.assertRaisesRegex(Invalid, "receipt path"):
                    verify(*self.args())
                self.assertEqual(self.out.with_suffix(".moved").stat().st_size, 0)

    def test_receipt_bytes_checked_after_flush(self):
        def corrupt(fd):
            with self.out.open("r+b") as receipt:
                receipt.write(b"!")

        with patch("opendune.runner.os.fsync", side_effect=corrupt):
            with self.assertRaisesRegex(Invalid, "receipt bytes"):
                verify(*self.args())

    def test_repeated_challenge(self):
        plan = load(self.file)
        claims = json.loads(self.claims.read_bytes())
        events = [{"case": k, "nonce": "a" * 32, "observed": v} for k, v in claims.items()]
        with self.assertRaisesRegex(Invalid, "challenge"):
            score(plan, claims, events)

    def test_empty_suite_and_duplicate_ids(self):
        doc = json.loads(self.file.read_bytes())
        for cases in [[], doc["cases"] * 2]:
            self.file.write_text(json.dumps({**doc, "cases": cases}))
            with self.assertRaises(Invalid):
                load(self.file)

    def test_policy_symlink(self):
        link = self.folder / "link.py"
        link.symlink_to(self.driver)
        doc = json.loads(self.file.read_bytes())
        doc["driver"] = "link.py"
        self.file.write_text(json.dumps(doc))
        with self.assertRaises(Invalid):
            load(self.file)

    def test_hold_exit_code(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = main(["pin", str(self.folder / "absent.json")])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(stream.getvalue())["verdict"], "HOLD")


class Boundary(unittest.TestCase):
    rule = [{"from": "ui", "forbid": "store", "use": "api"}]

    def test_cycle_and_transitive(self):
        graph = edges("   ui.A   -> api.B   app\n   api.B -> ui.A app\n   api.B -> store.C app")
        self.assertEqual(check(graph, self.rule)[0]["chain"], ["ui.A", "api.B", "store.C"])

    def test_missing_source(self):
        with self.assertRaises(Invalid):
            check({"uix.Class": {"api.Proxy"}}, self.rule)

    def test_forbidden_subpackage_is_also_a_source(self):
        graph = {"app.ui.X": {"app.storage.C"}, "app.storage.C": {"java.lang.Object"}}
        rules = [{"from": "app", "forbid": "app.storage", "use": "app.api"}]
        self.assertEqual(check(graph, rules)[0]["chain"], ["app.ui.X", "app.storage.C"])
        graph["app.ui.X"] = {"app.api.C"}
        self.assertEqual(check(graph, rules), [])

    def test_incomplete(self):
        for report in ["", "a -> java.base", "    ui.A -> db.C not found"]:
            with self.assertRaises(Invalid):
                edges(report)


if __name__ == "__main__":
    unittest.main()
