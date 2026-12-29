# What happens if the reply disappears?

Ada reserves two seats. The service records the reservation, but Ada receives no
reply. Retrying with the same operation ID, principal and intent should return
the existing receipt. Changing the principal to Bo or the seat count to three
must never expose that receipt.

## Reproduce the checks

From the repository root, run the independent Python 3.9+ search.

```sh
python3 formal/check.py
```

It explores the reachable states by breadth-first search, checks that each
key and request binding has at least one successful recovery path, then prints
two shortest failing traces. The command fails if either fault goes undetected.

For the TLA+ model, use Java 11+ and the
[TLA+ tools v1.7.4 release](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4).
On a Linux CI runner, the following commands fetch the pinned JAR and check
its SHA-256 before running TLC.

```sh
set -eu
jar="$(mktemp)"
curl -fsSL https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar -o "$jar"
echo "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88  $jar" | sha256sum -c -
python3 formal/check_tlc.py "$jar"
python3 formal/check_handoff.py --tlc "$jar"
```

The wrapper runs TLC in a temporary directory and checks the exit code and
diagnostic for each configuration. To inspect a full counterexample, run
`java -cp "$jar" tlc2.TLC -workers 1 -config Unsafe.cfg Receipt.tla` inside
`formal/` with the absolute JAR path.

| Configuration | Checked result with TLC v1.7.4 |
| --- | --- |
| [Receipt.cfg](Receipt.cfg) | Exit 0. All 625 reachable states pass the safety checks. |
| [Unsafe.cfg](Unsafe.cfg) | Exit 12. Claim → finish → lose reply → claim again → finish. Two effects violate `AtMostOnce`. |
| [IdOnly.cfg](IdOnly.cfg) | Exit 12. Claim as Ada/x → finish → deliver to Ada/y. The changed intent violates `BoundReply`. |

The independent Python check finds the same 625 states. Its ID-only control
tries Bo/x before Ada/y, exposing the same bug with a changed principal.

## Can two users briefly hold the same exclusive permission?

A handoff disables A, records a metric and enables B. All six orders produce the same final grants. Only three keep the permission exclusive at every intermediate step. The metric can occur anywhere. An extra notification violates a second rule even when the grants are correct.

Run `python3 formal/check_handoff.py` without a JAR to compare the actual OpenDune scorer with an independent prefix check for all twelve combinations. The case declares one order constraint, `"precedes": [[1, 3]]`. The [TLA+ model](Handoff.tla) explores nine reachable states in the safe configuration, including the initial state. The two altered configurations violate `Exclusive` and `Silent` respectively.

The model treats each step as externally visible. Use transaction boundaries that match the real product. These checks assume the observer captures the effects, including any notification. They cannot establish that a particular database, Android provider or remote queue is observed completely.

## Mapping to the Java ledger

Each key in [Receipt.tla](Receipt.tla) pairs a ledger instance with an operation
ID. The configurations use two ledgers, both with ID 1, two principals and two
intents. Each ledger has one vacant state and six states per binding (running,
two possible unknown outcomes, done with reply pending, lost or delivered).
That gives 25 × 25 states. Calls and effects are counters for the checker.

| [OperationLedger.submit](../dune4j/src/main/java/org/opendune/dune4j/OperationLedger.java) | Model |
| --- | --- |
| Policy denies, command conflicts or a duplicate is still running | No state change. The model omits error payloads. |
| `putIfAbsent` succeeds | `Claim` reserves the key and counts one dispatch. |
| Callback returns a receipt | `Finish` records one effect and a completed slot. |
| Callback throws | `Finish` records `unknown` with zero or one effect. The key stays claimed. |
| Reply disappears after completion | `LoseAck` changes only the client. |
| First delivery or authorized resubmission | `Deliver` records the receiving principal and intent. The receipt is represented by its completed slot and binding. |

`SingleDispatch` and `AtMostOnce` bound the two counters separately.
`Accounting` checks their relation to the slot status. `BoundReply` checks the
recipient. `ReadOnly` requires every completed or unknown server record to stay
unchanged across subsequent steps. The redispatch control checks only
`AtMostOnce` so TLC reaches the second effect before stopping.

## One slot in Lean

[Receipt.lean](Receipt.lean) projects the safe model onto one server slot.
`Reachable` describes finite histories, including any number of observations
that leave the slot unchanged. `accounting` uses induction on those histories
and `atMostOnce` bounds both counters. `boundReply` checks the successful
result of a separate pure recovery function against the stored binding.
Natural-number pairs represent principal and intent. The client and other
keys are absent from this projection.

The Lean source has not been checked locally. Run the following in CI with
[Elan](https://github.com/leanprover/elan) and the pinned
[Lean 4.19.0](https://github.com/leanprover/lean4/releases/tag/v4.19.0)
toolchain. Only the standard library is required.

```sh
cd formal
lean Receipt.lean
```

## Limits

The model assumes atomic claims, stable binding equality, trusted policy and
identity inputs, immutable receipts and at most one effect per callback.
It collapses the callback's effect and return into one completion step. It
allows an exception after the effect. Unknown outcomes can remain unresolved
forever. There is no fairness, eviction, process restart, reconciliation or
distributed transaction in this model. A fresh ledger can dispatch the same
ID again. These checks cover the abstract protocol and leave Java concurrency,
policy enforcement, receipt contents and external systems to implementation
tests and review.
