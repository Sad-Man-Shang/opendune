# Which parts of Dune and pstack are public?

OpenDune is an independent interpretation of public engineering practices. Lauren Tan describes the Grok Bot team's Dune as an internal Electron framework in the [Matt Pocock interview, around 30 minutes](https://www.youtube.com/watch?v=MN9dGgmLyso&t=1778s). We have no private source, APIs or compatibility contract. A working implementation for the JVM and Android has to supply its own drivers and operating assumptions.

## What to adopt, what to build

| Public reference | How it informed this project |
| --- | --- |
| [AI Engineer talk and slides](https://ai.engineer/talks/O_zcc6Xl12g-all-code-is-slop-except-mine.md), 05:00–06:54 | Make a frequent mistake harder to express. The Java ledger owns operation identity and the compiled dependency check finds indirect UI-to-storage imports. |
| [Project verification example](https://github.com/poteto/verification-skill-example) | Use small feature maps in user language. The example omits implementation scripts. We supply runnable drivers and negative controls. |
| [pstack verification guide](https://github.com/cursor/plugins/blob/aa9d1dfec8a1e0a24e6cd71fb4f85d8ce66e75cb/pstack/docs/guide/06-verify-and-ship.md) | Reuse a tested control surface from each agent. Keep per-project launch, observation, reset and cleanup with the driver. See [integration](../integrations/pstack.md). |
| [Matt Palmer conversation](https://www.youtube.com/watch?v=7_kbBlaCQ9k&t=1990s), 33:10 | Verify a specific candidate in an isolated environment. We bind a receipt to candidate bytes. Distribution to users remains a separate operator decision. |
| [Syntax 1064](https://syntax.fm/show/1064/stop-writing-markdown-for-your-ai/transcript), around 10:29–12:19 | A specification can encode the wrong behavior. Keep the goal, requirement and observation separate. Use formal methods for a stable invariant with stated assumptions. |
| [Tan on changesets](https://www.no.lol/2016-06-17-bringing-ecto-changesets-into-ember-js/) | Separate proposed changes from the committed model. Here the proposed requirements can change while the reviewed product goal stays fixed. This is our analogy. |

## Complementary tools

[how](https://github.com/poteto/how) helps explain architecture. [brainmaxxing](https://github.com/poteto/brainmaxxing) captures lessons. [noodle](https://github.com/poteto/noodle) explores orchestration. A retrospective can suggest a better invariant. Only a separately reviewed and retested change should alter a protected goal.

The feature maps, drivers, examples and workflow in this repository are original. Follow each upstream repository's license when importing upstream material. The OpenDune MIT license covers this project's own files.
