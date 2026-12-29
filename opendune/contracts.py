"""Strict input grammar and byte commitments. Reading a policy never launches its driver."""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict

LIMIT = 1024 * 1024
SLUG = re.compile(r"[a-z][a-z0-9-]{0,63}")
SHA = re.compile(r"[0-9a-f]{64}")


class Invalid(ValueError):
    """The evidence cannot support a pass or product rejection."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def artifact(path):
    require(path.is_file() and not path.is_symlink(), "expected a regular artifact")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(LIMIT), b""):
            h.update(chunk)
    return h.hexdigest()


def _unique(items):
    obj = {}
    for k, value in items:
        require(k not in obj, "duplicate JSON key")
        obj[k] = value
    return obj


def parse(raw):
    require(0 < len(raw) <= LIMIT, "empty or oversized JSON")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                          parse_constant=lambda _: require(False, "nonfinite number"))
        canonical(data)
        return data
    except (UnicodeError, ValueError, RecursionError) as e:
        raise Invalid("invalid UTF-8 JSON or duplicate key") from e


def read(path):
    require(path.is_file() and not path.is_symlink(), "missing or linked file")
    with path.open("rb") as f:
        return parse(f.read(LIMIT + 1))


def exact(row, keys):
    require(type(row) is dict and set(row) == set(keys), "wrong object fields")


def facts(values):
    require(type(values) is dict and 0 < len(values) <= 64, "expected 1 to 64 facts")
    for k, v in values.items():
        require(re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,63}", k), "invalid fact name")
        require(type(v) in (bool, str, int), "use boolean, string or integer facts")
        if type(v) is int:
            require(abs(v) < 2**53, "unsafe integer")
        if type(v) is str:
            require(len(v.encode()) <= 1024, "oversized string fact")
    return values


def _file(root, name):
    require(type(name) is str and bool(name) and not Path(name).is_absolute()
            and "\\" not in name and ".." not in Path(name).parts,
            "use a local relative file")
    p = root / name
    require(p.resolve() == p and p.is_file(), "linked or missing policy dependency")
    return p


@dataclass(frozen=True)
class Plan:
    source: Path
    driver: Path
    spec: dict
    inputs: Dict[str, str]
    pin: str

    @property
    def cases(self):
        return {row["id"]: row for row in self.spec["cases"]}


def load(source):
    source = Path(source).absolute()
    spec = read(source)
    require(type(spec) is dict and type(spec.get("version")) is int
            and spec["version"] in (1, 2), "unsupported version")
    fields = ("version", "feature", "driver", "support", "timeout", "cases")
    case_fields = ("id", "path", "goal")
    if spec["version"] == 2:
        from .effects import revision, validate_case
        fields += ("intent",)
        case_fields += ("before", "writes")
    exact(spec, fields)
    if spec["version"] == 2:
        revision(spec["intent"])
    require(type(spec["feature"]) is str and 0 < len(spec["feature"]) <= 180, "bad feature")
    require(type(spec["timeout"]) is int and 1 <= spec["timeout"] <= 900, "bad timeout")
    require(type(spec["support"]) is list and len(spec["support"]) <= 64, "bad support")
    require(type(spec["cases"]) is list and 1 <= len(spec["cases"]) <= 64, "empty suite")
    cases = set()
    for item in spec["cases"]:
        extra = (("precedes",) if spec["version"] == 2 and type(item) is dict
                 and "precedes" in item else ())
        exact(item, case_fields + extra)
        name = item["id"]
        require(type(name) is str and SLUG.fullmatch(name) and name not in cases,
                "invalid or repeated case")
        cases.add(name)
        require(type(item["path"]) is str and 0 < len(item["path"]) <= 512, "missing user path")
        facts(item["goal"])
        if spec["version"] == 2:
            validate_case(item)
    root = source.parent.resolve()
    driver = _file(root, spec["driver"])
    require(driver.suffix == ".py", "drivers use a reviewed Python shim")
    inputs = {}
    for name in [spec["driver"], *spec["support"]]:
        p = _file(root, name)
        require(name not in inputs, "duplicate dependency")
        inputs[name] = artifact(p)
    pin = digest(canonical({"plan": spec, "inputs": inputs}))
    return Plan(source, driver, spec, inputs, pin)


def requirements(path, plan):
    data = read(path)
    if plan.spec["version"] == 2:
        from .effects import validate_claims
        return validate_claims(data, plan)
    exact(data, plan.cases)
    for case, claim in data.items():
        exact(facts(claim), plan.cases[case]["goal"])
    return data
