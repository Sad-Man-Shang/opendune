# Build a verification driver for an AI coding agent

A driver turns one user action into independently observable facts. The CLI owns the expected values. A driver can wrap a JVM, an emulator or a service that runs in its own isolated environment. All paths below start at the repository root.

## Run and replay a receipt

```sh
p=examples/exports
pin=$(cat "$p/plan.sha256")
evidence=$(mktemp -d)
python3 -m opendune run "$p/plan.json" --pin "$pin" \
  --requirements "$p/requirements.json" --candidate "$p/bound.sql" \
  --receipt "$evidence/run.json" > "$evidence/decision.json" || exit $?
cat "$evidence/decision.json"
seal=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["receipt_sha256"])' "$evidence/decision.json")
python3 -m opendune replay "$p/plan.json" --pin "$pin" \
  --requirements "$p/requirements.json" --candidate "$p/bound.sql" \
  --receipt "$evidence/run.json" --seal "$seal"
```

For this tutorial the pin and receipts live beside the work. For a real gate, use a protected review revision and separate storage for pins and seals. See [Trust model](../SECURITY.md). A replay recomputes the result from captured observations without invoking the candidate. To repeat the experiment, run again with a fresh output path after checking side effects.

## Define a version 1 path

Start with [plan.json](../examples/exports/plan.json) and [requirements.json](../examples/exports/requirements.json). Keep the approved product invariant in the plan. Put the proposed requirement in a separate JSON document keyed by case ID. An actual product owner must decide what constitutes success. For ambiguous or changed intent, stop and resolve the goal before using verification to approve the change.

| Field | Constraint |
| --- | --- |
| version | Integer 1 |
| feature | Short product capability in user language |
| cases | 1 to 64 entries. An ID such as lost-refusal, a path describing the interaction and a goal object for each |
| goal | 1 to 64 named fields. Each value must be a string, boolean or integer within the safe JSON integer range |
| driver | A reviewed Python shim relative to the plan. Executed by the current interpreter with -I -B |
| support | Additional local files bound to this driver. Declare every script and source the driver relies on |
| timeout | 1 to 900 seconds per case |

A requirements file must cover the exact same cases and fields. Missing evidence stops the suite. A product disagreement is scored field by field after collection. A suite can contain findings in several layers.

## Write a version 1 shim

Each invocation gets a fresh temporary working directory, a limited environment and one UTF-8 JSON object on stdin. It gets the case ID, a fresh 32-character hexadecimal challenge and an absolute path to a single candidate file. Resolve trusted companion files relative to the driver. Pass validated arguments as an array with no shell interpolation.

```json
{"case":"granted","nonce":"a0123456789abcdef0123456789abcde","candidate":"/lab/bound.sql"}
```

Write one UTF-8 JSON object to stdout with exactly three fields. Echo the case and nonce, then return only the observed fields. Never read expected facts from the policy or manufacture a green result.

```json
{"case":"granted","nonce":"a0123456789abcdef0123456789abcde","observed":{"copies":1,"authorized":true,"shown":"COPIED"}}
```

Exit 0 for reliable observations, including a measured product failure. Exit nonzero for setup errors, timeouts, missing evidence or incomplete cleanup. The harness treats those as HOLD and suppresses raw driver output. Use at most 1 MiB each for stdout and stderr and keep the entire receipt below 1 MiB. The polling limits are checks, not OS resource quotas.

## Version 2 · Intent and committed writes

Use this version for changes where a correct count or a correct final state can hide the wrong action. Start with the [photo plan](../examples/photos/plan.json), [proposal](../examples/photos/requirements.json) and [SQLite observer](../examples/photos/drive.py). A version 1 plan and its pin continue to work unchanged.

### Decide whether to run

The example pin lives in the checkout for a reproducible tutorial. A real reviewer supplies it separately.

```sh
p=examples/photos
pin=$(cat "$p/plan.sha256")
python3 -m opendune check-intent "$p/plan.json" --pin "$pin" \
  --requirements "$p/requirements.json"
```

| Inputs | Action |
| --- | --- |
| Active goal, same revision, ready proposal, matching facts and writes | Exit 0 with `preflight=aligned` and a requirements digest. No product verdict yet |
| Ready proposal targeting a different photo, write history or count | REJECT and exit 1 before invoking a driver |
| Retired goal, unresolved proposal, stale revision, missing or malformed fields | HOLD and exit 2 without dispatch |

