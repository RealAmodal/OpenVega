"""Run as administrator on macOS: opens one Ethernet adapter for whole frames, hands it to OpenVega, and gives the adapter back to macOS when OpenVega is done with it.

mac-frames.py DOOR KEY ADAPTER. Uses nothing but Python's own parts, and touches nothing but this adapter."""
import array
import fcntl
import os
import re
import socket
import struct
import subprocess
import sys

BIOCSBLEN, BIOCSETIF, BIOCIMMEDIATE, BIOCSHDRCMPLT, BIOCSSEESENT, BIOCPROMISC = 0xC0044266, 0x8020426C, 0x80044270, 0x80044275, 0x80044277, 0x20004269


def run(*command):
    subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def leads_out(adapter):
    routes = subprocess.run(["/usr/sbin/netstat", "-rn", "-f", "inet"], capture_output=True, text=True).stdout
    return adapter in re.findall(r"^default\s+\S+\s+\S+\s+(\S+)", routes, re.M)


def open_frames(adapter):
    for n in range(256):
        try:
            file = os.open(f"/dev/bpf{n}", os.O_RDWR)
            break
        except OSError as why:
            if why.errno == 2:  # there are no more
                raise
    number = lambda value: struct.pack("I", value)
    fcntl.ioctl(file, BIOCSBLEN, number(1 << 17))
    fcntl.ioctl(file, BIOCSETIF, struct.pack("16s16x", adapter.encode()))
    fcntl.ioctl(file, BIOCIMMEDIATE, number(1))  # each frame at once
    fcntl.ioctl(file, BIOCSHDRCMPLT, number(1))  # the sender's address stays as it is written
    fcntl.ioctl(file, BIOCSSEESENT, number(0))  # not our own
    fcntl.ioctl(file, BIOCPROMISC)  # also what is sent to the address we made up
    return file


def main(door, key, adapter):
    link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    link.connect(door)
    if not re.fullmatch(r"en\d+", adapter):
        return link.sendall(f"{key} Adapter not found: {adapter}".encode())
    if leads_out(adapter):
        return link.sendall(f"{key} {adapter} is this Mac's internet connection.".encode())  # we would hand out addresses on someone's home network
    try:
        run("/usr/sbin/ipconfig", "set", adapter, "NONE")  # or macOS would ask for an address too, on our network
        run("/sbin/ifconfig", adapter, "up")
        file = open_frames(adapter)
        link.sendmsg([key.encode()], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [file]))])
        os.close(file)
        while asked := link.recv(1):  # until OpenVega closes it, or is gone
            run("/sbin/ifconfig", adapter, "up" if asked == b"1" else "down")
            run("/usr/sbin/ipconfig", "set", adapter, "NONE")  # a change of the cable undoes that
            link.sendall(b"!")
    except OSError as why:
        link.sendall(f"{key} The Ethernet adapter could not be opened: {why.strerror}".encode())
    finally:
        run("/sbin/ifconfig", adapter, "up")
        run("/usr/sbin/ipconfig", "set", adapter, "DHCP")


if __name__ == "__main__":
    main(*sys.argv[1:4])
