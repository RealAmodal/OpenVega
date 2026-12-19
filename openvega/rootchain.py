from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Callable

from .builds import BuildProfile, PROFILES, identify_build, parse_os_release


ROOT_HELPER_SHA256 = "e46992543e70170e640bc69bf99a634985fcb9c5af4c2bc19a5afe02bd8eb59c"
ROOTD_SHA256 = "93c1704999082837153373be673389684b3e4bf75aaaad2e0c4ff65fa7ece0b1"
RUNTIME_ROOT_HELPER = "/run/devmode/openvega-roothelper"
PERSISTENT_ROOT_HELPER = "/var/lib/developer/openvega-roothelper"
ROOT_HELPER_PATHS = (RUNTIME_ROOT_HELPER, PERSISTENT_ROOT_HELPER)
REMOTE_ROOT_HELPER = "/tmp/openvega-rootd"
SYSTEMGLASS_SOCKET = "/tmp/systemglass.sock"
SYSTEMGLASS_GATE = "/tmp/SystemGlassOnDeviceTools/SystemGlass.enable"
OTA_POLICY = "/var/lib/developer/openvega-ota.sh"
OTA_POLICY_SHA256 = "b95154acdfd4efffa11f6e90664f1ecdd12c00ce9dd2361376549747baeb8948"
BRAND_ACTION = "/var/lib/developer/openvega-brand.sh"
BRAND_ACTION_SHA256 = "b95649264073cc3ce50f94d96bac456b54e959805026cfe42a5787d658e112ba"
BRAND_LOGO = "/var/lib/developer/openvega-logo.png"
BRAND_LOGO_SHA256 = "b86ba689f15d351a98c410337aa80d1ea23a8c0fc8c319588d2a4ff139cc1235"
DEVELOPER_ACTION = "/var/lib/developer/openvega-developer-options.sh"
DEVELOPER_ACTION_SHA256 = "da6a2383cdec881039e2b00053f64b2a193a114145fa91bea4cf802db47be64d"
PROTECTION_ACTION = "/var/lib/developer/openvega-protection.sh"
PROTECTION_ACTION_SHA256 = "614699ee39878f1a9b0e0adbe847c4354e6e7a29bfdc2c2e984025642c5b3422"
NETWORK_CONTROL = "/var/lib/developer/openvega-networkctl"
NETWORK_CONTROL_SHA256 = "263cf5e9dc0f69777ea6ed3cdd7c73ea7d59c8cb305ff577cdbe92df48b34452"
NETWORK_ACTION = "/var/lib/developer/openvega-network.sh"
NETWORK_ACTION_SHA256 = "2a0908f08d03bf31b5ce61b85f6b0a04ee6b328f138c5d0785afb437efa49337"
RECOVERY_DAEMON = "/var/lib/servicergrd/openvega-recoveryd"
RECOVERY_DAEMON_SHA256 = "5173a8e56eaed5fd600a0aa242d2f23616102f15df01d208591e00bc6351f529"
RECOVERY_USB_ACTION = "/var/lib/developer/openvega-recovery-usb.sh"
RECOVERY_USB_ACTION_SHA256 = "95eef354ed05aa1b531c5fdc15678445040c24659d787b41d63597ed949c4132"
REMOTE_SLOT_CHECK = "/tmp/openvega-slot-check.sh"
SLOT_CHECK_SHA256 = "af67de5d195ba88e92ceac4a0314fbd414684b5122097b8d9b8bedf3d73a0d3d"
SYSTEMGLASS_APP_ID = (
    "ex;rm -rf /run/openvega-root-proof /run/devmode/openvega-root.sock;"
    "setsid /tmp/openvega-rootd </dev/null "
    ">/run/devmode/openvega-rootd.log 2>&1 & #"
)
PERSISTENCE_HASHES = {
    "/var/lib/servicergrd/libopenvega-boot.so":
        "e015fd21e888a009dcc4e62ceae3b26d7f7a794177cbff8527c176859771ba63",
    "/var/lib/servicergrd/openvega-rootd":
        ROOTD_SHA256,
    "/var/lib/developer/openvega-roothelper": ROOT_HELPER_SHA256,
    NETWORK_CONTROL: NETWORK_CONTROL_SHA256,
    "/var/lib/developer/openvega-ota.sh": OTA_POLICY_SHA256,
    BRAND_ACTION: BRAND_ACTION_SHA256,
    BRAND_LOGO: BRAND_LOGO_SHA256,
    DEVELOPER_ACTION: DEVELOPER_ACTION_SHA256,
    PROTECTION_ACTION: PROTECTION_ACTION_SHA256,
    NETWORK_ACTION: NETWORK_ACTION_SHA256,
    RECOVERY_DAEMON: RECOVERY_DAEMON_SHA256,
    RECOVERY_USB_ACTION: RECOVERY_USB_ACTION_SHA256,
    "/var/lib/servicergrd/env.conf":
        "81003233b858742bdf09e422794b4c0547c3d5fcacf31df8b7533398529ad809",
}
HOST_ROOT = "/proc/1/root"


