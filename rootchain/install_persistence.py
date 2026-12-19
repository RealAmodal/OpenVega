#!/usr/bin/env python3
"""Install and verify OpenVega persistence without rebooting."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
PROVED = ROOT / "persistence/common"
RUNTIME = ROOT / "runtime"
ACTIONS = ROOT / "actions"
DEVICE_INSTALLER = ROOT / "persistence/install-persistence-device.sh"
BRAND_ACTION = "/var/lib/developer/openvega-brand.sh"
DEVELOPER_ACTION = "/var/lib/developer/openvega-developer-options.sh"
PROTECTION_ACTION = "/var/lib/developer/openvega-protection.sh"
NETWORK_ACTION = "/var/lib/developer/openvega-network.sh"
FILES = (
    (PROVED / "libopenvega-boot.so", "/tmp/openvega-install-boot.so"),
    (RUNTIME / "openvega-rootd", "/tmp/openvega-install-rootd"),
    (RUNTIME / "openvega-roothelper", "/tmp/openvega-install-roothelper"),
    (RUNTIME / "openvega-recoveryd", "/tmp/openvega-install-recoveryd"),
    (RUNTIME / "openvega-networkctl", "/tmp/openvega-install-networkctl"),
    (PROVED / "env.conf", "/tmp/openvega-install-env.conf"),
    (ACTIONS / "openvega-ota.sh", "/tmp/openvega-install-ota.sh"),
    (ACTIONS / "openvega-brand.sh", "/tmp/openvega-install-brand.sh"),
    (ACTIONS / "openvega-logo.png", "/tmp/openvega-install-logo.png"),
    (ACTIONS / "openvega-developer-options.sh", "/tmp/openvega-install-developer-options.sh"),
    (ACTIONS / "openvega-protection.sh", "/tmp/openvega-install-protection.sh"),
    (ACTIONS / "openvega-network.sh", "/tmp/openvega-install-network.sh"),
    (ACTIONS / "openvega-recovery-usb.sh", "/tmp/openvega-install-recovery-usb.sh"),
    (DEVICE_INSTALLER, "/tmp/openvega-install.sh"),
)
EXPECTED_HASHES = {
    "libopenvega-boot.so": "e015fd21e888a009dcc4e62ceae3b26d7f7a794177cbff8527c176859771ba63",
    "openvega-rootd": "93c1704999082837153373be673389684b3e4bf75aaaad2e0c4ff65fa7ece0b1",
    "openvega-roothelper": "e46992543e70170e640bc69bf99a634985fcb9c5af4c2bc19a5afe02bd8eb59c",
    "openvega-recoveryd": "5173a8e56eaed5fd600a0aa242d2f23616102f15df01d208591e00bc6351f529",
    "openvega-networkctl": "263cf5e9dc0f69777ea6ed3cdd7c73ea7d59c8cb305ff577cdbe92df48b34452",
    "env.conf": "81003233b858742bdf09e422794b4c0547c3d5fcacf31df8b7533398529ad809",
    "openvega-ota.sh": "b95154acdfd4efffa11f6e90664f1ecdd12c00ce9dd2361376549747baeb8948",
    "openvega-brand.sh": "b95649264073cc3ce50f94d96bac456b54e959805026cfe42a5787d658e112ba",
    "openvega-logo.png": "b86ba689f15d351a98c410337aa80d1ea23a8c0fc8c319588d2a4ff139cc1235",
    "openvega-developer-options.sh": "da6a2383cdec881039e2b00053f64b2a193a114145fa91bea4cf802db47be64d",
    "openvega-protection.sh": "614699ee39878f1a9b0e0adbe847c4354e6e7a29bfdc2c2e984025642c5b3422",
    "openvega-network.sh": "2a0908f08d03bf31b5ce61b85f6b0a04ee6b328f138c5d0785afb437efa49337",
    "openvega-recovery-usb.sh": "95eef354ed05aa1b531c5fdc15678445040c24659d787b41d63597ed949c4132",
}


def run(adb: str, endpoint: str, *args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [adb, "-s", endpoint, *args], stdin=subprocess.DEVNULL,
        capture_output=True, text=True,
        check=False, timeout=timeout,
    )


def require(result: subprocess.CompletedProcess[str], label: str) -> str:
    if result.returncode:
        raise RuntimeError(f"{label} failed: {result.stdout}{result.stderr}".strip())
    return result.stdout


def root_proof(adb: str, endpoint: str, client: str = "/run/devmode/openvega-roothelper") -> bool:
    result = run(adb, endpoint, "shell", client, "/usr/bin/id")
    output = result.stdout
    return result.returncode == 0 and "uid=0" in output and "gid=0" in output and "OPENVEGA_EXIT=0" in output


def usb_transport(adb: str, endpoint: str) -> bool:
    result = subprocess.run(
        [adb, "devices", "-l"], stdin=subprocess.DEVNULL,
        capture_output=True, text=True, check=False, timeout=15,
    )
    if result.returncode:
        return False
    for line in result.stdout.splitlines():
        fields = line.split()
        if fields and fields[0] == endpoint:
            return len(fields) > 1 and fields[1] == "device" and any(
                field.startswith("usb:") for field in fields[2:]
            )
    return False


def _result_detail(result: subprocess.CompletedProcess[str]) -> str:
    detail = (result.stdout + result.stderr).strip()
    return " ".join(detail.split()) or f"exit {result.returncode}"


def _root_run(adb: str, endpoint: str, helper: str, *command: str) -> subprocess.CompletedProcess[str]:
    """Run one command as root and return the exit code the root helper reports."""
    result = run(adb, endpoint, "shell", helper, *command)
    match = re.search(r"^OPENVEGA_EXIT=([0-9]+)$", result.stdout, re.MULTILINE)
    code = int(match.group(1)) if match else (result.returncode or 1)
    return subprocess.CompletedProcess(result.args, code, result.stdout, result.stderr)


def preflight(adb: str, endpoint: str) -> None:
    """Check every firmware-dependent installation step before persistent writes."""
    helper = "/run/devmode/openvega-roothelper"
    failures: list[str] = []
    warnings: list[str] = []
    platform = run(adb, endpoint, "shell", "cat", "/etc/platform-info").stdout
    direct = re.search(r'^PRODUCT_MODEL="?AFTCR001"?$', platform, re.MULTILINE) is not None

    def script_check(
        label: str,
        path: str,
        marker: str,
        *,
        unsupported_is_warning: bool = False,
    ) -> None:
        result = run(adb, endpoint, "shell", helper, "/bin/sh", path, "check")
        output = result.stdout + result.stderr
        for line in output.splitlines():
            if " warning=" in line:
                warnings.append(f"{label}: {line.split(' warning=', 1)[1]}")
        if result.returncode == 0 and marker in output:
            return
        detail = _result_detail(result)
        if unsupported_is_warning and result.returncode == 3:
            warnings.append(f"{label}: unsupported on this device")
        else:
            failures.append(f"{label}: {detail}")

    script_check(
        "Settings and Wi-Fi persistence patches",
        "/tmp/openvega-install-developer-options.sh",
        "OPENVEGA_SETTINGS_PREFLIGHT state=supported",
    )
    script_check(
        "home-screen logo",
        "/tmp/openvega-install-brand.sh",
        "OPENVEGA_LOGO_PREFLIGHT state=supported",
        unsupported_is_warning=True,
    )
    script_check(
        "OTA blocking",
        "/tmp/openvega-install-ota.sh",
        "OPENVEGA_OTA_PREFLIGHT state=supported",
    )
    script_check(
        "telemetry blocking",
        "/tmp/openvega-install-protection.sh",
        "OPENVEGA_TELEMETRY_PREFLIGHT state=supported",
    )
    script_check(
        "USB recovery",
        "/tmp/openvega-install-recovery-usb.sh",
        "OPENVEGA_USB_PREFLIGHT state=supported",
    )

    if direct:
        network = _root_run(adb, endpoint, helper, "/bin/chmod", "0555", "/tmp/openvega-install-networkctl")
        if network.returncode == 0:
            network = _root_run(adb, endpoint, helper, "/tmp/openvega-install-networkctl", "status")
    else:
        network = run(
            adb, endpoint, "shell", helper, "/bin/sh", "-c",
            "chmod 0555 /tmp/openvega-install-networkctl && "
            "/tmp/openvega-install-networkctl status",
        )
    if network.returncode or "net_intf_setting=" not in network.stdout:
        failures.append(f"Wi-Fi/Ethernet boot control: {_result_detail(network)}")

    recovery = run(
        adb, endpoint, "shell", helper,
        "/tmp/openvega-install-recoveryd", "--self-test",
    )
    if recovery.returncode:
        failures.append(f"backup root service: {_result_detail(recovery)}")

    if not direct:
        fos_flags = run(
            adb, endpoint, "shell", helper, "/usr/bin/idme", "print", "fos_flags",
        )
        value = fos_flags.stdout.strip()
        if fos_flags.returncode or not re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)", value):
            failures.append(f"Developer Mode recovery flag: {_result_detail(fos_flags)}")

    required_commands = {
        "setfattr": "/usr/bin/setfattr",
        "systemctl": "/bin/systemctl",
        "sha256sum": "/usr/bin/sha256sum",
        "install": "/usr/bin/install",
    }
    for command, path in required_commands.items():
        if direct:
            present = _root_run(adb, endpoint, helper, "/usr/bin/test", "-x", path)
        else:
            present = run(
                adb, endpoint, "shell", helper, "/bin/sh", "-c",
                f"command -v {command} >/dev/null",
            )
        if present.returncode:
            failures.append(f"required device command `{command}`: not found")

    env_path = "/proc/1/root/var/lib/servicergrd/env.conf"
    backup_path = f"{env_path}.openvega-backup"
    if direct:
        environment = _root_run(adb, endpoint, helper, "/usr/bin/test", "-e", env_path)
        if environment.returncode == 0:
            environment = _root_run(adb, endpoint, helper, "/usr/bin/sha256sum", env_path)
        else:
            environment = subprocess.CompletedProcess(environment.args, 0, "MISSING\n", "")
        if _root_run(adb, endpoint, helper, "/usr/bin/test", "-e", backup_path).returncode == 0:
            environment.stdout += "BACKUP_EXISTS\n"
    else:
        environment = run(
            adb, endpoint, "shell", helper, "/bin/sh", "-c",
            f"if test -e {env_path}; then sha256sum {env_path}; else echo MISSING; fi; "
            f"if test -e {backup_path}; then echo BACKUP_EXISTS; fi",
        )
    if environment.returncode:
        failures.append(f"existing root persistence: {_result_detail(environment)}")
    else:
        match = re.search(r"^([0-9a-fA-F]{64})\s+", environment.stdout, re.MULTILINE)
        current_hash = match.group(1).lower() if match else ""
        expected_hash = EXPECTED_HASHES["env.conf"]
        backup_exists = "BACKUP_EXISTS" in environment.stdout
        if current_hash and current_hash != expected_hash:
            if backup_exists:
                failures.append(
                    "existing root persistence: backup path is already occupied"
                )
            else:
                warnings.append(
                    "an existing custom root configuration will be backed up and replaced"
                )

    for warning in warnings:
        print(f"Preflight warning: {warning}")
    if failures:
        for failure in failures:
            print(f"Preflight failed: {failure}")
        raise RuntimeError(
            f"compatibility preflight found {len(failures)} problem(s); "
            "no persistent files were changed"
        )
    print("Compatibility preflight passed.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", required=True,
                        help="developer shell endpoint with active root control")
    parser.add_argument("--expected-boot",
                        help="refuse installation if the active boot changed")
    parser.add_argument("--evidence-dir", type=Path,
                        help="write the same-boot installation receipt here")
    parser.add_argument("--recovery-key", type=Path,
                        help="32-byte network recovery key encoded as 64 hex characters")
    parser.add_argument("--recovery-salt", type=Path,
                        help="16-byte password salt encoded as 32 hex characters")
    args = parser.parse_args()
    if bool(args.recovery_key) != bool(args.recovery_salt):
        raise RuntimeError("recovery key and salt must be supplied together")
    recovery_mode = "open"
    dynamic_files: list[tuple[Path, str]] = []
    if args.recovery_key and args.recovery_salt:
        key_text = args.recovery_key.read_text(encoding="ascii").strip()
        salt_text = args.recovery_salt.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[0-9a-fA-F]{64}", key_text):
            raise RuntimeError("invalid recovery key")
        if not re.fullmatch(r"[0-9a-fA-F]{32}", salt_text):
            raise RuntimeError("invalid recovery salt")
        recovery_mode = "password"
        dynamic_files.extend((
            (args.recovery_key, "/tmp/openvega-install-recovery.key"),
            (args.recovery_salt, "/tmp/openvega-install-recovery.salt"),
        ))
    adb = os.environ.get("OPENVEGA_ADB", "").strip() or shutil.which("adb")
    if adb is None:
        raise RuntimeError("adb was not found")
    endpoint = args.endpoint
    for local, _remote in FILES[:-1]:
        digest = hashlib.sha256(local.read_bytes()).hexdigest()
        if digest != EXPECTED_HASHES[local.name]:
            raise RuntimeError(f"persistence file changed: {local.name}")
    if not root_proof(adb, endpoint):
        raise RuntimeError("a working UID-0 root-control session is required")
    old_boot = require(
        run(adb, endpoint, "shell", "cat", "/proc/sys/kernel/random/boot_id"),
        "read boot ID",
    ).strip()
    if args.expected_boot and old_boot != args.expected_boot:
        raise RuntimeError("the active boot changed; refusing persistence installation")
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="ascii", prefix="openvega-recovery-", suffix=".mode",
        delete=False,
    ) as stream:
        stream.write(recovery_mode + "\n")
        mode_file = Path(stream.name)
    try:
        transfers = (
            *FILES[:-1],
            *dynamic_files,
            (mode_file, "/tmp/openvega-install-recovery.mode"),
            FILES[-1],
        )
        for local, remote in transfers:
            require(run(adb, endpoint, "push", str(local), remote), f"push {local.name}")
    finally:
        mode_file.unlink(missing_ok=True)
    preflight(adb, endpoint)
    require(run(adb, endpoint, "shell", "chmod", "0555", FILES[-1][1]), "chmod installer")
    installed = require(run(
        adb, endpoint, "shell", "/run/devmode/openvega-roothelper", "/bin/sh", FILES[-1][1],
    ), "install persistence")
    if "OPENVEGA_PERSISTENCE_INSTALLED" not in installed:
        raise RuntimeError("installer returned without its success marker")
    final_boot = require(
        run(adb, endpoint, "shell", "cat", "/proc/sys/kernel/random/boot_id"),
        "re-read boot ID",
    ).strip()
    if final_boot != old_boot:
        raise RuntimeError("boot changed during installation; stopping")
    if not root_proof(adb, endpoint):
        raise RuntimeError("same-boot root control disappeared after installation")
    developer = run(
        adb, endpoint, "shell", "/run/devmode/openvega-roothelper",
        DEVELOPER_ACTION, "install",
    )
    if developer.returncode not in (0, 3):
        raise RuntimeError(
            f"Developer Options patch failed: {developer.stdout}{developer.stderr}".strip()
        )
    if developer.returncode == 0:
        developer_status = require(
            run(
                adb, endpoint, "shell", "/run/devmode/openvega-roothelper",
                DEVELOPER_ACTION, "status",
            ),
            "verify Developer Options patch",
        )
        if "developer_options=unlocked" not in developer_status:
            raise RuntimeError("Developer Options patch did not verify as unlocked")
        developer_state = "installed"
    else:
        developer_state = "unsupported"
    network = require(
        run(
            adb, endpoint, "shell", "/run/devmode/openvega-roothelper",
            NETWORK_ACTION, "install",
        ),
        "install boot network protection",
    )
    if "network_boot_policy=protected" not in network:
        raise RuntimeError("boot network protection did not verify")
    network_state = "protected"
    protection = require(
        run(
            adb, endpoint, "shell", "/run/devmode/openvega-roothelper",
            PROTECTION_ACTION, "protected",
        ),
        "enable built-in telemetry and remote-management protection",
    )
    if "protection_mode=protected" not in protection:
        raise RuntimeError("built-in service protection did not verify")
    brand_status = require(
        run(adb, endpoint, "shell", "/run/devmode/openvega-roothelper", BRAND_ACTION, "status"),
        "read OpenVega home-logo state",
    )
    if "state=installed" in brand_status:
        home_logo_state = "installed"
    else:
        branded_result = run(
            adb, endpoint, "shell", "/run/devmode/openvega-roothelper", BRAND_ACTION, "apply",
        )
        if branded_result.returncode not in (0, 3):
            raise RuntimeError(
                f"install OpenVega home logo failed: {branded_result.stdout}{branded_result.stderr}".strip()
            )
        if branded_result.returncode == 0:
            if "OPENVEGA_LOGO_INSTALLED" not in branded_result.stdout:
                raise RuntimeError("home-logo installation returned without its success marker")
            brand_status = require(
                run(adb, endpoint, "shell", "/run/devmode/openvega-roothelper", BRAND_ACTION, "status"),
                "verify OpenVega home logo",
            )
            if "state=installed" not in brand_status:
                raise RuntimeError("home-logo installation did not verify")
            home_logo_state = "installed"
        else:
            home_logo_state = "unsupported"
    receipt = {
        "schema": "openvega-persistence-install-v1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "endpoint": endpoint,
        "boot_id": old_boot,
        "payload_installed": True,
        "payload_hashes_verified_on_device": True,
        "same_boot_root_verified": True,
        "home_logo": home_logo_state,
        "developer_options_patch": developer_state,
        "network_boot_policy": network_state,
        "built_in_service_protection": "protected",
        "recovery_usb": "activates-next-boot",
        "recovery_network_auth": recovery_mode,
        "automatic_reboot": False,
        "activation": "prepared-for-next-user-initiated-normal-boot",
    }
    evidence_dir = args.evidence_dir or (ROOT / "runs")
    evidence_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = evidence_dir / "persistence-installed.json"
    receipt_path.write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )
    complete_path = ROOT / "COMPLETE.json"
    complete_path.write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )
    print("Root installed and verified.")
    print("No reboot was requested. Any future reboot is manual only.")
    print(f"Receipt: {receipt_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
