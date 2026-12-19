from __future__ import annotations

import argparse
import atexit
import getpass
import hashlib
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from typing import Callable
import urllib.error
import urllib.request
import zipfile

from .builds import UnsupportedBuild
from .rootchain import (
    RUNTIME_ROOT_HELPER,
    RootChainError,
    check_firmware_slots,
    ensure_home_logo,
    find_adb,
    probe_device,
    probe_device_details,
    protection_mode,
    run_root_chain,
    set_protection_mode,
    set_ota_policy,
)


DEFAULT_PORT = 5555
ADB_URL = "https://dl.google.com/android/repository/platform-tools_r37.0.3-win.zip"
ADB_ZIP_SHA256 = "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d"
ADB_FILES = (
    "adb.exe",
    "AdbWinApi.dll",
    "AdbWinUsbApi.dll",
    "NOTICE.txt",
    "source.properties",
)


def _extract_portable_adb(archive: Path, destination: Path, expected_hash: str) -> Path:
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != expected_hash:
        raise RuntimeError("Google Platform Tools download did not match the expected SHA-256")
    staging = destination.with_name(f"{destination.name}.new.{os.getpid()}")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive) as package:
            members = set(package.namelist())
            for name in ADB_FILES:
                member = f"platform-tools/{name}"
                if member not in members:
                    raise RuntimeError(f"Google Platform Tools archive is missing {name}")
                with package.open(member) as source, (staging / name).open("wb") as target:
                    shutil.copyfileobj(source, target)
        if destination.exists():
            shutil.rmtree(destination)
        staging.replace(destination)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    return destination / "adb.exe"


def install_portable_adb() -> Path:
    root = Path(__file__).resolve().parent.parent
    destination = root / ".runtime" / "platform-tools"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix="openvega-platform-tools-", suffix=".zip", delete=False) as stream:
        archive = Path(stream.name)
    try:
        print("Accept Firewall if not using ADB over USB")
        with urllib.request.urlopen(ADB_URL, timeout=60) as response, archive.open("wb") as target:
            shutil.copyfileobj(response, target)
        adb = _extract_portable_adb(archive, destination, ADB_ZIP_SHA256)
    finally:
        archive.unlink(missing_ok=True)
    return adb


def ensure_adb(prompt: Callable[[str], str] = input) -> Path:
    try:
        return find_adb()
    except RootChainError:
        if os.name != "nt":
            raise
    question = "Download ADB from Google?"
    if not confirm(question, prompt):
        raise RootChainError("Google Platform Tools was not installed")
    try:
        return install_portable_adb()
    except (OSError, RuntimeError, urllib.error.URLError, zipfile.BadZipFile) as error:
        raise RootChainError(f"Platform Tools setup failed: {error}") from error


def _portable_adb(adb: Path) -> bool:
    root = Path(__file__).resolve().parent.parent
    try:
        adb.resolve().relative_to((root / ".runtime" / "platform-tools").resolve())
    except ValueError:
        return False
    return True


def _adb_server_running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 5037), timeout=0.2):
            return True
    except OSError:
        return False


