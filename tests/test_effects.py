"""Positive, negative and inconclusive controls for the v2 effects protocol."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from opendune.cli import main
from opendune.contracts import Invalid, artifact, canonical, load, read
from opendune.effects import inspect_trace, validate_case
from opendune.runner import verify, replay

DEMO = Path(__file__).resolve().parents[1] / "examples" / "photos"


def row(*key, value=1):
    return {"key": list(key), "value": None if value is None else {"flag": value}}


def events(*rows):
    return [{"seq": i, **r} for i, r in enumerate(rows, 1)]


class Effects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "photos"
        shutil.copytree(DEMO, self.root)
        self.plan = self.root / "plan.json"
        self.pin = (self.root / "plan.sha256").read_text().strip()
        self.spec = self.root / "requirements.json"
        self.candidate = self.root / "bound.sql"
        self.out = self.root / "receipt.json"

    def args(self):
        return self.plan, self.pin, self.spec, self.candidate, self.out

    def run_and_replay(self, expected):
        result = verify(*self.args(), expected=artifact(self.candidate))
        self.assertEqual(result["verdict"], expected)
        self.assertFalse(result["release_authorized"])
        with patch("opendune.runner.invoke", side_effect=AssertionError):
            self.assertEqual(result, replay(*self.args(), result["receipt_sha256"]))
        return result

    def intent(self, expected):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = main(["check-intent", str(self.plan), "--pin", self.pin,
                         "--requirements", str(self.spec)])
        self.assertEqual(code, expected)
        return json.loads(stream.getvalue())

    def test_only_the_target_changes(self):
        aligned = self.intent(0)
        self.assertFalse(aligned["executed"])
        self.assertEqual(aligned["preflight"], "aligned")
        self.assertNotIn("verdict", aligned)
        passed = self.run_and_replay("PASS")
        self.assertEqual(passed["requirements_sha256"], aligned["requirements_sha256"])
        self.assertEqual(passed["version"], 2)
        trace = read(self.out)["observations"][0]["trace"]
        self.assertEqual([e["key"] for e in trace["writes"]], [["personal", "17"]])

    def test_wrong_twin_keeps_count(self):
        self.candidate = self.root / "twin.sql"
        rejected = self.run_and_replay("REJECT")
        self.assertEqual([f["key"] for f in rejected["findings"]],
                         [["personal", "17"], ["personal", "71"]])
        self.assertEqual(read(self.out)["observations"][0]["observed"]["private_count"], 1)

    def test_restored_peer_keeps_final_state(self):
        self.run_and_replay("PASS")
        good = read(self.out)["observations"][0]
        self.out = self.root / "bad.json"
        self.candidate = self.root / "restore.sql"
        rejected = self.run_and_replay("REJECT")
        bad = read(self.out)["observations"][0]
        self.assertEqual(good["observed"], bad["observed"])
        self.assertEqual(good["trace"]["after"], bad["trace"]["after"])
        self.assertEqual(bad["trace"]["total"], 3)
        self.assertEqual([f["key"] for f in rejected["findings"]], [["work", "17"]])

    def test_retry_without_guard_writes_twice(self):
        repeat = self.candidate.read_text().strip().replace(" AND shared=1", "")
        self.candidate.write_text(repeat + "\n" + repeat + "\n")
        result = self.run_and_replay("REJECT")
        self.assertEqual(len(result["findings"][0]["observed"]), 2)

    def test_update_outside_the_accounted_surface_does_not_pass(self):
        self.candidate.write_text("UPDATE photos SET label='new';")
        with self.assertRaisesRegex(Invalid, "driver failed"):
            verify(*self.args())
        self.assertEqual(self.out.stat().st_size, 0)

    def test_conflicting_claim_does_not_dispatch_even_if_candidate_agrees(self):
        claim = read(self.spec)
        claim["cases"]["revoke-one"]["writes"][0]["key"] = ["personal", "71"]
        self.spec.write_bytes(canonical(claim))
        self.candidate = self.root / "twin.sql"
        with patch("opendune.runner.invoke", side_effect=AssertionError):
            check = self.intent(1)
            result = self.run_and_replay("REJECT")
        self.assertEqual(result["phase"], "requirements")
        self.assertEqual(result["checked"], 0)
        self.assertEqual(result["findings"], check["findings"])
        self.assertEqual(read(self.out)["observations"], [])

    def test_false_is_not_zero_in_requirement(self):
        claim = read(self.spec)
        claim["cases"]["revoke-one"]["writes"][0]["value"]["shared"] = 0
        claim["cases"]["revoke-one"]["goal"]["private_count"] = True
        self.spec.write_bytes(canonical(claim))
        self.assertEqual({f["field"] for f in self.intent(1)["findings"]},
                         {"private_count", "writes"})

    def test_stale_or_unclear_intent_no_reservation(self):
        claim = read(self.spec)
        for changes in [{"status": "incomplete"}, {"status": "proposed-change"},
                        {"revision": "old"}, {"cases": {}}, {"approval": True}]:
            with self.subTest(changes=changes), patch("opendune.runner.invoke", side_effect=AssertionError):
                self.spec.write_bytes(canonical({**claim, **changes}))
                self.assertEqual(self.intent(2)["verdict"], "HOLD")
                with self.assertRaises(Invalid):
                    verify(*self.args())
                self.assertFalse(self.out.exists())

    def test_retired_or_under_review_policy(self):
        doc = read(self.plan)
        for state in ("needs-review", "retired"):
            doc["intent"]["state"] = state
            self.plan.write_bytes(canonical(doc))
            self.pin = load(self.plan).pin
            with self.assertRaisesRegex(Invalid, "goal needs review"):
                verify(*self.args())
            self.assertFalse(self.out.exists())

    def test_new_policy_requires_its_own_pin_and_claim(self):
        doc = read(self.plan)
        doc["intent"]["revision"] = "photo-sharing-v2"
        doc["cases"][0]["writes"][0]["key"] = ["personal", "71"]
        self.plan.write_bytes(canonical(doc))
        with self.assertRaisesRegex(Invalid, "pin mismatch"):
            verify(*self.args())
        self.pin = load(self.plan).pin
        with self.assertRaisesRegex(Invalid, "revision"):
            verify(*self.args())
        claim = read(self.spec)
        claim["revision"] = doc["intent"]["revision"]
        claim["cases"]["revoke-one"]["writes"] = doc["cases"][0]["writes"]
        self.spec.write_bytes(canonical(claim))
        self.candidate = self.root / "twin.sql"
        self.run_and_replay("PASS")

    def test_requirements_digest_is_bound_before_dispatch(self):
        saved = self.intent(0)["requirements_sha256"]
        doc = read(self.spec)
        doc["cases"]["revoke-one"]["writes"] = []
        self.spec.write_bytes(canonical(doc))
        with self.assertRaisesRegex(Invalid, "unexpected requirements"):
            verify(*self.args(), expected_claims=saved)
        self.assertFalse(self.out.exists())

    def test_required_order_checked_before_dispatch(self):
        policy, claim = read(self.plan), read(self.spec)
        writes = [row("revoke"), row("publish")]
        policy["cases"][0].update(writes=writes, precedes=[[1, 2]])
        self.plan.write_bytes(canonical(policy))
        self.pin = load(self.plan).pin
        claim["cases"]["revoke-one"]["writes"] = list(reversed(writes))
        self.spec.write_bytes(canonical(claim))
        with patch("opendune.runner.invoke", side_effect=AssertionError):
            blocked = self.run_and_replay("REJECT")
        self.assertEqual(blocked["checked"], 0)
        self.assertEqual(blocked["findings"], [{
            "case": "revoke-one", "kind": "requirement", "field": "precedes",
            "goal": [1, 2], "keys": [["revoke"], ["publish"]], "requirement": [2, 1]}])

    def test_invalid_first_trace_stops_before_second_case(self):
        doc, claim = read(self.plan), read(self.spec)
        doc["cases"].append({**doc["cases"][0], "id": "second"})
        claim["cases"]["second"] = claim["cases"]["revoke-one"]
        self.spec.write_bytes(canonical(claim))
        self.plan.write_bytes(canonical(doc))
        self.pin = load(self.plan).pin
        event = {"case": "revoke-one", "nonce": "a" * 32, "observed": {"private_count": 1},
                 "trace": {"before": [], "writes": [], "after": [], "total": 0}}
        with patch("opendune.runner.invoke", return_value=event) as invoke:
            with self.assertRaisesRegex(Invalid, "initial state"):
                verify(*self.args())
            self.assertEqual(invoke.call_count, 1)

    def test_replay_recomputes_trace_instead_of_trusting_verdict(self):
        self.run_and_replay("PASS")
        receipt = read(self.out)
        trace = receipt["observations"][0]["trace"]
        trace["writes"].append({**trace["writes"][0], "seq": 2})
        trace["total"] = 2
        self.out.write_bytes(canonical(receipt) + b"\n")
        with self.assertRaisesRegex(Invalid, "verdict drift"):
            replay(*self.args(), artifact(self.out))


class Journal(unittest.TestCase):
    def setUp(self):
        self.a = row("12", "34")
        self.b = row("123", "4")
        self.deleted = row("12", "34", value=None)
        self.case = {"before": [self.a, self.b], "writes": [self.deleted]}
        self.trace = {"before": [self.b, self.a], "writes": events(self.deleted),
                      "total": 1, "after": [self.b]}

    def test_tuple_keys_and_snapshot_order(self):
        self.assertEqual(inspect_trace("delete", self.case, self.trace), [])
        self.trace.update(writes=events(row("123", "4", value=None)), after=[self.a])
        self.assertEqual(len(inspect_trace("delete", self.case, self.trace)), 2)

    def test_create_then_remove_is_still_a_write(self):
        self.case.update(before=[], writes=[])
        trace = {"before": [], "writes": events(self.a, self.deleted), "total": 2, "after": []}
        self.assertEqual(len(inspect_trace("undo", self.case, trace)), 1)

    def test_independent_writes_can_commute(self):
        self.case.update(before=[], writes=[self.a, self.b])
        trace = {"before": [], "writes": events(self.b, self.a), "total": 2,
                 "after": [self.a, self.b]}
        self.assertEqual(inspect_trace("both", self.case, trace), [])

    def test_required_order_with_repeated_identity_and_free_metric(self):
        log = row("metric")
        case = {"before": [], "writes": [self.a, log, self.deleted, self.b],
                "precedes": [[3, 4]]}
        validate_case(case)
        trace = {"before": [], "writes": events(self.a, self.deleted, self.b, log),
                 "after": [self.b, log], "total": 4}
        self.assertEqual(inspect_trace("transfer", case, trace), [])
        trace["writes"] = events(self.a, self.b, self.deleted, log)
        issues = inspect_trace("transfer", case, trace)
        self.assertEqual([i["observed"] for i in issues], [[3, 2]])
        self.assertEqual(issues[0]["kind"], "implementation")

    def test_precedence_rejects_bad_goal_indices(self):
        for edges in (None, [[0, 1]], [[2, 1]], [[1, 1]], [[1, 3]], [[1, 2], [1, 2]],
                      [[True, 2]], [[1, 2.0]], [[1]], [1, 2], [[1, 2, 1]]):
            with self.subTest(edges=edges), self.assertRaises(Invalid):
                validate_case({"before": [], "writes": [self.a, self.b], "precedes": edges})

    def test_no_evidence_is_not_zero_writes(self):
        self.case.update(before=[], writes=[])
        trace = {"before": [], "writes": [], "total": 0, "after": []}
        self.assertEqual(inspect_trace("none", self.case, trace), [])
        for field in trace:
            incomplete = dict(trace)
            del incomplete[field]
            with self.assertRaises(Invalid):
                inspect_trace("none", self.case, incomplete)

    def test_inconsistent_evidence(self):
        for patch_ in ({"before": [self.b]}, {"after": [self.a]}, {"total": True},
                       {"total": 2}, {"writes": []}, {"after": [self.b] * 2},
                       {"after": [row("123", "4", value=True)]},
                       {"writes": [{"seq": True, **self.deleted}]},
                       {"writes": [{"seq": 2, **self.deleted}]},
                       {"writes": events(row("absent", value=None))},
                       {"writes": events(row(1))}, {"extra": True}):
            with self.subTest(change=patch_), self.assertRaises(Invalid):
                inspect_trace("delete", self.case, {**deepcopy(self.trace), **patch_})


if __name__ == "__main__":
    unittest.main()
