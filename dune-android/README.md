# Android receipt example

`binder-receipt` asks whether a caller can safely retry an operation after losing
its receipt. The test-only APK has no launcher or network permission. Its
instrumentation talks to a private `ContentProvider` in the `:ledger` process.

1. The provider commits an operation and one effect in a SQLite transaction.
   The injected fault withholds the receipt from the application response.
2. The probe reads the committed row before retrying. It submits the same nonce
   again and checks the replay flag and original row ID. The effects table
   permits duplicates so a second write would change the count.
3. The same caller requests the `archive` scope. The demo authorizes only
   `workshop`. The probe checks for the specific scope denial.
4. The provider closes SQLite, opens a new connection to the same file and
   reads the row IDs and effect count again. The driver compares the client,
   Binder caller and provider identities before reducing the proof to seven
   scalar observations.

This exercises same-UID cross-process IPC and application-level authorization.
The fault is deliberate receipt omission. Process death, device reboot,
concurrent retries and isolation between Android UIDs are outside this case.
The signed candidate contains the probe. Review its source and build before
trusting it. A hostile APK could invent observations.

## Offline checks and build

Run these commands from the repository root. The fixture tests replace the
subprocess boundary and need only Python 3.9 or newer.

```sh
python3 -B -m unittest discover -s dune-android -v
```

The build uses Bash, Python, JDK 17, Android SDK Platform 33 and Build Tools
36.0.0. Set `JAVA_HOME` and `ANDROID_SDK_ROOT` to local installations.
`ANDROID_HOME` also works. On macOS the script can locate a registered JDK 17
and the standard user SDK directory. There is no Gradle step or download.

```sh
bash dune-android/build.sh
python3 -B -m opendune doctor dune-android/plan.json \
  --requirements dune-android/requirements.json \
  --candidate dune-android/build/receipts.apk
```

The build creates a disposable signing key, signs and verifies the APK, prints
its SHA-256 and removes the key. Rebuilding changes the hash. Review the plan,
driver and sources. Record the approved `computed_pin` and `candidate_sha256`
from the offline check before dispatch.

## Live verification on a disposable emulator

Use a dedicated, already running API 34 emulator and a local ADB server with a
matching platform-tools client. Reserve the emulator for this run. The driver
requires Android user 0, airplane mode on, Wi-Fi off and a fresh package state.
Provision these outside the driver. Supply the actual values recorded by the lab
that started the emulator. The following values are examples.

```sh
export OPENDUNE_SERIAL=emulator-5558
export OPENDUNE_ADB_PORT=5147
export OPENDUNE_AVD=DuneDemo34
export OPENDUNE_BOOT_ID='<current boot UUID from /proc/sys/kernel/random/boot_id>'
export OPENDUNE_APK_SHA256='<approved SHA-256 of this exact APK>'
PLAN_PIN='<approved plan pin>'
```

The driver selects the local server and serial on every command. It rejects a
missing binding, physical-device serials and mismatched boot IDs or AVD names.
It preserves the lab's `HOME` and `ANDROID_USER_HOME`. Set `OPENDUNE_ADB` to an
absolute executable to override SDK or PATH lookup.

Use a new receipt path for each run. Keep the emitted `receipt_sha256` separately
for offline replay.

```sh
python3 -B -m opendune run dune-android/plan.json \
  --requirements dune-android/requirements.json \
  --candidate dune-android/build/receipts.apk \
  --candidate-sha256 "$OPENDUNE_APK_SHA256" \
  --pin "$PLAN_PIN" --receipt dune-android/build/run-1.json
```

The driver stages only the approved bytes (maximum 16 MiB), refuses an existing
`org.opendune.receipts` package and installs the single APK with replacement
disabled. It checks the installed digest before instrumentation. After a
confirmed install, cleanup runs even on malformed evidence. Cleanup requires
the same boot and installed digest. A failed check withholds the result. A
timeout, interrupted install or identity mismatch may leave a package behind.
Inspect or discard the reserved emulator before retrying.

## Direct driver protocol

`python3 -B /absolute/path/to/driver.py` reads one JSON object from stdin.
The harness generates a fresh 32-character lowercase hex nonce. The driver
accepts 16–128 lowercase hex characters and requires an absolute file path.

```json
{"case":"binder-receipt","nonce":"0123456789abcdef0123456789abcdef","candidate":"/lab/receipts.apk"}
```

A complete observation produces one JSON object on stdout. For example,

```json
{"case":"binder-receipt","nonce":"0123456789abcdef0123456789abcdef","observed":{"same_uid":true,"different_pid":true,"receipt_dropped":true,"retry_replayed":true,"effect_count":1,"cross_scope_denied":true,"persisted_after_reopen":true}}
```

A measured disagreement is returned to the scorer. Invalid requests, stale
proofs and lab failures exit with code 2 and no observation.
