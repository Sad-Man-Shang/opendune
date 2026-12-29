---
name: opendune-verify
description: Reproduce and verify a product change using an approved OpenDune plan, candidate and replayable decision. Use when checking an implementation or requirement against independent observed behavior.
---

# Verify one feature

1. Locate a reviewed plan, a separately supplied trusted pin, a requirements file, the candidate artifact and an isolated worker. Stop on missing inputs. Never change the trusted source to make a test pass.
2. Use `python3 -m opendune map PLAN` to match the user journey to a case. Read the driver instructions. Identify the external action, authorization, expected state and cleanup owner.
3. For a version 2 plan, run `python3 -m opendune check-intent PLAN --pin PIN --requirements SPEC` before implementation. Stop on a conflict or pending decision. Carry the independently reviewed requirements digest forward. Confirm the observer covers collateral changes and relevant external effects.
4. Run `python3 -m opendune doctor PLAN --requirements SPEC --candidate ARTIFACT`. This checks inputs only. Verify the actual device or service separately. Compare the artifact hash with the build record.
5. On a disposable target, run `python3 -m opendune run PLAN --pin PIN --requirements SPEC --candidate ARTIFACT --candidate-sha256 DIGEST --receipt NEW_PATH`. Add `--requirements-sha256 REVIEWED_DIGEST` to bind the reviewed proposal. Preserve stdout and the receipt in restricted storage. An interrupted write may already have taken effect.
6. A REJECT points to implementation, requirement or disagreement. Reproduce the observed field before fixing. Escalate conflicting goals. A HOLD calls for an intent, environment or evidence investigation. Do not automatically repeat a write.
7. For the fixed candidate, use a fresh path and verify a paired negative control. Recompute the decision with `python3 -m opendune replay PLAN --pin PIN --requirements SPEC --candidate ARTIFACT --receipt PATH --seal RECEIPT_DIGEST`. Replay reads saved evidence. It cannot establish the current state of an external target.
8. Report checked paths, untested risks, input and receipt digests, decisions and cleanup. Keep merge and deployment authority with the project owner.
