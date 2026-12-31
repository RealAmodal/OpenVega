"""Roots a Fire Stick over ADB and installs the patches on it, each on its own.

Everything that runs as root goes through Stick.root(): one script, quoted once, with the exit code the root helper reports.
Every patch has a check that is really done on the stick, so a patch only shows as installed when it is.
"""
import csv
import hashlib
import re
import secrets
import shlex
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path

from openvega.core import log
from openvega.root import settings_patch
from openvega.system import here as system

FILES = Path(__file__).resolve().parent / "device"
VERSIONS = Path(__file__).resolve().parent / "versions.csv"  # every file an earlier OpenVega put on a stick, so it can be recognised and updated
HOME, BOOT = "/var/lib/developer", "/var/lib/servicergrd"
FIRST, KEPT = "/tmp/openvega-roothelper", HOME + "/openvega-roothelper"  # the root helper, before and after persistence
SETTINGS = "/var/lib/pkgmgrd/packages/com.amazon.vegatvsettings/bundle/index.hermes.bundle"
PLATFORM, IDME = "/etc/platform-info", "/usr/bin/idme"  # which model it is, and the tool for its flags
LABEL = "cat /proc/self/attr/current > /tmp/openvega-client-label"  # tells the root helper who may talk to it
SOCKET, GATE = "/tmp/systemglass.sock", "/tmp/SystemGlassOnDeviceTools"
START = (  # the short one works on all of them as far as known, the long one is what 0.1.1 used
    "x;/tmp/r>/tmp/l 2>&1& #",
    "ex;setsid /tmp/r </dev/null >/tmp/l 2>&1 & #",
)


@lru_cache(None)
def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@lru_cache(None)
def earlier():
    """{sha256: (version, whether this version replaces it)} of the files earlier versions of OpenVega put on a stick."""
    with VERSIONS.open(newline="", encoding="utf-8") as table:
        return {row["sha256"]: (row["version"], row["replace"] == "yes") for row in csv.DictReader(table)}


class Failed(Exception):
    """What went wrong, in words for the person using it."""