def _persistence_path(path: str) -> str:
    if path.startswith("/var/lib/servicergrd/"):
        return HOST_ROOT + path
    return path


class RootChainError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeviceState:
    model_name: str
    model_id: str
    profile: BuildProfile
    root_active: bool
    root_helper_path: str
    persistence_installed: bool
    ota_policy: str
    custom_persistence_detected: bool = False
    persistence_changed: bool = False
    compatibility: str = "verified"
    compatibility_notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SlotCheck:
    active_slot: str
    selected_slot: str
    slot_a_build: str
    slot_b_build: str
    slot_a_status: str
    slot_b_status: str
    risk: str
    warning: str
    swupdate_state: str = "unknown"
    ota_cache_state: str = "unknown"
    ota_package_state: str = "unknown"
    rescue_request_state: str = "unknown"


@dataclass(frozen=True)
class DeviceDetails:
    hostname: str
    kernel: str
    active_slot: str
    settings_version: str
    home_version: str
    storage_total_kib: int
    storage_free_kib: int


@dataclass(frozen=True)
class DeveloperShellProbe:
    state: str
    detail: str = ""


def find_adb() -> Path:
    configured = os.environ.get("OPENVEGA_ADB", "").strip()
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            return candidate.resolve()
    located = shutil.which("adb.exe" if os.name == "nt" else "adb")
    if located:
        return Path(located).resolve()
    if os.name == "nt":
        root = Path(__file__).resolve().parent.parent
        candidates = []
        for variable in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
            value = os.environ.get(variable, "").strip()
            if value:
                candidates.append(Path(value) / "platform-tools" / "adb.exe")
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            candidates.append(Path(local_app_data) / "Android" / "Sdk" / "platform-tools" / "adb.exe")
        candidates.append(root / ".runtime" / "platform-tools" / "adb.exe")
        candidates.append(root / "platform-tools" / "adb.exe")
        candidates.append(root.parent / "platform-tools" / "adb.exe")
        for candidate in candidates:
            if candidate.is_file():
                return candidate.resolve()
    raise RootChainError(
        "Google Android Platform Tools is required for the developer shell and root stages. "
        "Install official Platform Tools or extract its platform-tools folder beside "
        "Root.cmd."
    )


def probe_build(endpoint: str) -> BuildProfile:
    adb = find_adb()
    _connect(adb, endpoint)
    return _probe_build(adb, endpoint)


def probe_device(endpoint: str) -> DeviceState:
    adb = find_adb()
    _connect(adb, endpoint)
    model_id = _probe_model(adb, endpoint)
    profile = _probe_build(adb, endpoint)
    root_helper_path = _active_root_helper(adb, endpoint)
    root_active = bool(root_helper_path)
    persistence_installed = _persistence_is_installed(adb, endpoint, root_helper_path)
    persistence_changed = (
        not persistence_installed and _openvega_persistence_is_present(adb, endpoint)
    )
    custom_persistence_detected = (
        not persistence_installed and _custom_persistence_is_present(adb, endpoint)
    )
    compatibility_notes: list[str] = []
    if model_id != "AFTCA002":
        compatibility_notes.append(
            f"Product model {model_id or 'unknown'} has not been verified"
        )
    if not profile.verified_compatible:
        compatibility_notes.append(profile.compatibility_note)
    return DeviceState(
        model_name=(
            "Fire TV Stick 4K Select"
            if model_id == "AFTCA002"
            else "Unrecognized Vega device"
        ),
        model_id=model_id,
        profile=profile,
        root_active=root_active,
        root_helper_path=root_helper_path,
        persistence_installed=persistence_installed,
        ota_policy=_ota_status(adb, endpoint, root_helper_path) if root_helper_path else "unavailable",
        custom_persistence_detected=custom_persistence_detected,
        persistence_changed=persistence_changed,
        compatibility="unverified" if compatibility_notes else "verified",
        compatibility_notes=tuple(compatibility_notes),
    )


