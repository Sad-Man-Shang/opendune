"""Run one reviewed driver per path. Uncertainty never triggers a second dispatch."""
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .contracts import (LIMIT, SHA, artifact, canonical, digest, exact, load, parse,
                        read, require, requirements)
from .verdict import inspect_event, preflight, score

# Credentials for source hosting, cloud, proxy and model providers are not driver inputs.
DRIVER_ENV = ("HOME", "PATH", "SystemRoot", "JAVA_HOME", "JDK17_HOME", "ANDROID_SDK_ROOT",
              "ANDROID_HOME", "ANDROID_USER_HOME", "ANDROID_EMULATOR_HOME",
              "OPENDUNE_ADB", "OPENDUNE_BOOT_ID", "OPENDUNE_ADB_PORT", "OPENDUNE_SERIAL",
              "OPENDUNE_AVD", "OPENDUNE_APK_SHA256", "OPENDUNE_OBSERVERS_SHA256",
              "LANG", "LC_ALL")


def invoke(plan, case, candidate):
    nonce = secrets.token_hex(16)
    request = {"case": case, "nonce": nonce, "candidate": str(candidate)}
    env = {k: os.environ[k] for k in DRIVER_ENV if k in os.environ}
    with tempfile.TemporaryDirectory(prefix="opendune-") as tmp, tempfile.TemporaryFile() as out:
        env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp)
        with tempfile.TemporaryFile() as inp, tempfile.TemporaryFile() as err:
            inp.write(canonical(request) + b"\n")
            inp.seek(0)
            cmd = [sys.executable, "-I", "-B", str(plan.driver)]
            proc = subprocess.Popen(cmd, stdin=inp, stdout=out, stderr=err,
                                    cwd=tmp, env=env, start_new_session=True)
            end = time.monotonic() + plan.spec["timeout"]
            try:
                while proc.poll() is None:
                    require(time.monotonic() < end, "driver timeout, check cleanup before retry")
                    require(os.fstat(out.fileno()).st_size <= LIMIT and
                            os.fstat(err.fileno()).st_size <= LIMIT, "driver exceeded output budget")
                    time.sleep(0.02)
            finally:
                if proc.poll() is None:
                    if os.name == "posix":
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    else:
                        proc.kill()
                    proc.wait()
            require(proc.returncode == 0, f"driver failed for {case}, exit {proc.returncode}")
            require(os.fstat(err.fileno()).st_size <= LIMIT, "driver log too large")
        out.seek(0)
        answer = parse(out.read(LIMIT + 1))
    fields = ("case", "nonce", "observed")
    exact(answer, fields + ("trace",) if plan.spec["version"] == 2 else fields)
    require(answer["case"] == case and answer["nonce"] == nonce, "stale or unrelated result")
    return answer


def binding(plan, pin, claims_file, candidate):
    require(SHA.fullmatch(pin) and plan.pin == pin, "policy pin mismatch")
    claims = requirements(claims_file, plan)
    return {"version": plan.spec["version"], "pin": pin, "candidate_sha256": artifact(candidate),
            "requirements_sha256": digest(canonical(claims))}, claims


def _check_receipt(output, target, expected=b""):
    # An open descriptor stays writable after its directory entry is replaced.
    info = os.fstat(target.fileno())
    require(info.st_nlink == 1 and output.is_file() and os.path.samestat(info, output.lstat())
            and info.st_size == len(expected), "receipt path or contents changed")
    if expected:
        target.seek(0)
        require(target.read(LIMIT + 1) == expected, "receipt bytes changed")


def verify(plan_file, pin, claims_file, candidate, output, expected=None, expected_claims=None):
    plan = load(plan_file)
    header, claims = binding(plan, pin, claims_file, candidate)
    if expected is not None:
        require(expected == header["candidate_sha256"], "unexpected candidate")
    if expected_claims is not None:
        require(expected_claims == header["requirements_sha256"], "unexpected requirements")
    rejected = preflight(plan, claims)
    require(not output.exists() and not output.is_symlink(), "receipt path already exists")
    # Reserve first so racing dispatches with the same path cannot both start.
    fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w+b") as target:
        events = []
        for case in (() if rejected else plan.cases):
            current, _ = binding(load(plan_file), pin, claims_file, candidate)
            require(current == header, "input drift before dispatch")
            _check_receipt(output, target)
            response = invoke(plan, case, candidate.resolve())
            inspect_event(plan, claims, case, response)
            require(all(e["nonce"] != response["nonce"] for e in events), "reused challenge")
            events.append(response)
        require(binding(load(plan_file), pin, claims_file, candidate)[0] == header,
                "input drift during execution")
        result = score(plan, claims, events)
        raw = canonical({"header": header, "observations": events, "decision": result}) + b"\n"
        require(len(raw) <= LIMIT, "receipt too large")
        _check_receipt(output, target)
        target.write(raw)
        target.flush()
        os.fsync(target.fileno())
        _check_receipt(output, target, raw)
    return {**result, "receipt_sha256": digest(raw), **header}


def replay(plan_file, pin, claims_file, candidate, output, seal):
    plan = load(plan_file)
    header, claims = binding(plan, pin, claims_file, candidate)
    require(artifact(output) == seal, "receipt seal mismatch")
    receipt = read(output)
    require(canonical(receipt) + b"\n" == output.read_bytes()
            and digest(canonical(receipt) + b"\n") == seal, "receipt changed")
    exact(receipt, ("header", "observations", "decision"))
    require(canonical(receipt["header"]) == canonical(header), "unbound receipt")
    result = score(plan, claims, receipt["observations"])
    require(canonical(result) == canonical(receipt["decision"]), "verdict drift")
    return {**result, "receipt_sha256": seal, **header}
