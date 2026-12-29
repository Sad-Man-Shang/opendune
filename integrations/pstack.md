# Use pstack with OpenDune

The [upstream pstack](https://github.com/cursor/plugins/tree/main/pstack) includes a generator and maintenance workflow for project-specific verification skills. OpenDune runs the project-owned checks. Neither tool needs to own the other's state.

## Start a feature map

Use [create-verification-skill](https://github.com/cursor/plugins/blob/main/pstack/skills/create-verification-skill/SKILL.md) where installed or follow the [standalone skill](../skills/opendune-verify/SKILL.md). Point the verification section at the reviewed plan and its expected user-facing path.

| User journey | Where it starts | What can mislead the reviewer | Independent evidence |
| --- | --- | --- | --- |
| Export a file after access was revoked | [exports](../examples/exports/plan.json) | A previous copy still exists | Reopened journal row bound to account, operation and file |
| Recover a lost reservation | [dune4j](../dune4j/plan.json) | A second successful response looks correct | Compare receipt identity and number of actual appends |
| Retry a Binder request | [dune-android](../dune-android/plan.json) | A callback can succeed in the caller's process | Check caller, provider PID, persisted row identity and count |
| Revoke one photo | [SQLite](../examples/photos/plan.json) and [Android](../dune-android/identity.json) | The final count is correct even after a different photo was changed and restored | Data owner records every committed write to the selected row and its peers |

For a first exercise, give an agent the narrow instruction below.

> Investigate why a denied export appears successful. Use the pinned export feature map, capture the failing receipt, change only the candidate query, and show a fresh receipt for the same path plus the cross-account control. Stop if the approved goal is ambiguous.

## Keep it honest

Use [maintain-verification-skill](https://github.com/cursor/plugins/blob/main/pstack/skills/maintain-verification-skill/SKILL.md) to compare each path with the real entry point. Exercise the driver with a known failure and a clean twin. Report incorrect product behavior separately from a stale driver. A driver change requires independent review of the new pin. A broken driver suspends that path.

These commands are plain processes. A scheduler can retain the returned digest beside a build ID and send a separate reviewer the source revision, candidate digest, receipt and trusted seal. No scheduler, model account, GitHub write scope, autonomous merge or release token is required to verify a path.
