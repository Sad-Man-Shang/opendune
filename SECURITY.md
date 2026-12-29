# Trust model

Use synthetic, non-sensitive data. A reviewed driver is executable code with your OS privileges. Running a driver can run the candidate. OpenDune has no hostile-code sandbox. A separate process, an environment allowlist and a temporary working directory are conveniences for repeatability. They do not restrict system calls, network access, home directory access or other files.

## How to use this in CI

1. Pull the harness, driver, goals, policy pin and required case inventory from a protected revision. Review drivers like production code. The CLI pin covers parsed policy and the bytes of the driver and declared support files. It does not measure the interpreter, the verifier itself, runtime libraries, environment, SDK or external services. Pin those separately.
2. Provide a read-only candidate or immutable build digest from the build job. Supply that digest with `--candidate-sha256`. Review requirements independently. The runner reads files before dispatch and after the suite. No file check prevents a malicious process from swapping files while they execute.
3. Use a disposable worker with no deploy credentials, isolated storage and restricted egress. Keep the scoring service and protected artifacts out of reach of untrusted code. Observer facts reported by a candidate-controlled APK are weaker than observations from an independent owner.
4. Save the receipt and its SHA-256 in separate trusted storage. Replay requires the external digest. Anyone able to alter both can forge a new pair. A nonce detects accidental reuse of an old response. It does not authenticate the driver.
5. Treat any unexpected exit, missing record or interrupted job as HOLD. A timeout or abrupt termination can leave an effect, files, device packages or background work behind. Inspect and reclaim the worker before retrying. The runner reserves a new receipt path, checks its identity before dispatch and verifies the saved bytes after writing. Keep the reservation in place. Removing it or starting a job at another path can allow a second dispatch. Require target-side idempotency for real writes.

## What stays out of evidence

Use small allowlisted scalar facts. Do not return tokens, file contents, personal identifiers, real request bodies, or raw logs. The runner includes expected and observed values in its local receipt. Version 2 also retains row keys, values and intermediate writes. Use synthetic identities throughout, including notification and account identifiers. Drivers must avoid logging secrets. Private filenames and OS diagnostics can appear on stderr.

## Limits of a write journal

The driver must observe every relevant store, including queues or outboxes that can cause later effects. A consistent journal and final snapshot can still omit a write that was undone, if the observer missed both events. An observer controlled by the candidate can lie. Collect evidence under separate authority and retain the original sealed outputs outside the candidate's reach.

The status and revision in a requirement are declarations. Keep the approved goal revision, policy pin and the digest returned by `check-intent` under independent review. Pass that digest to `run --requirements-sha256`. Retire superseded pins externally. A verifier cannot discover an obsolete product decision from a file that still says it is active.

## Reporting a problem

Use GitHub private vulnerability reporting if enabled on this repository. Otherwise open a minimal issue requesting a private contact. Exclude exploit details, keys, personal data and private repository names from public reports.
