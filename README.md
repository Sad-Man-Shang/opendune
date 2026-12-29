# OpenDune

**Catch a bad requirement even when the code implements it perfectly.**

OpenDune is an open-source verification harness for AI coding agents. A reviewed product goal, the proposed requirement and the behavior of a running candidate get separate votes. The CLI reports where they disagree and writes evidence you can replay without running the candidate again.

[Interactive demo](https://sad-man-shang.github.io/opendune/) · [中文](README.zh-CN.md) · [Build a driver](docs/driver.md) · [dune4j](dune4j/README.md) · [Android](dune-android/README.md) · [Agent skill](skills/opendune-verify/SKILL.md) · [Formal model](formal/README.md)

## Try a failure before you trust a pass

You need Git and Python 3.9 or newer. The demo runs locally with the standard library. It needs no API key, model, network after checkout or device.

```sh
git clone https://github.com/Sad-Man-Shang/opendune.git
cd opendune
python3 examples/demo.py
```

```text
A failed export still says COPIED. Where is the bug?
1. REJECT  requirement    lost-refusal   expected LOCKED, saw COPIED
2. REJECT  implementation lost-refusal   expected LOCKED, saw COPIED
3. PASS    all five paths
Three receipts replayed offline. No release permission granted.
```

An export worked yesterday. Today you revoked access, tried the very same file and lost the refusal in transit. The old file is still there. **Which operation did the UI actually confirm?**

[The corrected query](examples/exports/bound.sql) binds the lookup to the current operation, owner and file. [The driver](examples/exports/drive.py) commits to SQLite, discards the reply, reopens the journal and checks the display result and side effects. The demo changes the requirement first, then the query. Each change produces a different diagnosis.

The five paths cover a successful export, a lost refusal, the wrong account, the wrong file and a lookup of the earlier export after the refusal. The first operation still has a `COPIED` receipt even though the account can no longer export.

| Product goal | Proposed requirement | Observed fact | Decision |
| --- | --- | --- | --- |
| LOCKED | COPIED | COPIED | Reject the requirement |
| LOCKED | LOCKED | COPIED | Reject the implementation |
| LOCKED | COPIED | LOCKED | Resolve a disagreement |
| LOCKED | LOCKED | LOCKED | Pass this field |
| LOCKED | LOCKED | Missing or stale | Hold verification |

## One private photo. Was it the right one?

An agent revokes sharing for photo 17 in a personal album. Two other photos have the same label. All three implementations report **one private photo**.

```sh
python3 examples/photos/demo.py
```

| Candidate | Committed writes | Decision |
| --- | --- | --- |
| [Wrong twin](examples/photos/twin.sql) | Revoke personal/71 | REJECT |
| [Undo the damage](examples/photos/restore.sql) | Revoke personal/17 and work/17, then restore work/17 | REJECT |
| [Bound to selection](examples/photos/bound.sql) | Revoke personal/17 once | PASS |

The last two leave identical rows on disk. A SQLite trigger owned by the [driver](examples/photos/drive.py) records what changed along the way. Replay checks the initial rows, the sequence of committed writes and a fresh read of the final state. A version 2 plan can also require a particular order between writes, such as revoking A before granting B.

Run [`check-intent`](docs/driver.md#version-2--intent-and-committed-writes) before handing the task to an agent. A conflicting ready requirement gets rejected before execution. An incomplete proposal or stale goal revision pauses the task for a decision. This requires structured inputs and an independently maintained goal.

## What can I run?

| Question | Run from the repository root | Evidence |
| --- | --- | --- |
| Can a coding agent check an actual user journey? | `python3 examples/demo.py` | Three offline replays with different outcomes |
| Can UI code reach storage through another JVM class? | `python3 examples/boundaries/check.py` | JDK 17 compiles two trees. The guard identifies the forbidden chain |
| Can a Java request recover after a lost reply? | `sh dune4j/smoke.sh` | JDK 17 reservation ledger, duplicate suppression, identity and policy checks |
| Where does Spring Cloud Alibaba enter the request path? | `cd dune4j && gradle --no-daemon --max-workers=1 :spring:test` | Spring Boot MVC and a local Sentinel admission rule |
| Can Android Binder retry without a second durable effect? | [Build and run the Android probe](dune-android/README.md) | Test-only APK, private provider, different PIDs, same UID and SQLite reopen on a disposable emulator |
| Can an Android agent change the wrong record and still report success? | [Run the four-UID lab](dune-android/README.md#four-uid-photo-lab) | A separate data owner records writes across a forced process restart. Two other clients must be denied |
| Can a permission transfer temporarily grant access to both users? | `python3 formal/check_handoff.py` | Compare all six write orders, with and without an extra notification |
| Can we find a trace that breaks a proposed protocol? | `python3 formal/check.py` | A bounded exploration with negative controls, plus [TLA+ and Lean sources](formal/README.md) |

## Give your agent one path

```sh
python3 -m opendune map examples/exports/plan.json
python3 -m opendune doctor examples/exports/plan.json \
  --requirements examples/exports/requirements.json \
  --candidate examples/exports/bound.sql
```

Use the [walkthrough](docs/driver.md) to run a pinned plan, capture a receipt and replay it. Any agent or CI process that can run a command and read JSON can use the same interface. [The skill](skills/opendune-verify/SKILL.md) gives a driver-aware workflow for Codex, Claude Code, Cursor and shell-based agents. [The pstack integration](integrations/pstack.md) explains how to plug this into an existing feature map.

- **PASS** exits 0. Every required observation matches both independent inputs.
- **REJECT** exits 1. The report identifies a requirement conflict or an observed mismatch. A version 2 requirement conflict has zero executed cases.
- **HOLD** exits 2. Verification could not establish an answer. Investigate before retrying a write.

The runner deliberately makes no merge or release decisions. Keep goals, driver code, acceptable pins and the verifier under separate review. Anyone who can change all four can manufacture a pass. This is a local harness for reviewed code. Use isolated workers when running external contributions. See [trust boundaries](SECURITY.md).

## Where the design comes from

[Design notes and primary sources](docs/origins.md) explain how Lauren Tan's public engineering talks and pstack informed the design. OpenDune is an independent implementation for agent verification. It has no affiliation with xAI, Cursor, Lauren Tan or the unrelated OpenDUNE game engine. It contains no private Dune code.

**First contribution idea** · Bring one misleading success, a paired good implementation and an observer that can distinguish them. The [contribution guide](CONTRIBUTING.md) describes the smallest useful pull request.

[MIT license](LICENSE)
