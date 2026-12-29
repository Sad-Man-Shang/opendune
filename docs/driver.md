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

## Define a path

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

## Write a shim

Each invocation gets a fresh temporary working directory, a limited environment and one UTF-8 JSON object on stdin. It gets the case ID, a fresh 32-character hexadecimal challenge and an absolute path to a single candidate file. Resolve trusted companion files relative to the driver. Pass validated arguments as an array with no shell interpolation.

```json
{"case":"granted","nonce":"a0123456789abcdef0123456789abcde","candidate":"/lab/bound.sql"}
```

Write one UTF-8 JSON object to stdout with exactly three fields. Echo the case and nonce, then return only the observed fields. Never read expected facts from the policy or manufacture a green result.

```json
{"case":"granted","nonce":"a0123456789abcdef0123456789abcde","observed":{"copies":1,"authorized":true,"shown":"COPIED"}}
```

Exit 0 for reliable observations, including a measured product failure. Exit nonzero for setup errors, timeouts, missing evidence or incomplete cleanup. The harness treats those as HOLD and suppresses raw driver output. Use at most 1 MiB each for stdout and stderr and keep the entire receipt below 1 MiB. The polling limits are checks, not OS resource quotas.

## Install a trusted pin

Run `python3 -m opendune pin path/to/plan.json` after reviewing the plan, support files and driver in a trusted checkout. Store the returned pin outside the candidate checkout. Supply that original value on subsequent runs. The example plan.sha256 is included to make drift visible. Never regenerate the pin automatically in the same job that evaluates an incoming change.

## Add a JVM package rule

See [the paired example](../examples/boundaries/check.py). Run `python3 -m opendune guard examples/boundaries/policy.json CLASSES` with the full compiled class directory. The guard walks JDK jdeps class edges, including intermediate project classes. A missing source package, unresolved dependency or empty class tree gives HOLD. The `use` field is remediation advice. Reflection, code loading, dependency injection, service routing and resource-only Android edges need separate runtime checks.
