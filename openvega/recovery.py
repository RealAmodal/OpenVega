from __future__ import annotations

import ctypes
from ctypes import wintypes
import getpass
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import time


PORT = 58585
DISCOVERY = b"OPENVEGA_DISCOVER\n"


def _line(sock: socket.socket) -> bytes:
    data = bytearray()
    while len(data) < 4096:
        value = sock.recv(1)
        if not value:
            break
        data += value
        if value == b"\n":
            break
    return bytes(data)


class NetworkRecovery:
    def __init__(self, host: str, port: int, key_id: str, salt: str):
        self.host = host
        self.port = port
        self.key_id = key_id
        self.salt = salt
        self.key: bytes | None = None

    @property
    def label(self) -> str:
        state = "password" if self.key_id != "open" else "open"
        return f"LAN {self.host}:{self.port} ({state})"

    def _authenticate(self, connection: socket.socket) -> None:
        first = _line(connection).decode("ascii", "replace").strip()
        if first == "OPENVEGA_READY" and self.key_id == "open":
            return
        if not first.startswith("OPENVEGA_AUTH "):
            raise RuntimeError("unexpected recovery handshake")
        fields = first.split()
        if len(fields) == 4:
            _, nonce_text, challenge_key_id, challenge_salt = fields
            if self.key_id and self.key_id != challenge_key_id:
                raise RuntimeError("recovery identity changed")
            self.key_id = challenge_key_id
            self.salt = challenge_salt
        elif len(fields) == 2:
            _, nonce_text = fields
        else:
            raise RuntimeError("invalid recovery handshake")
        if self.key is None:
            if self.salt == "-":
                raise RuntimeError("this recovery channel requires its original key file")
            password = os.environ.pop("OPENVEGA_RECOVERY_PASSWORD", "")
            if not password:
                password = getpass.getpass("Network root password: ")
            self.key = hashlib.scrypt(
                password.encode("utf-8"), salt=bytes.fromhex(self.salt),
                n=1 << 14, r=8, p=1, dklen=32,
            )
            observed = hashlib.sha256(self.key).hexdigest()[:16]
            if not hmac.compare_digest(observed, self.key_id):
                self.key = None
                raise RuntimeError("incorrect network root password")
        nonce = bytes.fromhex(nonce_text)
        response = hmac.new(self.key, nonce, hashlib.sha256).hexdigest()
        connection.sendall(f"AUTH {response}\n".encode("ascii"))
        if _line(connection) != b"OPENVEGA_AUTH_OK\n":
            raise RuntimeError("network recovery authentication failed")

    def request(self, command: str) -> str:
        with socket.create_connection((self.host, self.port), timeout=5) as connection:
            connection.settimeout(10)
            self._authenticate(connection)
            connection.sendall(command.encode("utf-8") + b"\n")
            output = bytearray()
            while True:
                block = connection.recv(4096)
                if not block:
                    break
                output += block
            return output.decode("utf-8", "replace")


class WindowsSerialRecovery:
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    OPEN_EXISTING = 3
    INVALID_HANDLE = ctypes.c_void_p(-1).value
    PURGE_RXCLEAR = 0x0008
    PURGE_TXCLEAR = 0x0004

    class Timeouts(ctypes.Structure):
        _fields_ = [
            ("ReadIntervalTimeout", wintypes.DWORD),
            ("ReadTotalTimeoutMultiplier", wintypes.DWORD),
            ("ReadTotalTimeoutConstant", wintypes.DWORD),
            ("WriteTotalTimeoutMultiplier", wintypes.DWORD),
            ("WriteTotalTimeoutConstant", wintypes.DWORD),
        ]

    def __init__(self, port: str):
        self.port = port

    @property
    def label(self) -> str:
        return f"USB {self.port}"

    def _open(self):
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.restype = wintypes.HANDLE
        handle = kernel32.CreateFileW(
            rf"\\.\{self.port}",
            self.GENERIC_READ | self.GENERIC_WRITE,
            0, None, self.OPEN_EXISTING, 0, None,
        )
        if handle == self.INVALID_HANDLE:
            raise OSError(ctypes.get_last_error(), f"could not open {self.port}")
        timeouts = self.Timeouts(0xFFFFFFFF, 0, 100, 0, 2000)
        if not kernel32.SetCommTimeouts(handle, ctypes.byref(timeouts)):
            kernel32.CloseHandle(handle)
            raise OSError(ctypes.get_last_error(), "could not configure recovery port")
        kernel32.PurgeComm(handle, self.PURGE_RXCLEAR | self.PURGE_TXCLEAR)
        return kernel32, handle

    def request(self, command: str) -> str:
        kernel32, handle = self._open()
        try:
            payload = command.encode("utf-8") + b"\n"
            written = wintypes.DWORD()
            if not kernel32.WriteFile(
                handle, payload, len(payload), ctypes.byref(written), None
            ) or written.value != len(payload):
                raise OSError(ctypes.get_last_error(), "USB recovery write failed")
            output = bytearray()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                buffer = ctypes.create_string_buffer(4096)
                received = wintypes.DWORD()
                if not kernel32.ReadFile(
                    handle, buffer, len(buffer), ctypes.byref(received), None
                ):
                    raise OSError(ctypes.get_last_error(), "USB recovery read failed")
                if received.value:
                    output += buffer.raw[: received.value]
                    text = output.decode("utf-8", "replace")
                    if command == "PING" and "\n" in text:
                        break
                    if "\nOPENVEGA_EXIT=" in text or "\nOPENVEGA_SIGNAL=" in text:
                        break
                else:
                    time.sleep(0.02)
            return output.decode("utf-8", "replace")
        finally:
            kernel32.CloseHandle(handle)