def probe_device_details(endpoint: str) -> DeviceDetails:
    adb = find_adb()
    _connect(adb, endpoint)
    script = (
        "printf 'hostname='; hostname; "
        "printf 'kernel='; uname -r; "
        "printf 'active_slot='; "
        "sed -n 's/.*orpheusboot.slot_suffix=_\\([ab]\\).*/\\1/p' /proc/cmdline; "
        "printf 'settings='; "
        "vpm info com.amazon.vegatvsettings 2>/dev/null | "
        "sed -n 's/^version:[[:space:]]*//p' | head -n 1; "
        "printf 'home='; "
        "vpm info com.amazon.smplighthouse.launcher 2>/dev/null | "
        "sed -n 's/^version:[[:space:]]*//p' | head -n 1; "
        "df -Pk /data 2>/dev/null | "
        "awk 'NR == 2 {print \"storage_total_kib=\" $2; print \"storage_free_kib=\" $4}'"
    )
    output = _adb(adb, endpoint, "shell", "/bin/sh", "-c", script, timeout=20)
    values: dict[str, str] = {}
    for line in output.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()

    def integer(name: str) -> int:
        try:
            return max(0, int(values.get(name, "0")))
        except ValueError:
            return 0

    return DeviceDetails(
        hostname=values.get("hostname", "") or "unknown",
        kernel=values.get("kernel", "") or "unknown",
        active_slot=values.get("active_slot", "") or "unknown",
        settings_version=values.get("settings", "") or "unknown",
        home_version=values.get("home", "") or "unknown",
        storage_total_kib=integer("storage_total_kib"),
        storage_free_kib=integer("storage_free_kib"),
    )


def _probe_build(adb: Path, endpoint: str) -> BuildProfile:
    os_release = _adb(adb, endpoint, "shell", "cat", "/etc/os-release")
    glass = _adb(adb, endpoint, "shell", "sha256sum", "/usr/bin/SystemGlass")
    match = re.fullmatch(r"([0-9a-fA-F]{64})\s+.+", glass.strip())
    if not match:
        raise RootChainError("could not verify SystemGlass")
    return identify_build(parse_os_release(os_release), match.group(1).lower())


def _probe_model(adb: Path, endpoint: str) -> str:
    platform_info = parse_os_release(
        _adb(adb, endpoint, "shell", "cat", "/etc/platform-info")
    )
    return platform_info.get("PRODUCT_MODEL", "").strip() or "unknown"


def vda_is_ready(endpoint: str) -> bool:
    return probe_developer_shell(endpoint).state == "connected"


def _parse_endpoint(endpoint: str) -> tuple[str, int]:
    host, separator, port_text = endpoint.rpartition(":")
    if not separator or not host:
        raise RootChainError("invalid developer shell endpoint")
    try:
        port = int(port_text)
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError as error:
        raise RootChainError("invalid developer shell port") from error
    return host, port


def probe_developer_port(endpoint: str) -> DeveloperShellProbe:
    """Perform only the lightweight TCP reachability check."""
    host, port = _parse_endpoint(endpoint)
    try:
        with socket.create_connection((host, port), timeout=0.75):
            pass
    except ConnectionRefusedError as error:
        return DeveloperShellProbe("port-closed", str(error))
    except TimeoutError as error:
        return DeveloperShellProbe("unreachable", str(error))
    except OSError as error:
        code = getattr(error, "winerror", None) or getattr(error, "errno", None)
        state = "port-closed" if code in {61, 111, 10061} else "unreachable"
        return DeveloperShellProbe(state, str(error))
    return DeveloperShellProbe("port-open")


def probe_developer_shell(endpoint: str) -> DeveloperShellProbe:
    """Distinguish network reachability, a closed port, and a real VDA handshake."""
    port_probe = probe_developer_port(endpoint)
    if port_probe.state != "port-open":
        return port_probe
    try:
        _connect(find_adb(), endpoint, timeout=3)
    except (OSError, RootChainError) as error:
        return DeveloperShellProbe("not-vda", str(error))
    return DeveloperShellProbe("connected")