def _stop_adb_server(adb: Path) -> None:
    subprocess.run(
        [str(adb), "kill-server"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        timeout=5,
    )


def adb_devices(adb: Path) -> list[str]:
    completed = subprocess.run(
        [str(adb), "devices"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if completed.returncode:
        return []
    devices: list[str] = []
    for line in completed.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 2 and fields[1] == "device":
            devices.append(fields[0])
    return devices


def normalize_endpoint(value: str) -> str:
    endpoint = value.strip()
    if not endpoint or any(character.isspace() for character in endpoint):
        raise ValueError("enter a VDA device, IP address, or IP:port")
    if ":" not in endpoint and re.fullmatch(r"[0-9A-Za-z.-]+", endpoint):
        if re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}", endpoint):
            endpoint = f"{endpoint}:{DEFAULT_PORT}"
    if ":" in endpoint:
        host, separator, port_text = endpoint.rpartition(":")
        if not separator or not host or not port_text.isdigit():
            raise ValueError("network VDA address must be IP:port")
        port = int(port_text)
        if not 1 <= port <= 65535:
            raise ValueError("VDA port must be between 1 and 65535")
    return endpoint


def device_name(adb: Path, endpoint: str) -> str:
    try:
        completed = subprocess.run(
            [str(adb), "-s", endpoint, "shell", "hostname"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return endpoint
    name = completed.stdout.strip().splitlines()[0] if completed.stdout.strip() else ""
    return name if completed.returncode == 0 and name and name.isprintable() else endpoint


def select_endpoint(adb: Path, prompt: Callable[[str], str] = input) -> str | None:
    while True:
        devices = adb_devices(adb)
        print("\nVDA devices")
        if devices:
            for index, endpoint in enumerate(devices, start=1):
                print(f"  [{index}] {device_name(adb, endpoint)}  ({endpoint})")
        else:
            print("  None connected")
        print("\n  [C] Connect by IP address")
        print("  [R] Refresh")
        print("  [Q] Exit")
        default = "1" if len(devices) == 1 else ""
        choice = prompt(f"\nSelect{f' [{default}]' if default else ''}: ").strip().lower()
        if not choice and default:
            choice = default
        if choice == "q":
            return None
        if choice == "r":
            continue
        if choice == "c":
            try:
                return normalize_endpoint(prompt("Fire TV Stick IP address or IP:port: "))
            except ValueError as error:
                print(f"\n{error}")
                continue
        if choice.isdigit() and 1 <= int(choice) <= len(devices):
            return devices[int(choice) - 1]
        print("\nThat selection is not available.")


def confirm(message: str, prompt: Callable[[str], str] = input) -> bool:
    try:
        answer = prompt(f"{message} [Y/N]: ")
    except EOFError:
        return False
    return answer.strip().lower() in {"y", "yes"}


def run_root_shell(adb: Path, endpoint: str, root_helper_path: str) -> int:
    return subprocess.run(
        [str(adb), "-s", endpoint, "shell", root_helper_path, "/bin/sh"],
        check=False,
    ).returncode


def print_state(endpoint: str, state) -> None:
    ota_labels = {
        "blocked": "Blocked",
        "pending": "Pending confirmation",
        "not-managed": "Not managed",
        "not-found": "Not found",
        "unknown": "Unknown",
        "unavailable": "Unavailable",
    }
    if state.root_active and state.persistence_installed:
        root_access = "Installed"
    elif state.persistence_changed:
        root_access = "Damaged or incomplete"
    elif state.custom_persistence_detected:
        root_access = "Other installation found"
    elif state.root_active:
        root_access = "Temporary"
    else:
        root_access = "Not found"
    transport = "TCP" if ":" in endpoint else "USB"
    print(f"\nDevice         : {state.model_name}")
    print(f"Model          : {state.model_id}")
    print(f"VDA connection : Connected ({transport})")
    print(f"Firmware       : {state.profile.release}")
    print(f"Compatibility  : {state.compatibility.title()}")
    print(f"Root access    : {root_access}")
    print(f"OTA updates    : {ota_labels.get(state.ota_policy, state.ota_policy)}")


def _storage(kib: int) -> str:
    return "unknown" if not kib else f"{kib / 1024 / 1024:.1f} GiB"


def show_device_information(endpoint: str, state) -> None:
    details = probe_device_details(endpoint)
    transport = "TCP" if ":" in endpoint else "USB"
    print("\nDevice information")
    print(f"Product            : {state.model_name}")
    print(f"Model number       : {state.model_id}")
    print(f"Firmware           : {state.profile.release}")
    print(f"Software version   : {state.profile.version_number}")
    print(f"Build fingerprint  : {state.profile.fingerprint}")
    print(f"Compatibility      : {state.compatibility.title()}")
    print(f"Settings app       : {details.settings_version}")
    print(f"Home app           : {details.home_version}")
    print(f"Storage            : {_storage(details.storage_free_kib)} free of {_storage(details.storage_total_kib)}")
    print(f"VDA transport      : {transport}")
    print(f"VDA device         : {endpoint}")
    print(f"Hostname           : {details.hostname}")
    print(f"Active slot        : {details.active_slot.upper()}")
    print(f"Kernel             : {details.kernel}")


def show_firmware_slots(slots) -> None:
    labels: dict[str, list[str]] = {"a": [], "b": []}
    if slots.active_slot in labels:
        labels[slots.active_slot].append("current")
    if slots.selected_slot in labels and slots.selected_slot != slots.active_slot:
        labels[slots.selected_slot].append("next boot")

    def line(slot: str, build: str, status: str) -> str:
        value = build if build != "unknown" else status
        suffix = f" ({', '.join(labels[slot])})" if labels[slot] else ""
        return f"  Slot {slot.upper()}: {value}{suffix}"

    print("\nFirmware slots")
    print(line("a", slots.slot_a_build, slots.slot_a_status))
    print(line("b", slots.slot_b_build, slots.slot_b_status))
    ota_states = {
        slots.ota_cache_state,
        slots.ota_package_state,
    }
    if slots.swupdate_state == "active":
        print("  OTA installer: ACTIVE")
    elif "present" in ota_states:
        print("  OTA staging: Data found")
    elif ota_states <= {"absent", "empty"}:
        print("  OTA staging: None found")
    else:
        print("  OTA staging: Could not fully inspect")
    if slots.warning:
        print(f"  WARNING: {slots.warning}")
    else:
        print("  Reboot safety: No blocked or unknown firmware found")


def check_and_show_firmware_slots(endpoint: str):
    print("\nChecking firmware slots...")
    try:
        slots = check_firmware_slots(endpoint)
    except (OSError, RootChainError, subprocess.TimeoutExpired) as error:
        print(f"Could not read firmware slots: {error}")
        return None
    show_firmware_slots(slots)
    return slots


def telemetry_settings_menu(
    endpoint: str,
    prompt: Callable[[str], str] = input,
) -> None:
    labels = {
        "protected": "Reasonable",
        "lockdown": "Strict",
        "off": "No telemetry blocking",
    }
    while True:
        current = protection_mode(endpoint)
        print("\nTelemetry blocking")
        print(f"Current: {labels.get(current, 'Unavailable')}")
        print("\n[1] Reasonable (blocks Arcus, Minerva and known telemetry)")
        print("[2] Strict (may interfere with some stock apps or features)")
        print("[3] No telemetry blocking (Not Recommended)")
        print("[B] Back")
        try:
            choice = prompt("\nSelect: ").strip().lower()
        except EOFError:
            return
        if choice in {"b", ""}:
            return
        target = {"1": "protected", "2": "lockdown", "3": "off"}.get(choice)
        if target is None:
            print("That selection is not available.")
            continue
        if target == current:
            print(f"{labels[target]} is already selected.")
            continue
        if target == "lockdown":
            print("Strict may interfere with some stock apps or features.")
        elif target == "off":
            print("Not recommended: known telemetry and remote configs will be restored.")
        if not confirm(f"Use {labels[target]}?", prompt):
            continue
        try:
            set_protection_mode(
                endpoint,
                False if target == "off" else target,
                lambda message: print(f"  {message}"),
            )
            print(f"Telemetry blocking: {labels[target]}")
        except (OSError, RootChainError, ValueError, subprocess.TimeoutExpired) as error:
            print(f"Could not change telemetry blocking: {error}")


def update_settings_menu(
    endpoint: str,
    prompt: Callable[[str], str] = input,
):
    while True:
        state = probe_device(endpoint)
        blocked = state.ota_policy == "blocked"
        print("\nUpdate settings")
        print(f"OTA updates: {'Blocked' if blocked else 'Not blocked'}")
        print("\n[1] Check firmware slots")
        print("[2] Allow OTA updates" if blocked else "[2] Block OTA updates")
        print("[B] Back")
        try:
            choice = prompt("\nSelect: ").strip().lower()
        except EOFError:
            return state
        if choice in {"b", ""}:
            return state
        if choice == "1":
            check_and_show_firmware_slots(endpoint)
            continue
        if choice != "2":
            print("That selection is not available.")
            continue
        if blocked:
            print(
                "WARNING: Allowing OTA updates can install 534N, remove root, "
                "and patch this root method."
            )
            if not confirm("Allow OTA updates anyway?", prompt):
                continue
        else:
            check_and_show_firmware_slots(endpoint)
            if not confirm("Block OTA updates?", prompt):
                continue
        try:
            set_ota_policy(
                endpoint, not blocked, lambda message: print(f"  {message}")
            )
        except (OSError, RootChainError, subprocess.TimeoutExpired) as error:
            print(f"Could not change OTA update settings: {error}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Root-only OpenVega installer")
    parser.add_argument("--endpoint", help="existing VDA device or IP:port")
    parser.add_argument("--yes", action="store_true", help="confirm installation")
    parser.add_argument("--allow-unverified", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        adb = ensure_adb()
    except RootChainError as error:
        print(f"ADB setup stopped: {error}")
        return 2
    if _portable_adb(adb) and not _adb_server_running():
        atexit.register(_stop_adb_server, adb)

    try:
        endpoint = normalize_endpoint(args.endpoint) if args.endpoint else select_endpoint(adb)
    except ValueError as error:
        print(f"Error: {error}")
        return 2
    if endpoint is None:
        return 0

    try:
        state = probe_device(endpoint)
    except (OSError, RootChainError, UnsupportedBuild, subprocess.TimeoutExpired) as error:
        print(f"\nOpenVega cannot use this device: {error}")
        return 3
    print_state(endpoint, state)
    if state.compatibility == "unverified" and not args.allow_unverified:
        print("\nWARNING: OpenVega has not verified this device and firmware combination.")
        for note in state.compatibility_notes:
            print(f"  - {note}")
        print(f"  - VERSION_NUMBER: {state.profile.version_number}")
        if state.model_id == "AFTCR001":
            print('  Note: Not enabling "Developer Mode survives factory reset" on this device (it may break USB peripherals).')
        print("Continuing may fail, and incompatible persistence could prevent normal startup.")
        if not sys.stdin.isatty() or not confirm("Try this unverified device anyway?"):
            return 0
    if state.root_active:
        check_and_show_firmware_slots(endpoint)

    def install() -> tuple[object, int]:
        print()
        recovery_password = ""
        if sys.stdin.isatty() and not args.yes:
            recovery_password = getpass.getpass(
                "Network recovery password (leave blank for none): "
            )
            if recovery_password:
                confirmation = getpass.getpass("Confirm network recovery password: ")
                if confirmation != recovery_password:
                    print("\nPasswords did not match.")
                    return state, 4
        try:
            result = run_root_chain(
                endpoint,
                lambda message: print(f"  {message}"),
                recovery_password=recovery_password,
            )
        except (OSError, RootChainError, subprocess.TimeoutExpired) as error:
            print(f"\nInstallation failed: {error}")
            return state, 4
        if result:
            print("\nInstallation failed.")
            return state, result
        try:
            installed = probe_device(endpoint)
        except (OSError, RootChainError, UnsupportedBuild, subprocess.TimeoutExpired) as error:
            print(f"\nInstallation finished, but verification failed: {error}")
            return state, 4
        if not installed.root_active or not installed.persistence_installed:
            print_state(endpoint, installed)
            print("\nVerification did not confirm the root installation.")
            return installed, 4
        if installed.ota_policy != "blocked":
            print("\nBlocking OTA updates...")
            check_and_show_firmware_slots(endpoint)
            try:
                set_ota_policy(
                    endpoint, True, lambda message: print(f"  {message}")
                )
                installed = probe_device(endpoint)
            except (OSError, RootChainError, subprocess.TimeoutExpired) as error:
                print(f"\nRoot installed, but OTA blocking failed: {error}")
                return installed, 4
        print_state(endpoint, installed)
        check_and_show_firmware_slots(endpoint)
        print("\nRoot installed successfully. No reboot was performed.")
        return installed, 0

    if args.yes and not state.persistence_installed:
        state, result = install()
        if result:
            return result
    elif state.persistence_installed:
        print("\nOpenVega is already installed.")
        try:
            ensure_home_logo(endpoint)
        except (OSError, RootChainError, subprocess.TimeoutExpired) as error:
            print(f"Could not apply the OpenVega home logo: {error}")

    if not sys.stdin.isatty():
        return 0
    while True:
        if not state.persistence_installed:
            action = "Repair root" if state.persistence_changed else "Install root"
            print(f"\n[I] {action}")
        if state.root_active:
            print("[S] Open root shell")
            if state.persistence_installed:
                print("[T] Telemetry blocking")
                print("[U] Update settings")
        print("[D] Device information")
        print("[Q] Exit")
        choice = input("\nSelect: ").strip().lower()
        if choice == "i" and not state.persistence_installed:
            if state.persistence_changed:
                message = "Repair and re-verify root?"
            elif state.custom_persistence_detected:
                message = (
                    "Another root installation was found. OpenVega will back up "
                    "its configuration before installing. Continue?"
                )
            else:
                message = "Install root on this device?"
            if confirm(message):
                state, result = install()
        elif choice == "s" and state.root_active:
            run_root_shell(adb, endpoint, state.root_helper_path or RUNTIME_ROOT_HELPER)
        elif choice == "t" and state.root_active and state.persistence_installed:
            telemetry_settings_menu(endpoint)
        elif choice == "u" and state.root_active and state.persistence_installed:
            state = update_settings_menu(endpoint)
        elif choice == "d":
            try:
                show_device_information(endpoint, state)
            except (OSError, RootChainError, subprocess.TimeoutExpired) as error:
                print(f"Could not read device information: {error}")
        elif choice in {"q", ""}:
            return 0
        else:
            print("That selection is not available.")


if __name__ == "__main__":
    raise SystemExit(main())
