# Working on OpenDune

Read the [verification skill](skills/opendune-verify/SKILL.md) and [trust boundaries](SECURITY.md) before running a candidate. Run `python3 examples/demo.py` and `python3 -B -m unittest discover -s tests` for core changes. Use the relevant module README for integration tests. Include a paired failing and passing control for new behavior.

Do not silently refresh reviewed policy pins, select a connected phone by default or attach real credentials and private logs to issues. Describe the exact candidate, observed effect, remaining uncertainty and cleanup. No command in this project authorizes release.