def run_root_chain(
    endpoint: str,
    log: Callable[[str], None] | None = None,
    recovery_password: str = "",
) -> int:
    reporter = log or (lambda _message: None)
    adb = find_adb()
    state = probe_device(endpoint)
    reporter(f"Compatible firmware: {state.profile.release}")
    root = Path(__file__).resolve().parent.parent
    if not state.root_active:
        reporter("Staging the deterministic SystemGlass root helper")
        _activate_systemglass_root(adb, endpoint, root, reporter)
    if state.root_active and state.persistence_installed:
        reporter("Root is already installed and active")
        return 0
    _ensure_runtime_root_helper(adb, endpoint)
    reporter("Verifying persistence requirements")
    _verify_persistence_contract(adb, endpoint)
    if not state.profile.verified_compatible or state.compatibility == "unverified":
        reporter("Unverified device passed the live persistence checks")
    reporter("Installing root")
    tool = root / "rootchain" / "install_persistence.py"
    arguments = ["--endpoint", endpoint]
    temporary: list[Path] = []
    try:
        if recovery_password:
            salt = secrets.token_bytes(16)
            key = hashlib.scrypt(
                recovery_password.encode("utf-8"), salt=salt,
                n=1 << 14, r=8, p=1, dklen=32,
            )
            for label, value in (("key", key.hex()), ("salt", salt.hex())):
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="ascii", prefix=f"openvega-recovery-{label}-",
                    delete=False,
                ) as stream:
                    stream.write(value + "\n")
                    temporary.append(Path(stream.name))
            arguments.extend((
                "--recovery-key", str(temporary[0]),
                "--recovery-salt", str(temporary[1]),
            ))
        return _run_python_tool(adb, tool, arguments, reporter)
    finally:
        for path in temporary:
            path.unlink(missing_ok=True)


def _verify_persistence_contract(adb: Path, endpoint: str) -> None:
    command = ("systemctl", "cat", "service-registrar.service")
    try:
        unit = _adb(adb, endpoint, "shell", *command, timeout=15)
    except RootChainError:
        unit = _adb(adb, endpoint, "shell", RUNTIME_ROOT_HELPER, *command, timeout=15)
    if not re.search(
        r"^EnvironmentFile=-?/var/lib/servicergrd/env\.conf$",
        unit,
        re.MULTILINE,
    ):
        raise RootChainError(
            "ServiceRegistrar does not load the required persistence environment file"
        )
    header = _adb(
        adb,
        endpoint,
        "shell",
        "od",
        "-An",
        "-t",
        "u1",
        "-N",
        "20",
        "/usr/bin/servicergrd",
        timeout=15,
    )
    try:
        values = [int(value) for value in header.split()]
    except ValueError as error:
        raise RootChainError("could not verify the ServiceRegistrar executable") from error
    if len(values) < 20 or values[:4] != [127, 69, 76, 70]:
        raise RootChainError("ServiceRegistrar is not a supported ELF executable")
    machine = values[18] | (values[19] << 8)
    if values[4] != 1 or machine != 40:
        raise RootChainError("ServiceRegistrar is not the required 32-bit ARM build")


def set_ota_policy(
    endpoint: str,
    block: bool,
    log: Callable[[str], None] | None = None,
) -> str:
    reporter = log or (lambda _message: None)
    adb = find_adb()
    _connect(adb, endpoint)
    _ensure_runtime_root_helper(adb, endpoint)
    if not _hashes_match(adb, endpoint, {OTA_POLICY: OTA_POLICY_SHA256}):
        raise RootChainError("OpenVega OTA control is not installed")
    if block:
        reporter("Stopping and temporarily masking OTA services")
        staged = _adb(
            adb, endpoint, "shell", RUNTIME_ROOT_HELPER, OTA_POLICY, "stage", timeout=30,
        )
        if "ota_policy=pending" in staged:
            reporter("Committing the reversible OTA block")
            _adb(
                adb, endpoint, "shell", RUNTIME_ROOT_HELPER, OTA_POLICY, "confirm", timeout=30,
            )
        expected = "blocked"
    else:
        reporter("Restoring the saved OTA service state")
        _adb(
            adb, endpoint, "shell", RUNTIME_ROOT_HELPER, OTA_POLICY, "restore", timeout=30,
        )
        expected = "not-managed"
    actual = _ota_status(adb, endpoint, RUNTIME_ROOT_HELPER)
    if actual != expected:
        raise RootChainError(f"OTA policy verification failed: expected {expected}, got {actual}")
    return actual