def discover_network(seconds: float = 1.5) -> list[NetworkRecovery]:
    found: dict[tuple[str, int], NetworkRecovery] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        probe.bind(("", 0))
        probe.settimeout(0.15)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            probe.sendto(DISCOVERY, ("255.255.255.255", PORT))
            until = min(deadline, time.monotonic() + 0.15)
            while time.monotonic() < until:
                try:
                    response, peer = probe.recvfrom(256)
                except TimeoutError:
                    break
                fields = response.decode("ascii", "replace").strip().split()
                if len(fields) != 4 or fields[0] != "OPENVEGA_RECOVERY":
                    continue
                try:
                    port = int(fields[2])
                except ValueError:
                    continue
                if not 1 <= port <= 65535:
                    continue
                found[(peer[0], port)] = NetworkRecovery(
                    peer[0], port, fields[1], fields[3]
                )
    return list(found.values())


def _windows_com_ports() -> list[str]:
    script = (
        "$p=@(Get-CimInstance Win32_SerialPort | "
        "Where-Object {$_.PNPDeviceID -match 'VID_1949.PID_2138'} | "
        "Select-Object -ExpandProperty DeviceID);"
        "$p | ConvertTo-Json -Compress"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", script],
        stdin=subprocess.DEVNULL, capture_output=True, text=True,
        check=False, timeout=15,
    )
    if result.returncode or not result.stdout.strip():
        return []
    value = json.loads(result.stdout)
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value] if isinstance(value, list) else []


def discover_usb() -> list[WindowsSerialRecovery]:
    if os.name != "nt":
        return []
    found = []
    for port in _windows_com_ports():
        endpoint = WindowsSerialRecovery(port)
        try:
            if endpoint.request("PING").startswith("PONG uid=0"):
                found.append(endpoint)
        except (OSError, RuntimeError):
            continue
    return found


def main(endpoints=None) -> int:
    print("OpenVega recovery\n")
    print("Searching USB and local network...")
    endpoints = list(endpoints) if endpoints is not None else [*discover_usb(), *discover_network()]
    if not endpoints:
        address = input("No channel discovered. Device IP (blank to exit): ").strip()
        if not address:
            return 2
        endpoint = NetworkRecovery(address, PORT, "", "")
    else:
        for index, endpoint in enumerate(endpoints, 1):
            print(f"[{index}] {endpoint.label}")
        print("[I] Enter device IP")
        choice = input("\nSelect: ").strip().lower()
        if choice == "i":
            address = input("Device IP: ").strip()
            if not address:
                return 2
            endpoint = NetworkRecovery(address, PORT, "", "")
        else:
            try:
                endpoint = endpoints[int(choice) - 1]
            except (ValueError, IndexError):
                print("Invalid selection.")
                return 2
    print("Enter root commands. Type exit to close.\n")
    while True:
        try:
            command = input("root# ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if command.lower() in {"exit", "quit"}:
            return 0
        if not command:
            continue
        try:
            output = endpoint.request("EXEC " + command)
        except (OSError, RuntimeError) as error:
            print(f"Recovery command failed: {error}")
            continue
        lines = [
            line for line in output.splitlines()
            if not line.startswith(("OPENVEGA_EXIT=", "OPENVEGA_SIGNAL="))
        ]
        if lines:
            print("\n".join(lines))


if __name__ == "__main__":
    raise SystemExit(main())
