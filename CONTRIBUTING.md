# Contribute one misleading success

A useful contribution shows how an agent could be fooled, provides a dependable way to observe the real outcome, and demonstrates that a good change can still pass.

1. Start with a user action, a product invariant and one observable effect. Describe the cost of a false success.
2. Supply a minimal bad candidate and a clean twin. If the problem is a requirement, make both the code and that requirement agree while violating a separately reviewed goal.
3. Add a reviewed driver or a small fixture to an existing one. Prove access checks and cleanup. Keep all artifacts synthetic.
4. Run the relevant checks and include the precise command, expected outcome, actual result and what remains untested. Keep machine identifiers, credentials and private data out of issues.
5. After an error becomes public, use it for regression. Claim unseen error detection only on fresh cases held back until the decision is locked.

Run the core suite with `python3 -B -m unittest discover -s tests -v` and `python3 examples/demo.py`. The [driver contract](docs/driver.md), [trust model](SECURITY.md) and [agent skill](skills/opendune-verify/SKILL.md) describe the review surface.

Contributions are released under the repository's [MIT license](LICENSE). Cite upstream sources and their licenses for any redistribution.
