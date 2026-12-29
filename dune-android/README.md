# OpenDune for Android

Choose a [four-UID photo lab](#four-uid-photo-lab) for a separate data owner and an actual process restart, or a [single-APK example](#single-apk-receipt-example) for a small Binder receipt test. Both use synthetic data. All commands below start at the repository root.

## Four-UID photo lab

An Android agent should revoke sharing for personal photo 17. A second personal photo and a work photo have the same label. The owner reports one private photo in every run. Only one client changes the intended row and leaves every other photo untouched.

| Package | Role | Evidence |
| --- | --- | --- |
| `org.opendune.gallery` | Owner of the photos, receipts and SQLite trigger | An owner-side probe reopens the database and reads the journal |
| `org.opendune.agent` | Allowed caller, signed with the owner's test key | Binder caller UID and the committed request survive a lost reply |
| `org.opendune.peer` | Same signature, different package and UID | Passes the signature check and is refused by the owner |
| `org.opendune.outsider` | Separate test key | The signature permission is denied |

All four APKs are test-only and lack an Internet permission. All run under Android user 0. The personal and work spaces are logical data scopes. Android managed profiles remain untested. No vendor ROM, system signature, production permission or real photo is used.

### Build without starting a device

Use Python 3.9+, JDK 17, Android SDK Platform 33 and Build Tools 36.0.0. Set `JAVA_HOME` and `ANDROID_SDK_ROOT` to their installation directories. The build uses local tools, generates two short-lived test keys, verifies the signed APKs and removes the keys.

```sh
python3 -B -m unittest discover -s dune-android
python3 -B dune-android/identity/build.py
python3 -B dune-android/identity/check.py
```

The last command inspects three bundles and checks their digests against `dune-android/build/identity/pins.json`. It does not call ADB. Each ZIP contains four uncompressed APKs. The owner, peer and outsider must be byte-identical across all bundles. Rebuilding creates new signatures and digests. Preserve the reviewed bundles and pins for replay.

### Run an unattended cold boot

The included launcher targets an **x86-64** macOS or Linux host with hardware acceleration, recent Android emulator and platform tools, and `system-images;android-34;google_apis;x86_64`. It needs the SDK's bundled `mkfs.ext4` and `qemu-img`, a local scratch disk with at least 4 GiB free and available loopback ports 5047, 5586 and 5587. On macOS the scratch disk must support file cloning. The launcher was exercised on an Intel Mac. Other architectures can use the explicit emulator path below when provisioned by a separate lab.

1. Review the [policy](identity.json), [driver](identity/observe.py), [launcher](lab.py), [guest setup](identity/cold.py) and build record. Use a dedicated, credential-free worker.
2. Run the following read-only inspection. It hashes the core verifier, launcher, reviewed plan, proposed requirements, build manifest and selected SDK files, including the system image. It neither contacts ADB nor starts a device.

```sh
python3 -B dune-android/lab.py inspect
```

3. Compare the printed inputs against a known build and trusted SDK. Record the approved `review_sha256` separately as `REVIEW`. The following command starts and then removes disposable emulators. Choose a fresh directory. The parent must exist.

```sh
mkdir -p .opendune
python3 -B dune-android/lab.py run .opendune/photo-series --boots 1 --review "$REVIEW"
```

4. Keep the printed `series_sha256` in separate trusted storage as `SEAL`. The audit uses the original bundles and the saved evidence. It does not start an emulator or require a live SDK.

```sh
python3 -B dune-android/lab.py audit .opendune/photo-series --seal "$SEAL"
```

Choose 1–10 boots. The initial provisioning boot is excluded. The launcher creates a private home directory and ADB server, excludes ordinary USB devices, restricts guest networking and checks the API level, emulator name, Android user and boot identity. It enables airplane mode, disables Wi-Fi and powers off the empty image. Every measured boot gets a separate writable copy of the verified read-only disks, with RAM snapshots disabled. On that clone alone the launcher disables Digital Wellbeing for user 0. Four matching launcher samples must each finish in under 5.5 seconds and span at least one minute. The default mode never interacts with a dialog.

For a supervised lab that permits an automatic **Wait** before any candidate is installed, opt in explicitly. This example requests ten consecutive trials.

```sh
python3 -B dune-android/lab.py run .opendune/ten-boots --boots 10 \
  --review "$REVIEW" --allow-system-wait
```

Recovery is limited to the English Android 14 system process and System UI unresponsive dialogs on the configured 540 × 960 guest. Three consecutive observations must agree. The launcher verifies the window, boot identity, Android-owned hierarchy, exact title and unique enabled Wait button. It checks for overlapping controls and rechecks focus before a tap. A focus change during inspection cancels that action. A final race between the check and tap remains possible. The helper can wait at most once per allowed process in a boot. It never chooses Close app. A fresh minute of stable launcher evidence is still required. Audits report boots with and without Wait separately. Treat a recovery as a sign of startup instability.

The first failed control, uncertain cleanup or insufficient resources stops the series. The runner keeps completed boot records and writes `failure.json` on handled failures. A failure marker, incomplete directory or empty receipt can never validate a series. Keep only non-sensitive diagnostics. Inspect the worker before starting a new series. The runner waits for delayed emulator statistics before reclaiming the temporary home, then checks retired directories again. Power loss or a forced kill can leave processes or scratch data. Never reuse an interrupted guest.

### What the three runs establish

Each run verifies installed bytes, discovers four distinct UIDs, tests both denied callers, withholds a reply after commit, force-stops the verified gallery package, checks that the old process is gone, retries the same operation and attempts a conflicting reuse of its ID. The owner records the caller and process identities. The driver checks the new PID against the durable ledger. The final read comes from the owner, separate from the candidate client. All four packages are removed with a boot and digest check before each uninstall.

| Client | Expected writes | Expected result |
| --- | --- | --- |
| `twin` | personal/71 | REJECT for the missed target and the unintended target |
| `restore` | work/17 twice, then personal/17 | REJECT for the restored work photo |
| `bound` | personal/17 once | PASS for this path |

The client in the Android restore control touches the work photo first. The desktop SQL control changes the selected row first. Both finish with identical approved rows and a forbidden pair of work writes. The two environments use separate drivers.

### Use a separately provisioned disposable emulator

Supply the explicit ADB, serial, AVD, boot and port bindings described in [live verification](#live-verification-on-a-disposable-emulator). The target must be a fresh, reserved API 34 emulator, user 0, with airplane mode on and Wi-Fi off. Review the three hashes printed by `identity/check.py` offline. Set `PLAN_PIN`, `SPEC_SHA` and `BUILD_SHA` to the approved `computed_pin`, `requirements_sha256` and `build_sha256` respectively.

```sh
mkdir -p .opendune
python3 -B dune-android/identity/check.py --run .opendune/four-uids \
  --pin "$PLAN_PIN" --requirements-sha256 "$SPEC_SHA" --build-sha256 "$BUILD_SHA"
```

This path runs one trio without creating or removing the emulator. The lab owner remains responsible for disposal. CI builds and checks bundles offline. A green CI job alone provides no live device evidence.

## Single-APK receipt example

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