The plan adds `intent` with a short revision slug and a state of `active`, `needs-review` or `retired`. A proposal supplies its base `revision`, its `status` (`ready`, `proposed-change` or `incomplete`) and a `cases` map. Each proposal case contains `goal` and `writes`. A legitimate change in product intent requires a new reviewed policy, revision and pin. A human decides whether the goal still reflects the product.

### Bind a run to the reviewed proposal

Save the returned `requirements_sha256` in a protected job and the candidate SHA-256 in the build record. The former covers canonical JSON. The latter covers the exact candidate bytes. For this tutorial only, get the two values from `doctor` and set `SPEC_SHA` and `ARTIFACT_SHA` to those reviewed values.

```sh
python3 -m opendune doctor "$p/plan.json" --requirements "$p/requirements.json" \
  --candidate "$p/bound.sql"
evidence=$(mktemp -d)
python3 -m opendune run "$p/plan.json" --pin "$pin" \
  --requirements "$p/requirements.json" --requirements-sha256 "$SPEC_SHA" \
  --candidate "$p/bound.sql" --candidate-sha256 "$ARTIFACT_SHA" \
  --receipt "$evidence/run.json"
```

`run` repeats the intent check. A ready conflict produces a sealed REJECT with `phase=requirements`, `checked=0` and no observations. Unclear intent or a digest mismatch stops before receipt reservation. Once the driver starts, any failure may leave effects. An empty receipt path reservation must be treated as spent. Replay uses the same arguments as version 1 and recomputes the decision from the pinned plan, proposal, candidate digest and observed journal.

### Observe identities and writes

The example plan provides the complete expected `before` state for the observed slice. Each `key` has one to six opaque string components, each 1–128 UTF-8 bytes. Keys are compared as tuples. A row's `value` is a map of scalar facts. Each write is the **entire new value** for one key. A null value deletes an existing row. An absent key may be created. Snapshots contain unique keys, no null rows and at most 256 rows. Each case accepts at most 256 writes.

The driver receives the same request as version 1. Its response adds a `trace` field. This minimal example observes a single synthetic row.

```json
{
  "case": "revoke",
  "nonce": "a0123456789abcdef0123456789abcde",
  "observed": {"private_count": 1},
  "trace": {
    "before": [{"key": ["personal", "17"], "value": {"shared": true}}],
    "writes": [{"seq": 1, "key": ["personal", "17"], "value": {"shared": false}}],
    "total": 1,
    "after": [{"key": ["personal", "17"], "value": {"shared": false}}]
  }
}
```

Read a committed journal in order, with consecutive sequence numbers starting at one. Obtain `total` separately from the owner. Read `after` independently. A different fixture, a gap, duplicate key, count mismatch or irreconcilable final state makes the evidence inconclusive. A consistent journal that changes another key, repeats an effect or restores a peer after changing it is an implementation mismatch. A test that expects no writes must still return both snapshots, an empty journal and a zero total.

### Order only what matters

The default comparison preserves each key's history and permits independent keys to interleave. Suppose the protected `writes` list contains revoke A, record a metric and grant B, in that order. Set `"precedes": [[1, 3]]` on the **plan case**. The first expected write must precede the third in both the proposal and the journal. The metric may move freely. Positions are one-based, refer to occurrences in the protected list and must point forward. A repeated key is matched by its occurrence number. The plan accepts up to 256 distinct edges.

Use a single trusted sequence when two effects have a required order. Two unrelated clocks cannot establish causality. Report uncertain ordering as HOLD. Write journal coverage is limited to observed stores. Include queues, notifications and external systems in the observation boundary whenever they matter. A row trigger cannot establish whether an external user saw a notification.

Run `python3 formal/check_handoff.py` to compare all six orders, with and without a notification, against a check of every intermediate state.

## Install a trusted pin

Run `python3 -m opendune pin path/to/plan.json` after reviewing the plan, support files and driver in a trusted checkout. Store the returned pin outside the candidate checkout. Supply that original value on subsequent runs. The example plan.sha256 is included to make drift visible. Never regenerate the pin automatically in the same job that evaluates an incoming change.

## Add a JVM package rule

See [the paired example](../examples/boundaries/check.py). Run `python3 -m opendune guard examples/boundaries/policy.json CLASSES` with the full compiled class directory. The guard walks JDK jdeps class edges, including intermediate project classes. A missing source package, unresolved dependency or empty class tree gives HOLD. The `use` field is remediation advice. Reflection, code loading, dependency injection, service routing and resource-only Android edges need separate runtime checks.