def protection_mode(endpoint: str) -> str:
    adb = find_adb()
    _connect(adb, endpoint)
    root_helper = _active_root_helper(adb, endpoint)
    if not root_helper:
        return "unavailable"
    if not _hashes_match(
        adb, endpoint, {PROTECTION_ACTION: PROTECTION_ACTION_SHA256}
    ):
        return "not-found"
    try:
        output = _adb(
            adb, endpoint, "shell", root_helper,
            PROTECTION_ACTION, "status", timeout=30,
        )
    except RootChainError:
        return "unknown"
    match = re.search(r"^protection_mode=(protected|lockdown|off)\b", output, re.MULTILINE)
    return match.group(1) if match else "unknown"


def set_protection_mode(
    endpoint: str,
    protected: bool | str,
    log: Callable[[str], None] | None = None,
) -> str:
    reporter = log or (lambda _message: None)
    adb = find_adb()
    _connect(adb, endpoint)
    _ensure_runtime_root_helper(adb, endpoint)
    if not _hashes_match(
        adb, endpoint, {PROTECTION_ACTION: PROTECTION_ACTION_SHA256}
    ):
        raise RootChainError("OpenVega network protection is not installed")
    if protected is True:
        action = "protected"
    elif protected is False:
        action = "restore"
    elif protected in {"protected", "lockdown"}:
        action = protected
    else:
        raise ValueError("protection mode must be protected, lockdown, or off")
    reporter(
        "Applying Strict telemetry blocking" if action == "lockdown"
        else "Applying Reasonable telemetry blocking" if action == "protected"
        else "Turning telemetry blocking off"
    )
    output = _adb(
        adb, endpoint, "shell", RUNTIME_ROOT_HELPER,
        PROTECTION_ACTION, action, timeout=90,
    )
    expected = action if action != "restore" else "off"
    match = re.search(r"^protection_mode=(protected|lockdown|off)\b", output, re.MULTILINE)
    if not match or match.group(1) != expected:
        raise RootChainError(
            f"telemetry blocking verification failed: expected {expected}"
        )
    return expected


def ensure_home_logo(endpoint: str) -> None:
    adb = find_adb()
    _connect(adb, endpoint)
    _ensure_runtime_root_helper(adb, endpoint)
    expected = {BRAND_ACTION: BRAND_ACTION_SHA256, BRAND_LOGO: BRAND_LOGO_SHA256}
    if not _hashes_match(adb, endpoint, expected):
        raise RootChainError("OpenVega home-logo files are missing or changed")
    status = _adb(
        adb, endpoint, "shell", RUNTIME_ROOT_HELPER, BRAND_ACTION, "status", timeout=15,
    )
    if "state=installed" in status or "state=unsupported" in status:
        return
    output = _adb(
        adb, endpoint, "shell", RUNTIME_ROOT_HELPER, BRAND_ACTION, "apply", timeout=45,
    )
    if "OPENVEGA_LOGO_INSTALLED" not in output:
        raise RootChainError("home-logo installation returned without its success marker")
    verified = _adb(
        adb, endpoint, "shell", RUNTIME_ROOT_HELPER, BRAND_ACTION, "status", timeout=15,
    )
    if "state=installed" not in verified:
        raise RootChainError("home-logo installation did not verify")


