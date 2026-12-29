"""Turn a repeated JVM layering review into a deterministic CI check."""
import os
import re
import shutil
import subprocess
from collections import defaultdict, deque
from pathlib import Path

from .contracts import exact, read, require


def in_package(cls, prefix):
    return cls.startswith(prefix + ".")


def edges(text):
    graph = defaultdict(set)
    for line in text.splitlines():
        if " -> " not in line or not line.startswith(" "):
            continue
        left, right = line.strip().split(" -> ", 1)
        left = left.strip()
        fields = right.split()
        require(len(fields) >= 2 and " " not in left and "not found" not in right,
                "unresolved or unsupported jdeps output")
        graph[left].add(fields[0])
    require(bool(graph), "no dependency graph")
    return graph


def check(graph, rules):
    require(type(rules) is list and 0 < len(rules) <= 128, "expected boundary rules")
    findings = []
    for rule in rules:
        exact(rule, ("from", "forbid", "use"))
        for value in rule.values():
            require(type(value) is str and re.fullmatch(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*", value),
                    "expected Java package prefix")
        sources = sorted(k for k in graph if in_package(k, rule["from"]))
        require(sources, "no compiled classes match " + rule["from"])
        queue = deque([[s] for s in sources])
        seen = set(sources)
        reported = set()
        while queue:
            path = queue.popleft()
            for target in sorted(graph.get(path[-1], ())):
                # A forbidden subpackage can also be among the initial sources.
                if in_package(target, rule["forbid"]):
                    if target not in reported:
                        reported.add(target)
                        findings.append({"rule": rule, "chain": path + [target]})
                elif target not in seen:
                    seen.add(target)
                    queue.append(path + [target])
    return findings


def guard(policy, classes):
    rules = read(policy)
    require(classes.is_dir() and not classes.is_symlink(), "provide a class output directory")
    files = list(classes.rglob("*"))
    require(not any(p.is_symlink() for p in files) and any(p.suffix == ".class" for p in files),
            "empty or linked classes directory")
    jdk = os.environ.get("JDK17_HOME") or os.environ.get("JAVA_HOME")
    binary = str(Path(jdk) / "bin/jdeps") if jdk else shutil.which("jdeps")
    require(binary, "install JDK 17 with jdeps")
    try:
        pc = subprocess.run([binary, "-J-Xmx160m", "-J-XX:ActiveProcessorCount=1",
                             "-J-Duser.language=en", "-verbose:class", "-filter:none",
                             str(classes.resolve())], text=True, capture_output=True, timeout=45)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("jdeps timeout") from exc
    require(pc.returncode == 0 and "Warning:" not in pc.stdout, "incomplete jdeps analysis")
    graph = edges(pc.stdout)
    findings = check(graph, rules)
    return {"verdict": "REJECT" if findings else "PASS", "findings": findings,
            "classes": len(graph), "release_authorized": False}
