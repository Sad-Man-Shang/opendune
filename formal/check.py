"""Enumerate the receipt protocol independently of TLC, including two faults."""

from collections import deque
from dataclasses import dataclass, replace
from typing import Optional

KEYS = (("A", 1), ("B", 1))
BINDINGS = tuple((p, i) for i in ("x", "y") for p in ("Ada", "Bo"))


@dataclass(frozen=True)
class Slot:
    status: str = "new"
    binding: Optional[tuple[str, str]] = None
    calls: int = 0
    effects: int = 0
    lost: bool = False
    reader: Optional[tuple[str, str]] = None

    def server(self):
        return self.status, self.binding, self.calls, self.effects


def successors(slot, mode):
    """Yield changes to a single key. Omit replies that leave the state intact."""
    if slot.status == "new":
        for binding in BINDINGS:
            yield f"claim {binding}", Slot("running", binding, 1)
    elif slot.status == "running":
        for outcome, delta in (("done", 1), ("unknown", 0), ("unknown", 1)):
            count = slot.effects + delta
            yield f"{outcome} effects={count}", replace(slot, status=outcome, effects=count)
    elif slot.status == "done":
        if not slot.lost and slot.reader is None:
            yield "lose reply", replace(slot, lost=True)
        if mode == "redispatch" and slot.lost:
            yield "retry write", Slot("running", slot.binding, slot.calls + 1, slot.effects)
        else:
            readers = BINDINGS if mode == "idOnly" else (slot.binding,)
            for reader in readers:
                if reader != slot.reader:
                    yield f"deliver to {reader}", replace(slot, lost=False, reader=reader)


def violations(before, after):
    if after.calls > 1:
        yield "SingleDispatch"
    if after.effects > 1:
        yield "AtMostOnce"
    if after.reader is not None and (after.status != "done" or after.reader != after.binding):
        yield "BoundReply"
    if before.status in ("done", "unknown") and before.server() != after.server():
        yield "ReadOnly"
    allowed_counts = {"running": (0,), "unknown": (0, 1), "done": (1,)}
    if (after.binding not in BINDINGS or after.calls != 1
            or after.effects not in allowed_counts[after.status]):
        yield "Accounting"


def check(mode, expected_fault=None):
    initial = tuple(Slot() for _ in KEYS)
    seen = {initial}
    queue = deque([(initial, ())])
    recovered = set()
    while queue:
        state, path = queue.popleft()
        for index, (key, before) in enumerate(zip(KEYS, state)):
            for action, after in successors(before, mode):
                trace = path + (f"{key} {action}",)
                errors = set(violations(before, after))
                if expected_fault in errors:
                    print(f"{mode}: reproduced {expected_fault}", *trace, sep="\n  ")
                    return
                if errors and not expected_fault:
                    raise AssertionError((errors, trace))
                if before.lost and after.reader == before.binding:
                    recovered.add((key, before.binding))
                successor = state[:index] + (after,) + state[index + 1:]
                if successor not in seen:
                    seen.add(successor)
                    queue.append((successor, trace))

    if expected_fault:
        raise AssertionError(f"{mode}: missing counterexample for {expected_fault}")
    # One empty slot, or six outcomes for each of four request bindings.
    expected = (1 + 6 * len(BINDINGS)) ** len(KEYS)
    if len(seen) != expected or len(recovered) != len(KEYS) * len(BINDINGS):
        raise AssertionError(f"Incomplete coverage: {len(seen)} states, {len(recovered)} recoveries")
    print(f"safe: {len(seen)} states, all {len(recovered)} key/binding pairs recovered")


if __name__ == "__main__":
    check("safe")
    check("redispatch", "AtMostOnce")
    check("idOnly", "BoundReply")