def check_firmware_slots(endpoint: str) -> SlotCheck:
    adb = find_adb()
    _connect(adb, endpoint)
    _ensure_runtime_root_helper(adb, endpoint)
    root = Path(__file__).resolve().parent.parent
    script = root / "rootchain" / "actions" / "openvega-slot-check.sh"
    if not script.is_file() or _sha256(script) != SLOT_CHECK_SHA256:
        raise RootChainError("missing or changed firmware-slot checker")
    _adb(adb, endpoint, "push", str(script), REMOTE_SLOT_CHECK)
    _adb(adb, endpoint, "shell", "chmod", "0555", REMOTE_SLOT_CHECK)
    output = _adb(
        adb, endpoint, "shell", RUNTIME_ROOT_HELPER, "/bin/sh", REMOTE_SLOT_CHECK,
        timeout=60,
    )
    values: dict[str, str] = {}
    for line in output.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    active = values.get("active_slot", "unknown")
    selected = values.get("selected_slot", "unknown")
    slot_a = values.get("slot_a_build", "unknown") or "unknown"
    slot_b = values.get("slot_b_build", "unknown") or "unknown"
    status_a = values.get("slot_a_status", "unknown")
    status_b = values.get("slot_b_status", "unknown")
    risk, warning = _classify_slot_risk(active, selected, slot_a, slot_b)
    swupdate_state = values.get("swupdate_state", "unknown")
    ota_cache_state = values.get("ota_cache_state", "unknown")
    ota_package_state = values.get("ota_package_state", "unknown")
    rescue_request_state = values.get("rescue_request_state", "unknown")
    activity: list[str] = []
    if swupdate_state == "active":
        activity.append("the firmware installer is active")
        risk = "critical"
    if ota_cache_state == "present":
        activity.append("the OTA download cache contains data")
    if ota_package_state == "present":
        activity.append("the OTA package directory contains data")
    if activity:
        if risk == "safe":
            risk = "warning"
        activity_warning = "OTA preflight found " + ", ".join(activity) + "."
        warning = f"{warning} {activity_warning}".strip()
    return SlotCheck(
        active,
        selected,
        slot_a,
        slot_b,
        status_a,
        status_b,
        risk,
        warning,
        swupdate_state,
        ota_cache_state,
        ota_package_state,
        rescue_request_state,
    )


def _classify_slot_risk(
    active: str,
    selected: str,
    slot_a: str,
    slot_b: str,
) -> tuple[str, str]:
    builds = {"a": slot_a, "b": slot_b}
    known = {profile.release for profile in PROFILES}
    if "534N" in builds.values():
        affected = "A" if slot_a == "534N" else "B"
        if selected.lower() == affected.lower() and selected != active:
            return "critical", (
                f"Slot {affected} is selected for the next boot and contains 534N. "
                "Do not reboot: persistence will be lost and this root path is patched."
            )
        return "critical", (
            f"Slot {affected} contains 534N. Do not switch or boot that slot: "
            "persistence will be lost and this root path is patched."
        )
    unknown = [
        name.upper() for name, build in builds.items()
        if build == "unknown" or build not in known
    ]
    if unknown:
        return "warning", (
            f"Slot(s) {', '.join(unknown)} contain an unknown build. "
            "Do not switch slots until identified."
        )
    return "safe", ""


