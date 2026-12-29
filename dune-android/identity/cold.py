"""A disposable API 34 lab. All device commands target one private server and one owned VM."""
from contextlib import contextmanager, ExitStack
import hashlib
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from xml.etree import ElementTree as ET

PORT, SERVER = 5586, 5047
SERIAL = f"emulator-{PORT}"
IMAGE = "system-images/android-34/google_apis/x86_64"
DISKS = ("userdata-qemu.img", "encryptionkey.img")
SCRATCH = Path("/private/tmp" if platform.system() == "Darwin" else "/tmp")
MIN_START, FLOOR = 4096, 2048
SYSTEM_ANR = re.compile(r"mCurrentFocus=Window\{[0-9a-f]+ u0 Application Not Responding: "
                        r"(system|com\.android\.systemui)\}")
TITLES = {"system": "Process system isn't responding",
          "com.android.systemui": "System UI isn't responding"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    require(path.is_file() and not path.is_symlink(), "missing or linked input: " + path.name)
    result = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def sdk_files(sdk):
    system = platform.system().lower()
    require(system in ("darwin", "linux") and platform.machine() == "x86_64",
            "this launcher requires an x86-64 Mac or Linux host")
    names = ["platform-tools/adb", "emulator/emulator", "emulator/qemu-img",
             "emulator/bin64/mkfs.ext4",
             f"emulator/qemu/{system}-x86_64/qemu-system-x86_64-headless"]
    names += [f"{IMAGE}/{name}" for name in (
        "system.img", "vendor.img", "kernel-ranchu", "ramdisk.img", "encryptionkey.img",
        "userdata.img", "build.prop", "source.properties", "advancedFeatures.ini")]
    return {name: digest(sdk / name) for name in names}


def check_ports():
    # Fail on occupied ports. Never stop a server we did not launch.
    with ExitStack() as stack:
        for port in (PORT, PORT + 1, SERVER):
            sock = stack.enter_context(socket.socket())
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen()


class Budget:
    def __init__(self, out):
        self.out = out
        self.minimum = float("inf")
        self.peak = 0.0

    def check(self):
        free = min(shutil.disk_usage(p).free // 1048576 for p in (SCRATCH, self.out))
        load = os.getloadavg()[0]
        self.minimum = min(self.minimum, free)
        self.peak = max(self.peak, load)
        require(free >= FLOOR and load < max(18, (os.cpu_count() or 2) * 2.5),
                "runtime resource floor reached")
        return free, load

    def admit(self):
        end = time.monotonic() + 900
        stable = 0
        while time.monotonic() < end:
            free, load = self.check()
            require(free >= MIN_START, "need at least 4096 MiB free")
            stable = stable + 1 if load <= min(9, (os.cpu_count() or 2) * 0.75) else 0
            if stable >= 7:
                if platform.system() != "Darwin":
                    return
                therm = subprocess.run(["/usr/bin/pmset", "-g", "therm"], capture_output=True,
                                       text=True, timeout=8)
                limits = re.findall(r"CPU_(?:Speed|Scheduler)_Limit\s*=\s*(\d+)", therm.stdout)
                if all(int(x) >= 80 for x in limits):
                    return
                stable = 0
            time.sleep(5)
        raise ValueError("host did not settle")


@contextmanager
def private_work():
    work = Path(tempfile.mkdtemp(prefix="odlab-", dir=SCRATCH)).resolve()
    owner = work.stat()
    try:
        yield work
    finally:
        require(not work.is_symlink() and work.parent == SCRATCH.resolve()
                and os.path.samestat(owner, work.lstat()) and owner.st_uid == os.getuid(),
                "scratch identity changed, inspect worker")
        shutil.rmtree(work)


def shutdown(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=40)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=15)
    except ProcessLookupError:
        proc.wait(timeout=10)


def stable(samples):
    recent = samples[-4:]
    return (len(recent) == 4 and recent[-1]["at_ms"] - recent[0]["at_ms"] >= 60000
            and all(s["home"] is True and 0 < s["probe_ms"] < 5500
                    and s["focus"] == recent[-1]["focus"] for s in recent))


def wait_button(window, raw):
    """Allow only one exact Android Wait button. Never guess from screen coordinates."""
    match = SYSTEM_ANR.fullmatch(window)
    require(match and 0 < len(raw) <= 262144 and "<!" not in raw, "unrecognized system dialog")
    body, end, _ = raw.partition("</hierarchy>")
    require(end and raw.count("<hierarchy") == 1, "missing window hierarchy")
    try:
        tree = ET.fromstring(body + end)
    except ET.ParseError as exc:
        raise ValueError("invalid dialog hierarchy") from exc
    nodes = list(tree.iter("node"))
    require(tree.tag == "hierarchy" and tree.get("rotation") == "0" and nodes
            and all(n.get("package") == "android" for n in nodes), "unexpected dialog owner")

    def unique(name):
        found = [n for n in nodes if n.get("resource-id") == "android:id/" + name]
        require(len(found) == 1, "ambiguous dialog control")
        return found[0]

    def bounds(node):
        box = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        require(box, "missing button bounds")
        left, top, right, bottom = map(int, box.groups())
        require(0 <= left < right <= 540 and 0 <= top < bottom <= 960, "unexpected display")
        return left, top, right, bottom

    require(unique("alertTitle").get("text") == TITLES[match[1]], "dialog title mismatch")
    button = unique("aerr_wait")
    require(button.get("class") == "android.widget.Button" and button.get("text") == "Wait"
            and button.get("enabled") == button.get("clickable") == "true", "inactive Wait button")
    left, top, right, bottom = bounds(button)
    x, y = (left + right) // 2, (top + bottom) // 2
    for other in nodes:
        if other is not button and other.get("clickable") == "true":
            l, t, r, b = bounds(other)
            require(not (l <= x < r and t <= y < b), "ambiguous tap target")
    return x, y


def verify_samples(samples):
    require(stable(samples), "launcher not stable")
    used = set()
    for i, sample in enumerate(samples):
        require(i == 0 or sample["at_ms"] > samples[i - 1]["at_ms"], "sample time drift")
        if "wait" in sample:
            owner = sample["wait"]
            require(owner in TITLES and owner not in used and i >= 2 and i + 4 < len(samples)
                    and all(item["home"] is False and item["focus"] == sample["focus"]
                            and item.get("anr") == owner for item in samples[i - 2:i + 1]),
                    "invalid preflight recovery")
            used.add(owner)
    return len(used)


def create_avd(home, name):
    avds = home / ".android" / "avd"
    directory = avds / (name + ".avd")
    directory.mkdir(parents=True)
    (avds / (name + ".ini")).write_text(
        f"avd.ini.encoding=UTF-8\npath={directory}\ntarget=android-34\n")
    settings = {
        "AvdId": name, "avd.ini.displayname": name, "abi.type": "x86_64", "hw.cpu.arch": "x86_64",
        "hw.cpu.ncore": 2, "hw.ramSize": 1536, "hw.lcd.width": 540, "hw.lcd.height": 960,
        "hw.lcd.density": 240, "hw.keyboard": "yes", "hw.gpu.enabled": "yes",
        "hw.gpu.mode": "swiftshader", "hw.sdCard": "no", "hw.camera.back": "none",
        "hw.camera.front": "none", "hw.audioInput": "no", "hw.audioOutput": "no", "hw.gps": "no",
        "disk.dataPartition.size": "768M", "image.sysdir.1": IMAGE + "/", "tag.id": "google_apis",
        "tag.display": "Google APIs", "PlayStore.enabled": "false", "fastboot.forceColdBoot": "yes"}
    (directory / "config.ini").write_text("".join(f"{k}={v}\n" for k, v in settings.items()))
    return directory


class Guest:
    def __init__(self, sdk, work, budget):
        self.sdk, self.home, self.budget = sdk, work, budget
        self.server = self.vm = None
        self.name = "OpenDune" + secrets.token_hex(6)
        self.avd = create_avd(work, self.name)
        self.tools = sdk / "emulator"
        self.adb = str(sdk / "platform-tools/adb")
        android = str(work / ".android")
        self.log = work / "emulator.log"
        self.boot_id = None
        self.admitted = False
        self.used = set()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(work), TMPDIR=str(work),
                        ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk),
                        ANDROID_USER_HOME=android, ANDROID_EMULATOR_HOME=android,
                        ANDROID_AVD_HOME=str(self.avd.parent), ANDROID_ADB_SERVER_PORT=str(SERVER),
                        ADB_MDNS_AUTO_CONNECT="0", OPENDUNE_ADB=self.adb, OPENDUNE_AVD=self.name,
                        OPENDUNE_SERIAL=SERIAL, OPENDUNE_ADB_PORT=str(SERVER))

    def command(self, *args, timeout=20, optional=False):
        require(self.server.poll() is None and self.vm.poll() is None, "lost lab process")
        self.budget.check()
        proc = subprocess.run([self.adb, "-H", "127.0.0.1", "-P", str(SERVER), "-s", SERIAL, *args],
                              capture_output=True, timeout=timeout, env=self.env, stdin=subprocess.DEVNULL)
        if optional and proc.returncode:
            return ""
        require(proc.returncode == 0, "lab command failed: " + " ".join(args[:3]))
        return proc.stdout.decode().strip()

    def shell(self, *args):
        return self.command("shell", *args)

    def identity(self):
        require(self.shell("getprop", "ro.boot.qemu") == "1"
                and self.shell("getprop", "ro.hardware") == "ranchu"
                and self.shell("getprop", "ro.build.version.sdk") == "34"
                and self.shell("getprop", "ro.boot.qemu.avd_name") == self.name
                and self.command("emu", "avd", "name").splitlines() == [self.name, "OK"]
                and self.shell("am", "get-current-user") == "0", "wrong lab target")
        boot = self.shell("cat", "/proc/sys/kernel/random/boot_id")
        require(re.fullmatch("[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", boot)
                and self.boot_id in (None, boot), "changed boot")
        self.boot_id = boot
        self.env["OPENDUNE_BOOT_ID"] = boot
        return hashlib.sha256(boot.encode()).hexdigest()

    def clean(self):
        self.identity()
        packages = self.shell("pm", "list", "packages", "-u").splitlines()
        require("package:android" in packages and not any(
            p.startswith("package:org.opendune.") for p in packages), "unclean lab package state")
        require(self.shell("cmd", "connectivity", "airplane-mode") == "enabled"
                and self.shell("settings", "get", "global", "wifi_on") == "0"
                and self.shell("cmd", "wifi", "status").splitlines()[:1] == ["Wifi is disabled"],
                "network isolation not established")

    def prepare(self, seed, disks):
        if disks is None:
            subprocess.run([self.tools / "bin64/mkfs.ext4", "-q", "-F", "-b", "4096", "-L",
                            "userdata", self.avd / DISKS[0], "196608"], env=self.env,
                           check=True, timeout=90, capture_output=True)
        else:
            for name in DISKS:
                src, dst = seed / name, self.avd / name
                require(not src.stat().st_mode & 0o222 and digest(src) == disks[name], "seed drift")
                if platform.system() == "Darwin":
                    subprocess.run(["/bin/cp", "-c", src, dst], env=self.env, check=True, timeout=120)
                else:
                    shutil.copyfile(src, dst)
                require(not os.path.samefile(src, dst) and digest(dst) == disks[name], "copy drift")
                dst.chmod(0o600)

    @contextmanager
    def powered(self):
        check_ports()
        start = time.monotonic()
        with (self.home / "server.log").open("xb") as server_log, self.log.open("xb") as vm_log:
            try:
                self.server = subprocess.Popen(
                    [self.adb, "-P", str(SERVER), "--one-device", "OPENDUNE_NO_USB",
                     "server", "nodaemon"], start_new_session=True, env=self.env,
                    stdin=subprocess.DEVNULL, stdout=server_log, stderr=subprocess.STDOUT)
                for _ in range(60):
                    require(self.server.poll() is None, "private ADB server exited")
                    try:
                        with socket.create_connection(("127.0.0.1", SERVER), timeout=1):
                            break
                    except OSError:
                        time.sleep(0.25)
                else:
                    raise ValueError("private server did not start")
                self.vm = subprocess.Popen(
                    [self.tools / "emulator", "-avd", self.name, "-port", str(PORT), "-show-kernel",
                     "-cores", "2", "-no-window", "-no-audio", "-no-snapshot", "-no-boot-anim",
                     "-no-metrics", "-crash-report-mode", "never", "-gpu", "swiftshader", "-no-cache",
                     "-data", self.avd / DISKS[0], "-network-user-mode-options", "restrict=on",
                     "-wifi-user-mode-options", "restrict=on"],
                    env=self.env, stdin=subprocess.DEVNULL, stdout=vm_log, stderr=subprocess.STDOUT,
                    start_new_session=True)
                while time.monotonic() - start < 600:
                    time.sleep(2)
                    flag = self.command("shell", "getprop", "sys.boot_completed", optional=True)
                    if flag == "1":
                        break
                else:
                    raise ValueError("boot timeout")
                boot = self.identity()
                self.shell("cmd", "connectivity", "airplane-mode", "enable")
                self.shell("svc", "wifi", "disable")
                for _ in range(30):
                    log = self.log.read_text(errors="replace")
                    elapsed = re.search(r"Boot completed in (\d+) ms", log)
                    if elapsed and "init: init first stage started" in log:
                        break
                    time.sleep(1)
                else:
                    raise ValueError("incomplete cold boot markers")
                self.clean()
                yield {"boot": boot, "kernel_ms": int(elapsed[1]),
                       "ready_ms": int(1000 * (time.monotonic() - start))}
            finally:
                try:
                    shutdown(self.vm)
                finally:
                    shutdown(self.server)
                # netsimd can write statistics after QEMU exits. Retain this private home
                # through its idle timeout, then let private_work remove the whole tree.
                if self.vm is not None and any(self.home.glob("android*/netsimd")):
                    time.sleep(25)

    def seal(self, seed):
        for _ in range(13):
            time.sleep(5)
            self.budget.check()
        self.clean()
        self.shell("sync")
        self.command("shell", "reboot", "-p", optional=True)
        self.vm.wait(timeout=100)
        result = {}
        for name in DISKS:
            target = seed / name
            overlay = self.avd / (name + ".qcow2")
            if overlay.exists():
                for opts in (["check", overlay], ["convert", "-O", "raw", overlay, target]):
                    subprocess.run([self.tools / "qemu-img", *opts], env=self.env,
                                   timeout=120, capture_output=True, check=True)
            else:
                shutil.copyfile(self.avd / name, target)
            require(target.stat().st_size > 0, "empty disk")
            target.chmod(0o400)
            result[name] = digest(target)
        require((seed / DISKS[0]).stat().st_size == 768 * 1048576, "unexpected data disk size")
        return result

    def focus(self):
        return next((s.strip() for s in self.shell("dumpsys", "window").splitlines()
                     if "mCurrentFocus=" in s), "")

    def recover(self, window, samples):
        match = SYSTEM_ANR.fullmatch(window)
        require(not self.admitted and match and match[1] not in self.used and len(samples) >= 3
                and all(not s["home"] and s.get("anr") == match[1]
                        and s["focus"] == hashlib.sha256(window.encode()).hexdigest()
                        for s in samples[-3:]), "not eligible for automatic Wait")
        self.clean()
        if self.focus() != window:
            return
        xml = self.command("exec-out", "uiautomator", "dump", "/dev/tty", timeout=30)
        if self.focus() != window:
            return
        x, y = wait_button(window, xml)
        self.identity()
        if self.focus() != window:
            return
        self.used.add(match[1])
        self.shell("input", "tap", str(x), str(y))
        samples[-1]["wait"] = match[1]
        print("Automatic Wait before dispatch", match[1], flush=True)

    def settle(self, allow_wait=False):
        require(not self.admitted, "guest already admitted")
        # Change only a verified throwaway clone.
        self.identity()
        service = "com.google.android.apps.wellbeing"
        self.shell("pm", "disable-user", "--user", "0", service)
        require("package:" + service in self.shell("pm", "list", "packages", "-d", service).splitlines(),
                "unexpected lab image")

        samples = []
        start = time.monotonic()
        while time.monotonic() - start < 650:
            begin = time.monotonic()
            require(self.shell("cat", "/proc/sys/kernel/random/boot_id") == self.boot_id, "boot changed")
            first = self.focus()
            time.sleep(1)
            second = self.focus()
            now = time.monotonic()
            samples.append({"home": first == second and
                            " u0 com.google.android.apps.nexuslauncher/" in second,
                            "focus": hashlib.sha256(second.encode()).hexdigest(),
                            "at_ms": int((now - start) * 1000), "probe_ms": int((now - begin) * 1000)})
            anr = SYSTEM_ANR.fullmatch(second) if first == second else None
            if anr:
                samples[-1]["anr"] = anr[1]
                print("Preflight dialog", anr[1], "sample", len(samples), flush=True)
                if allow_wait and len(samples) >= 3 and all(
                        s["focus"] == samples[-1]["focus"] and s.get("anr") == anr[1]
                        for s in samples[-3:]):
                    self.recover(second, samples)
            if stable(samples):
                self.clean()
                verify_samples(samples)
                self.admitted = True
                return samples
            time.sleep(20)
        raise ValueError("launcher did not stabilize, no candidate dispatched")