class Stick:
    def __init__(self, adb, name):
        self.adb, self.name, self.helper, self.host = str(adb), name, "", None
        self.log = []  # every step and command of this try, with what came back, for a report

    def note(self, kind, what, code=None, said=""):
        """One line per command, and the last lines it printed under it. Long scripts are cut short: the step names say what they were for."""
        line = " ".join(str(what).split())
        self.log.append(f"{time.strftime('%H:%M:%S')}  {kind:<5} {line[:160]}{'...' if len(line) > 160 else ''}" + (f"  (exit {code})" if code is not None else ""))
        self.log += ["          " + out[:200] for out in str(said).strip().splitlines()[-12:] if out.strip()]
        del self.log[:-400]

    def run(self, *words, timeout=60):
        """When adb says the stick is offline or not found, the command never reached it, so it's sent again after a moment."""
        log.write("adb", f"$ adb -s {self.name} " + " ".join(words))
        for tries in range(3):
            try:
                if system.ADB:
                    code, said = system.ADB(["-s", self.name, *words], timeout)
                else:
                    done = subprocess.run([self.adb, "-s", self.name, *words], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, **system.QUIET)
                    code, said = done.returncode, done.stdout + done.stderr
            except (subprocess.TimeoutExpired, TimeoutError):
                log.error("adb")
                raise Failed("The Fire Stick stopped answering.")
            said = said.decode("utf-8", "replace")
            log.write("adb", f"{said}\nexit code {code}".strip())
            if not (code and re.search(r"^(adb: )?error: (device offline|device '.*' not found|no devices/emulators found)", said, re.M)) or tries == 2:
                return code, said
            time.sleep(2)

    def shell(self, script, timeout=60):
        """The exit code and output of a script run as the normal developer user."""
        _, said = self.run("shell", f"{script}\necho \"\nEXIT=$?\"", timeout=timeout)
        found = re.search(r"^EXIT=(\d+)\s*$", said, re.M)
        code, said = (int(found[1]) if found else 255), said[:found.start()].strip() if found else said.strip()
        self.note("shell", script, code, said)
        return code, said

    def push(self, local, remote):
        code, said = self.run("push", str(local), remote, timeout=120)
        self.note("copy", f"{Path(local).name} to {remote}", code, said if code else "")
        if code:
            raise Failed(f"Could not copy {Path(local).name} to the Fire Stick: {said.strip()}")

    def root(self, script, timeout=60):
        """The same as root. The helper joins its words with spaces and reads one line, so it gets the script as one word."""
        line = "; ".join(part.strip() for part in script.strip().splitlines())
        for tries in range(2):
            _, said = self.run("shell", f"{self.helper} {shlex.quote(line)}", timeout=timeout)
            found = re.search(r"^OPENVEGA_(EXIT|SIGNAL)=(\d+)\s*$", said, re.M)
            if found or not re.search(r"^(socket|connect|write): ", said, re.M):  # those mean it never reached rootd, so nothing ran yet
                break
            time.sleep(1)
        if not found:
            self.note("root", script, 255, said)
            return 255, said.strip()
        code, said = int(found[2]) + (128 if found[1] == "SIGNAL" else 0), said[:found.start()].strip()
        self.note("root", script, code, said)
        return code, said

    def must(self, script, what, timeout=60):
        code, said = self.root("set -e\n" + script.strip(), timeout)
        if code:
            raise Failed(f"{what}: {said or f'exit {code}'}")
        return said

    def rooted(self):
        """True when there is root right now. Finds the helper that works, also one from OpenVega 0.1."""
        for path in (FIRST, KEPT, "/run/devmode/openvega-roothelper"):
            self.helper = path
            if "uid=0" in self.root("/usr/bin/id", timeout=10)[1]:
                if path != FIRST:  # work from a copy, because installing replaces the kept one
                    self.shell(f"cp {path} {FIRST}.now && chmod 0555 {FIRST}.now")
                    self.helper = FIRST + ".now"
                return True
        self.helper = ""
        return False

    def boot_id(self):
        return self.shell("cat /proc/sys/kernel/random/boot_id")[1]

    def install(self, files, folder, mode="0555"):
        """Copies files next to where they go, then swaps them in, so a cut cable never leaves half a file."""
        for file in files:
            self.push(FILES / file, "/tmp/openvega-" + file)
        names = " ".join(files)
        self.must(f"""
            install -d -o root -g root -m 0755 {folder}
            for f in {names}; do install -o root -g root -m {mode} /tmp/openvega-$f {folder}/$f.new && setfattr -n security.SMACK64 -v _ {folder}/$f.new && cmp -s /tmp/openvega-$f {folder}/$f.new && mv -f {folder}/$f.new {folder}/$f || exit 1; done
            sync; rm -f {" ".join("/tmp/openvega-" + f for f in files)}""", "Copying files", 120)

    def outside(self):
        """Where the stick's real files are, seen from the root helper. Some versions give it its own view of them."""
        if self.host is None:
            self.host = "/proc/1/root" if self.root("test -e /proc/1/root/usr/bin/servicergrd")[0] == 0 else ""
        return self.host