def _activate_systemglass_root(
    adb: Path,
    endpoint: str,
    root: Path,
    reporter: Callable[[str], None],
) -> None:
    helper = root / "rootchain/runtime/openvega-rootd"
    root_helper = root / "rootchain/runtime/openvega-roothelper"
    expected = {
        helper: ROOTD_SHA256,
        root_helper: ROOT_HELPER_SHA256,
    }
    for path, digest in expected.items():
        if not path.is_file() or _sha256(path) != digest:
            raise RootChainError(f"missing or changed SystemGlass helper: {path.name}")

    helper_expected = {REMOTE_ROOT_HELPER: expected[helper]}
    if not _hashes_match(adb, endpoint, helper_expected):
        _adb(adb, endpoint, "push", str(helper), REMOTE_ROOT_HELPER)
    _adb(
        adb, endpoint, "shell",
        f"test -x {REMOTE_ROOT_HELPER} || chmod 0555 {REMOTE_ROOT_HELPER}",
    )
    if not _hashes_match(adb, endpoint, helper_expected):
        raise RootChainError("SystemGlass helper changed during transfer")

    root_helper_expected = {RUNTIME_ROOT_HELPER: expected[root_helper]}
    if _hashes_match(adb, endpoint, root_helper_expected):
        reporter("Using the verified SystemGlass helper files")
    else:
        remote_root_helper = "/tmp/openvega-roothelper"
        _adb(adb, endpoint, "push", str(root_helper), remote_root_helper)
        _adb(
            adb, endpoint, "shell",
            "mkdir -p /run/devmode && "
            f"cp {remote_root_helper} {RUNTIME_ROOT_HELPER} && "
            f"chmod 0555 {RUNTIME_ROOT_HELPER}",
        )
        if not _hashes_match(adb, endpoint, root_helper_expected):
            raise RootChainError("SystemGlass root client changed during transfer")

    if _root_is_active(adb, endpoint):
        reporter("Using the active OpenVega root session")
        return

    try:
        _adb(adb, endpoint, "shell", "test", "-S", SYSTEMGLASS_SOCKET, timeout=2)
        socket_ready = True
    except RootChainError:
        socket_ready = False

    if socket_ready:
        reporter("Using the active SystemGlass socket")
    else:
        reporter("Creating the SystemGlass enable gate")
        _adb(
            adb, endpoint, "shell",
            "umask 022; mkdir -p /tmp/SystemGlassOnDeviceTools; "
            f": > {SYSTEMGLASS_GATE}; chmod 0755 /tmp/SystemGlassOnDeviceTools; "
            f"chmod 0644 {SYSTEMGLASS_GATE}",
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                _adb(adb, endpoint, "shell", "test", "-S", SYSTEMGLASS_SOCKET, timeout=2)
                break
            except RootChainError:
                time.sleep(0.2)
        else:
            raise RootChainError("SystemGlass socket did not appear")

    reporter("Starting the root helper through SystemGlass")
    request_bytes = _systemglass_request(SYSTEMGLASS_APP_ID)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix="openvega-systemglass-", suffix=".grpc", delete=False) as stream:
            stream.write(request_bytes)
            temporary_path = Path(stream.name)
        remote_request = "/tmp/openvega-root-start.grpc"
        _adb(adb, endpoint, "push", str(temporary_path), remote_request)
        _adb(
            adb, endpoint, "shell",
            "/usr/bin/curl --http2-prior-knowledge "
            f"--unix-socket {SYSTEMGLASS_SOCKET} --max-time 8 -sS "
            "-D /tmp/openvega-root-start.headers "
            "-o /tmp/openvega-root-start.response "
            "-H 'content-type: application/grpc' -H 'te: trailers' "
            f"--data-binary @{remote_request} "
            "http://localhost/platform.kepler.systemglass.service.SystemGlass/GetTopProcessData",
            timeout=15,
        )
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if _root_is_active(adb, endpoint):
            reporter("Deterministic SystemGlass root confirmed")
            return
        time.sleep(0.2)
    raise RootChainError("SystemGlass request completed without root control")


def _systemglass_request(app_id: str) -> bytes:
    encoded = app_id.encode("utf-8")
    field = b"\x0a" + _encode_varint(len(encoded)) + encoded
    return b"\x00" + len(field).to_bytes(4, "big") + field


def _encode_varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("varint value must be non-negative")
    output = bytearray()
    while value >= 0x80:
        output.append((value & 0x7f) | 0x80)
        value >>= 7
    output.append(value)
    return bytes(output)


