#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Makes the device tree for a custom OS from the one the Fire Stick is using.

The bootloader fills in each stick's memory size, addresses and calibration
at power-on, so the running copy is the right starting point. Only the
settings an image asks for are changed. Nothing here is saved or uploaded.
"""
import struct

BEGIN, END, PROPERTY, NOP, FINISH = 1, 2, 3, 4, 9
MAGIC = 0xD00DFEED


def align(number):
    return (number + 3) & ~3


class Tree:
    """A device tree as nested nodes: [name, [(property, bytes)], [nodes]]."""

    def __init__(self, blob):
        if len(blob) < 40 or struct.unpack_from(">I", blob)[0] != MAGIC:
            raise ValueError("not a device tree")
        (_, size, self.structure, self.strings, reserved, self.version,
         self.compatible, self.cpu, _, _) = struct.unpack_from(">10I", blob)
        if size > len(blob):
            raise ValueError("device tree is cut short")
        self.blob, self.reserved = blob, []
        while True:
            entry = struct.unpack_from(">QQ", blob, reserved)
            reserved += 16
            if entry == (0, 0):
                break
            self.reserved.append(entry)
        self.at = self.structure
        self.root = self._node()

    def _word(self):
        word = struct.unpack_from(">I", self.blob, self.at)[0]
        self.at += 4
        return word

    def _text(self, at):
        return self.blob[at:self.blob.index(b"\0", at)].decode()

    def _node(self):
        if self._word() != BEGIN:
            raise ValueError("device tree is damaged")
        name = self._text(self.at)
        self.at = align(self.at + len(name) + 1)
        node = [name, [], []]
        while True:
            kind = self._word()
            if kind == PROPERTY:
                length, label = self._word(), self._word()
                node[1].append((self._text(self.strings + label), self.blob[self.at:self.at + length]))
                self.at = align(self.at + length)
            elif kind == BEGIN:
                self.at -= 4
                node[2].append(self._node())
            elif kind == END:
                return node
            elif kind != NOP:
                raise ValueError("device tree is damaged")

    def find(self, path):
        node = self.root
        for part in [part for part in path.split("/") if part]:
            node = next((child for child in node[2] if child[0] == part), None)
            if node is None:
                return None
        return node

    def get(self, path, name):
        node = self.find(path)
        return None if node is None else dict(node[1]).get(name)

    def set(self, path, name, value):
        node = self.find(path)
        if node is None:
            raise ValueError(f"this stick has no {path}")
        for index, (label, _) in enumerate(node[1]):
            if label == name:
                node[1][index] = (name, value)
                return
        node[1].append((name, value))

    def bytes(self):
        strings, places, out = bytearray(), {}, bytearray()

        def write(node):
            name = node[0].encode() + b"\0"
            out.extend(struct.pack(">I", BEGIN) + name + bytes(align(len(name)) - len(name)))
            for label, value in node[1]:
                if label not in places:
                    places[label] = len(strings)
                    strings.extend(label.encode() + b"\0")
                out.extend(struct.pack(">3I", PROPERTY, len(value), places[label]))
                out.extend(value + bytes(align(len(value)) - len(value)))
            for child in node[2]:
                write(child)
            out.extend(struct.pack(">I", END))

        write(self.root)
        out.extend(struct.pack(">I", FINISH))
        table = b"".join(struct.pack(">QQ", *entry) for entry in self.reserved) + bytes(16)
        structure = 40 + len(table)
        labels = structure + len(out)
        header = struct.pack(">10I", MAGIC, labels + len(strings), structure, labels, 40,
                             17, 16, self.cpu, len(strings), len(out))
        return header + table + bytes(out) + bytes(strings)


def number(value):
    return struct.pack(">II", value >> 32, value & 0xFFFFFFFF)


def build(running, image, initramfs_size, initramfs_at=0x62000000):
    """The device tree for `image`, made from the bytes of the running one."""
    tree = Tree(running)
    memory = next((node for node in tree.root[2] if node[0].startswith("memory@")), None)
    reg = dict(memory[1]).get("reg", b"") if memory else b""
    if len(reg) != 16:
        raise ValueError("could not read this stick's memory size")
    start, size = struct.unpack(">QQ", reg)
    if not start <= initramfs_at or initramfs_at + initramfs_size > start + size:
        raise ValueError("this stick's device tree does not cover the startup files")
    for path, name, text in image["devicetree"]:
        tree.set(path, name, text.encode() + b"\0")
    tree.set("/chosen", "bootargs", image["bootargs"].encode() + b"\0")
    tree.set("/chosen", "linux,initrd-start", number(initramfs_at))
    tree.set("/chosen", "linux,initrd-end", number(initramfs_at + initramfs_size))
    for path in ("/soc/mmc@11230000", "/soc/mmc@11240000"):
        if tree.get(path, "status") != b"disabled\0":
            raise ValueError("the image does not switch the stick's own storage off")
    return tree.bytes()