def get_root(stick, say=lambda words: None):
    """Root until the next restart, through SystemGlass."""
    if stick.rooted():
        return
    say("Getting root")
    stick.push(FILES / "openvega-rootd", "/tmp/r")
    stick.push(FILES / "openvega-roothelper", FIRST)
    code, said = stick.shell(f"chmod 0555 /tmp/r {FIRST} && {LABEL}")
    if code:
        raise Failed(f"Could not prepare the Fire Stick: {said}")
    for gate in (False, True):  # SystemGlass can leave its socket behind when it stops, so a socket alone doesn't mean it's there
        if gate or stick.shell(f"test -S {SOCKET}")[0]:
            if stick.shell(f"test -d {GATE} && ! test -w {GATE}")[0] == 0:  # root started once this boot, then stopped, and only a restart clears it
                raise Failed("Connection to root lost. Restart the Fire Stick, then try again.")
            stick.shell(f"umask 022; mkdir -p {GATE}; : > {GATE}/SystemGlass.enable; chmod 0755 {GATE}; chmod 0644 {GATE}/SystemGlass.enable")
            if not wait(lambda: stick.shell(f"test -S {SOCKET}")[0] == 0, 10):
                raise Failed("Root did not start. Restart the Fire Stick, then try again.")
        for start in START:
            with tempfile.TemporaryDirectory() as folder:
                Path(folder, "start.grpc").write_bytes(request(start))
                stick.push(Path(folder, "start.grpc"), "/tmp/openvega-start.grpc")
            stick.shell(f"curl --http2-prior-knowledge --unix-socket {SOCKET} --max-time 8 -sS -o /dev/null -H 'content-type: application/grpc' -H 'te: trailers' "
                        "--data-binary @/tmp/openvega-start.grpc http://localhost/platform.kepler.systemglass.service.SystemGlass/GetTopProcessData", timeout=20)
            if wait(stick.rooted, 8):
                return
    if wait(stick.rooted, 10):  # root can come up just after the last wait
        return
    log = stick.shell("cat /tmp/l")[1]
    raise Failed("Could not get root." + (f" The Fire Stick said: {log}" if log else ""))


def request(text):
    data, size, head = text.encode(), len(text.encode()), bytearray(b"\x0a")
    while size >= 0x80:
        head.append(size & 0x7F | 0x80)
        size >>= 7
    field = bytes(head) + bytes([size]) + data
    return b"\x00" + len(field).to_bytes(4, "big") + field


def key(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=1 << 14, r=8, p=1, dklen=32)