def _run_python_tool(
    adb: Path,
    tool: Path,
    arguments: list[str],
    reporter: Callable[[str], None],
) -> int:
    if not tool.is_file():
        raise RootChainError("root package is incomplete")
    environment = os.environ.copy()
    environment["OPENVEGA_ADB"] = str(adb)
    environment["PATH"] = str(adb.parent) + os.pathsep + environment.get("PATH", "")
    environment["PYTHONUNBUFFERED"] = "1"
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = subprocess.Popen(
        [sys.executable, str(tool), *arguments],
        cwd=tool.parent,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    assert process.stdout is not None
    for line in process.stdout:
        message = line.strip()
        if message:
            reporter(message)
    return process.wait()


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _connect(adb: Path, endpoint: str, timeout: int = 15) -> None:
    if ":" in endpoint:
        try:
            subprocess.run(
                [str(adb), "connect", endpoint],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as error:
            raise RootChainError("TCP VDA connection timed out") from error
    state = _adb(adb, endpoint, "get-state", timeout=timeout)
    if state.strip() != "device":
        raise RootChainError("VDA is not ready")


def _active_root_helper(adb: Path, endpoint: str) -> str:
    for path in ROOT_HELPER_PATHS:
        if not _hashes_match(adb, endpoint, {path: ROOT_HELPER_SHA256}):
            continue
        try:
            proof = _adb(adb, endpoint, "shell", path, "/usr/bin/id", timeout=8)
        except RootChainError:
            continue
        if _root_proof_succeeded(proof):
            return path
    return ""


def _root_proof_succeeded(output: str) -> bool:
    return (
        "uid=0" in output
        and "gid=0" in output
        and _exit_succeeded(output)
    )


def _exit_succeeded(output: str) -> bool:
    return re.search(r"^[A-Z][A-Z0-9_]*_EXIT=0$", output, re.MULTILINE) is not None


def _root_is_active(adb: Path, endpoint: str) -> bool:
    return bool(_active_root_helper(adb, endpoint))


def _ensure_runtime_root_helper(adb: Path, endpoint: str) -> None:
    active = _active_root_helper(adb, endpoint)
    if not active:
        raise RootChainError("a working UID-0 root-control session is required")
    if active == RUNTIME_ROOT_HELPER:
        return
    _adb(
        adb, endpoint, "shell", active, "/bin/sh", "-c",
        f"install -d -m 0755 /run/devmode && "
        f"install -m 0555 {active} {RUNTIME_ROOT_HELPER}",
    )
    if _active_root_helper(adb, endpoint) != RUNTIME_ROOT_HELPER:
        raise RootChainError("could not prepare the runtime root client")


def _persistence_is_installed(adb: Path, endpoint: str, root_helper_path: str) -> bool:
    if not root_helper_path:
        return False
    try:
        visible = {_persistence_path(path): digest for path, digest in PERSISTENCE_HASHES.items()}
        output = _adb(
            adb, endpoint, "shell", root_helper_path,
            "/usr/bin/sha256sum", *visible, timeout=8,
        )
    except RootChainError:
        return False
    observed: dict[str, str] = {}
    for line in output.splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+(.+)", line.strip())
        if match:
            path = match.group(2)
            if path.startswith(HOST_ROOT):
                path = path[len(HOST_ROOT):]
            observed[path] = match.group(1).lower()
    if observed != PERSISTENCE_HASHES or not _exit_succeeded(output):
        return False
    try:
        developer_status = _adb(
            adb, endpoint, "shell", root_helper_path,
            DEVELOPER_ACTION, "status", timeout=8,
        )
    except RootChainError:
        return False
    return (
        "developer_options=unlocked" in developer_status
        and _exit_succeeded(developer_status)
    )


def _custom_persistence_is_present(adb: Path, endpoint: str) -> bool:
    path = "/var/lib/servicergrd/env.conf"
    try:
        output = _adb(adb, endpoint, "shell", "sha256sum", path, timeout=8)
    except RootChainError:
        return False
    match = re.fullmatch(r"([0-9a-fA-F]{64})\s+(.+)", output.strip())
    return bool(
        match
        and match.group(2) == path
        and match.group(1).lower() != PERSISTENCE_HASHES[path]
    )


def _openvega_persistence_is_present(adb: Path, endpoint: str) -> bool:
    checks = " || ".join(f"test -e {path}" for path in PERSISTENCE_HASHES)
    try:
        output = _adb(
            adb,
            endpoint,
            "shell",
            f"if {checks}; then echo OPENVEGA_PRESENT; fi",
            timeout=8,
        )
    except RootChainError:
        return False
    return output.strip() == "OPENVEGA_PRESENT"


def _ota_status(adb: Path, endpoint: str, root_helper_path: str) -> str:
    if not _hashes_match(adb, endpoint, {OTA_POLICY: OTA_POLICY_SHA256}):
        return "not-found"
    try:
        output = _adb(
            adb, endpoint, "shell", root_helper_path, OTA_POLICY, "status", timeout=15,
        )
    except RootChainError:
        return "unknown"
    match = re.search(r"^ota_policy=(not-managed|blocked|pending)$", output, re.MULTILINE)
    return match.group(1) if match else "unknown"


def _hashes_match(
    adb: Path,
    endpoint: str,
    expected: dict[str, str],
) -> bool:
    try:
        output = _adb(adb, endpoint, "shell", "sha256sum", *expected, timeout=8)
    except RootChainError:
        return False
    actual: dict[str, str] = {}
    for line in output.splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+(.+)", line.strip())
        if match:
            actual[match.group(2)] = match.group(1).lower()
    return actual == expected


def _adb(adb: Path, endpoint: str, *arguments: str, timeout: int = 30) -> str:
    try:
        completed = subprocess.run(
            [str(adb), "-s", endpoint, *arguments],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise RootChainError("TCP VDA command timed out") from error
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()
        raise RootChainError(detail or "TCP VDA command failed")
    return completed.stdout