def wait(done, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if done():
            return True
        time.sleep(0.3)
    return False


class Persistence:
    """Root again after every restart. ServiceRegistrar loads our library, which starts the root helper."""
    id, name = "persistence", "Persistence (auto-root)"

    def files(self, stick):
        at = stick.outside() + BOOT
        return [(f"{at}/libopenvega-boot.so", "libopenvega-boot.so"), (f"{at}/openvega-rootd", "openvega-rootd"), (KEPT, "openvega-roothelper"),
                (f"{HOME}/openvega-brand.sh", "openvega-brand.sh"), (f"{HOME}/openvega-logo.png", "openvega-logo.png")]

    def update(self, stick):
        self.install(stick)  # the one running now keeps going until the next restart

    def installed(self, stick):
        at = stick.outside() + BOOT
        return stick.root(f"grep -qx LD_PRELOAD={BOOT}/libopenvega-boot.so {at}/env.conf && test -s {at}/libopenvega-boot.so && test -x {at}/openvega-rootd && test -x {KEPT}")[0] == 0

    def install(self, stick):
        at = stick.outside() + BOOT
        stick.shell(LABEL)
        stick.install(["openvega-roothelper", "openvega-brand.sh"], HOME)
        stick.install(["openvega-logo.png"], HOME, "0644")
        stick.install(["libopenvega-boot.so"], at, "0644")
        stick.install(["openvega-rootd"], at)
        stick.must(f"""
            cp /tmp/openvega-client-label {HOME}/openvega-client-label
            if test -e {at}/env.conf && ! grep -q openvega {at}/env.conf && test ! -e {at}/env.conf.openvega-backup; then cp -p {at}/env.conf {at}/env.conf.openvega-backup; fi
            printf 'LD_PRELOAD={BOOT}/libopenvega-boot.so\\n' > {at}/env.conf.new
            chmod 0644 {at}/env.conf.new; setfattr -n security.SMACK64 -v _ {at}/env.conf.new; sync; mv -f {at}/env.conf.new {at}/env.conf; sync""", "Turning on persistence")
        stick.root(f"/bin/sh {HOME}/openvega-brand.sh apply", 60)  # our logo on the Home screen. If it doesn't fit this version, nobody misses it

    def remove(self, stick):
        at = stick.outside() + BOOT
        stick.root(f"/bin/sh {HOME}/openvega-brand.sh restore", 60)
        stick.must(f"""
            if test -e {at}/env.conf.openvega-backup; then mv -f {at}/env.conf.openvega-backup {at}/env.conf; else rm -f {at}/env.conf; fi
            sync; rm -f {at}/libopenvega-boot.so {at}/openvega-rootd {HOME}/openvega-brand.sh {HOME}/openvega-logo.png {HOME}/openvega-client-label {KEPT}""", "Removing persistence")


class RootHelper:
    """Root over USB or the network that starts early in the boot, for when normal root breaks."""
    id, name = "helper", "Early boot root helper"
    STATE, KEY, SALT = HOME + "/openvega-recovery", HOME + "/openvega-recovery.key", HOME + "/openvega-recovery.salt"
    STOP = 'if test -s /run/openvega-recoveryd.pid; then kill "$(cat /run/openvega-recoveryd.pid)" || true; fi'

    def files(self, stick):
        return [(f"{stick.outside()}{BOOT}/openvega-recoveryd", "openvega-recoveryd"), (f"{HOME}/openvega-recovery-usb.sh", "openvega-recovery-usb.sh")]

    def update(self, stick):
        """Its password stays. rootd starts the new one as soon as the old one stops."""
        self.install(stick)
        stick.must(self.STOP, "Restarting the root helper")

    def installed(self, stick):
        return stick.root(f"test -x {stick.outside()}{BOOT}/openvega-recoveryd && test -x {HOME}/openvega-recovery-usb.sh && test -s {self.STATE}/installed-boot-id")[0] == 0

    def install(self, stick, password=""):
        """Without a password it only works over USB, because on the network anyone could use it."""
        stick.install(["openvega-recoveryd"], stick.outside() + BOOT)
        stick.install(["openvega-recovery-usb.sh"], HOME)
        stick.must(f"install -d -m 0700 {self.STATE} && cat /proc/sys/kernel/random/boot_id > {self.STATE}/installed-boot-id", "Starting the root helper")
        if password:
            self.lock(stick, password)

    def lock(self, stick, password):
        """The stick only gets a key made from the password, never the password itself. A helper that is running starts again with it."""
        salt = secrets.token_bytes(16)
        with tempfile.TemporaryDirectory() as folder:
            for file, value in (("key", key(password, salt)), ("salt", salt)):
                Path(folder, file).write_bytes(value.hex().encode() + b"\n")  # bytes: Windows would write its own line ends
                stick.push(Path(folder, file), f"/tmp/openvega-recovery.{file}")
        stick.must(f"""
            for f in key salt; do install -o root -g root -m 0600 /tmp/openvega-recovery.$f {HOME}/openvega-recovery.$f.new && setfattr -n security.SMACK64 -v _ {HOME}/openvega-recovery.$f.new || exit 1; done
            mv -f {self.SALT}.new {self.SALT}; mv -f {self.KEY}.new {self.KEY}; sync; rm -f /tmp/openvega-recovery.key /tmp/openvega-recovery.salt; {self.STOP}""", "Setting the password")

    def locked(self, stick):
        return stick.root(f"test -s {self.KEY} && test -s {self.SALT}")[0] == 0

    def remove(self, stick):
        stick.must(f"rm -rf {self.STATE} {self.KEY} {self.SALT} {stick.outside()}{BOOT}/openvega-recoveryd {HOME}/openvega-recovery-usb.sh; {self.STOP}", "Removing the root helper")


class Settings:
    """Both changes to the Settings app. They're one file, so it's always written again from the original with the parts that are on."""

    @staticmethod
    def bundle(stick):
        """Where the Settings app is. Every version seen keeps it in the same place, but look rather than assume."""
        if not getattr(stick, "settings", None):
            stick.settings = stick.root(f"for f in {SETTINGS} /var/lib/pkgmgrd/packages/com.amazon.vegatvsettings*/bundle/index.hermes.bundle; do "
                                        'if test -s "$f"; then echo "$f"; break; fi; done')[1].strip().splitlines()[-1:] or [""]
            stick.settings = stick.settings[0]
        if not stick.settings:
            raise Failed("The Settings app wasn't found on this Fire Stick.")
        return stick.settings

    @staticmethod
    def script(stick, command):
        return f"OPENVEGA_SETTINGS_BUNDLE={shlex.quote(Settings.bundle(stick))} /bin/sh {HOME}/openvega-settings.sh {command}"

    @staticmethod
    def parts(stick):
        """OpenVega 0.1 had its own script, but kept the same record of what it changed, so its patch counts as both parts."""
        try:
            bundle = Settings.bundle(stick)
        except Failed:
            return set()
        said = stick.root(f"""if test -e {HOME}/openvega-settings.sh; then {Settings.script(stick, "status")}
            elif test -e {HOME}/openvega-developer-options.sh && test "$(sha256sum {shlex.quote(bundle)} | cut -d ' ' -f 1)" = "$(cat {HOME}/openvega-developer-options/installed.sha256 2>/dev/null)"; then echo 'settings=offline wifi'; fi""")[1]
        found = re.search(r"^settings=(.*)$", said, re.M)
        return set(found[1].split()) & {"offline", "wifi"} if found else set()

    @staticmethod
    def write(stick, parts):
        stick.install(["openvega-settings.sh"], HOME)
        if not parts:
            stick.must(f"{Settings.script(stick, 'restore')}; rm -f {HOME}/openvega-settings.sh", "Restoring Settings", 120)
            return
        original = stick.must(Settings.script(stick, "original"), "Reading Settings", 60).splitlines()[-1]
        with tempfile.TemporaryDirectory() as folder:
            stick.must(f"cp {original} /tmp/openvega-settings && chmod 0644 /tmp/openvega-settings && chown 5000:5000 /tmp/openvega-settings && "
                       "setfattr -n security.SMACK64 -v \"$(cat /tmp/openvega-client-label 2>/dev/null || echo _)\" /tmp/openvega-settings", "Reading Settings", 60)
            code, said = stick.run("pull", "/tmp/openvega-settings", folder + "/settings", timeout=180)
            stick.root("rm -f /tmp/openvega-settings")
            if code:
                raise Failed(f"Could not read Settings: {said.strip()}")
            try:
                found = settings_patch.edits(Path(folder, "settings").read_bytes())
            except ValueError as why:
                raise Failed(str(why))
            lines = ["#" + " ".join(sorted(parts))]
            for part in sorted(parts):
                if isinstance(found[part], str):
                    raise Failed(f"This version of Settings is different: {found[part]}")
                lines += [f"{at} {old.hex()} {new.hex()}" for at, old, new in found[part]]
            Path(folder, "edits").write_bytes("\n".join(lines).encode() + b"\n")
            stick.push(folder + "/edits", "/tmp/openvega-settings-edits")
        stick.must(f"{Settings.script(stick, 'apply /tmp/openvega-settings-edits')}; rm -f {HOME}/openvega-developer-options.sh", "Changing Settings", 120)  # 0.1's script, replaced by this one


class OfflineMenu:
    """Unlocks the Developer Mode menu without internet."""
    id, name = "offline", "Developer Mode menu, offline unlock"

    def files(self, stick):
        return [(f"{HOME}/openvega-settings.sh", "openvega-settings.sh")]

    old = [f"{HOME}/openvega-developer-options.sh"]  # 0.1's, replaced by openvega-settings.sh

    def update(self, stick):
        """Written again from Amazon's original, with the same parts on."""
        Settings.write(stick, Settings.parts(stick))

    def installed(self, stick):
        return "offline" in Settings.parts(stick)

    def install(self, stick):
        Settings.write(stick, Settings.parts(stick) | {"offline"})

    def remove(self, stick):
        Settings.write(stick, Settings.parts(stick) - {"offline"})


class Blocking:
    """Updates, telemetry and remote management. Root only comes back partway through a boot, so the network waits for it."""
    id, name = "blocking", "OTA + telemetry blocking"
    TOOLS = ["openvega-ota.sh", "openvega-protection.sh", "openvega-network.sh", "openvega-networkctl"]

    def state(self, stick):
        said = stick.root("; ".join(f"/bin/sh {HOME}/{t} status" for t in self.TOOLS[:3]), 60)[1]
        return {
            "ota": "ota_policy=blocked" in said and said.count("ota_unit=") == len(re.findall(r"^ota_unit=\S+ enabled=masked\S* active=inactive", said, re.M)) > 0,
            "telemetry": re.search(r"^protection_mode=(protected|lockdown) control_hosts=blocked", said, re.M) is not None,
            "network": "network_boot_policy=protected" in said,
            "strict": "protection_mode=lockdown" in said,
        }

    def files(self, stick):
        return [(f"{HOME}/{tool}", tool) for tool in self.TOOLS]

    def update(self, stick):
        """The stick runs these at every boot, so new files are enough. Nothing is set up again: if the new files don't recognise what's set up,
        the old ones go back, and the stick is exactly as it was."""
        stick.install(self.TOOLS, HOME)

    def installed(self, stick):
        state = self.state(stick)
        return state["ota"] and state["telemetry"] and state["network"]

    def install(self, stick, strict=False):
        """Each part is tried even when another fails. What failed is said at the end, with what it means."""
        stick.install(self.TOOLS, HOME)
        failed = []
        for part, script in (
                ("OTA blocking", f"/bin/sh {HOME}/openvega-ota.sh stage && /bin/sh {HOME}/openvega-ota.sh confirm"),
                ("Telemetry blocking", f"/bin/sh {HOME}/openvega-protection.sh {'lockdown' if strict else 'protected'}")):
            code, said = stick.root(script, 120)
            if code:
                failed.append(f"{part}: {said or f'exit {code}'}")
        if not failed:  # with a block missing the network would never come back
            if not (persistent.installed(stick) and (stick.name.count(":") == 0 or offline.installed(stick) or helper.installed(stick))):
                failed.append("Network at boot: needs persistence and a second way in, so it was left on")
            else:
                code, said = stick.root(f"/bin/sh {HOME}/openvega-network.sh install", 60)
                if code:
                    failed.append(f"Network at boot: {said or f'exit {code}'}")
                try:
                    if "wifi" not in Settings.parts(stick):  # already there: Settings stays exactly as it is
                        Settings.write(stick, Settings.parts(stick) | {"wifi"})
                except Failed as why:
                    failed.append(f"Network at boot: {why}")
        if failed:
            raise Failed("\n".join(failed))

    def remove(self, stick):
        if "wifi" in Settings.parts(stick):
            Settings.write(stick, Settings.parts(stick) - {"wifi"})
        for tool in ("network", "protection", "ota"):  # the network first, or it would stay off
            stick.must(f"if test -e {HOME}/openvega-{tool}.sh; then /bin/sh {HOME}/openvega-{tool}.sh restore; fi", f"Turning off {tool}", 120)
        stick.must(f"rm -f {' '.join(HOME + '/' + t for t in self.TOOLS)}", "Removing blocking")


class PermanentSetupBypass:
    """Marks OOBE (Initial Setup) as complete. Until this setting is true, Vega OS opens Initial Setup on every boot."""
    id, name = "setup", "Permanent Setup Bypass"
    DONE = "com.amazon.devconf/system/oobe/oobe-complete"

    def files(self, stick):
        return []

    def installed(self, stick):
        return "'true'" in stick.root(f"vdcm get {self.DONE}")[1]

    def install(self, stick):
        stick.must(f"vdcm set {self.DONE} true", "Installing Permanent Setup Bypass")
        stick.root("vlcm launch-app pkg://com.amazon.smplighthouse.launcher.main; vlcm terminate-app --pkg-id com.amazon.vegaoobe --force")

    def remove(self, stick):
        stick.must(f"vdcm set {self.DONE} false", "Removing Permanent Setup Bypass")


persistent, helper, offline, blocking, setup = PATCHES = Persistence(), RootHelper(), OfflineMenu(), Blocking(), PermanentSetupBypass()


def hashes(stick, paths):
    if not paths:
        return {}
    said = stick.root(f"sha256sum {' '.join(shlex.quote(p) for p in paths)} 2>/dev/null; true")[1]
    return {path: sha for sha, path in re.findall(r"^([0-9a-f]{64})\s+(\S+)\s*$", said, re.M)}


def version(stick, patch):
    """The earlier OpenVega this patch's files came from, if this version fixes something in them. Otherwise "current": files that work,
    files nobody knows (someone's own build) and this version's files are all left as they are."""
    found = hashes(stick, [at for at, _ in patch.files(stick)] + getattr(patch, "old", []))
    due = sorted({earlier()[sha][0] for sha in found.values() if earlier().get(sha, ("", False))[1]})
    return due[0] if due else "current"


def update(stick, say=lambda patch, state, words="": None):
    """Replaces only the files this version fixes, one patch at a time. The old files are kept until the new ones check out, and put back if they don't,
    so a stick never ends up with less than it had. Then undoes what an earlier version changed that it shouldn't have. {id: what went wrong}"""
    failed, came = {}, set()
    for patch in PATCHES:
        if not patch.installed(stick):
            continue
        came |= {earlier()[sha][0] for sha in hashes(stick, [at for at, _ in patch.files(stick)] + getattr(patch, "old", [])).values() if sha in earlier()}
        if version(stick, patch) == "current":
            continue
        files = " ".join(shlex.quote(at) for at, _ in patch.files(stick))
        say(patch, "installing")
        stick.must(f"for f in {files}; do if test -e \"$f\"; then cp -p \"$f\" \"$f.openvega-previous\"; fi; done", "Keeping the old files")
        try:
            patch.update(stick)
            if version(stick, patch) != "current" or not patch.installed(stick):
                raise Failed("The new version didn't check out on the Fire Stick.")
            stick.root(f"for f in {files}; do rm -f \"$f.openvega-previous\"; done")
            say(patch, "updated")
        except Failed as why:
            stick.root(f"for f in {files}; do if test -e \"$f.openvega-previous\"; then mv -f \"$f.openvega-previous\" \"$f\"; fi; done; sync")
            failed[patch.id] = f"{why} The old version was kept."
            say(patch, "failed", failed[patch.id])
    if "0.1" in came:
        undo_flags(stick)
    return failed


def undo_flags(stick):
    """OpenVega 0.1 turned on bit 0 of fos_flags. On the 4K 3rd Gen, Amazon's boot scripts then keep the USB port from taking keyboards, and the HD is
    expected to do the same. Only undone when it is exactly that bit, because what it was before was never saved."""
    model = re.search(r'^PRODUCT_MODEL="?(\w+)', stick.shell(f"cat {PLATFORM}")[1], re.M)
    if model and model[1] in ("AFTCR001", "AFTCL001") and stick.root(f"{IDME} print fos_flags")[1].strip().lower() in ("1", "0x1"):
        stick.must(f"{IDME} fos_flags 0x0", "Undoing OpenVega 0.1's fos_flags")


def install(stick, patches, say=lambda patch, state, words="": None, strict=False, password=""):
    """Installs these patches in the order they need each other. One failing never stops or undoes another. {id: what went wrong}"""
    failed, boot = {}, stick.boot_id()
    for patch in [p for p in PATCHES if p in patches]:
        say(patch, "installing")
        try:
            patch.install(stick, *{blocking: [strict], helper: [password]}.get(patch, []))
            if not patch.installed(stick):
                raise Failed("It was installed, but checking it on the Fire Stick failed.")
            say(patch, "installed")
        except Failed as why:
            failed[patch.id] = str(why)
            say(patch, "failed", str(why))
        if stick.boot_id() != boot:
            raise Failed("The Fire Stick restarted. Start again when it's back.")
    return failed
