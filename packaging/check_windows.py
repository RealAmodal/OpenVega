#!/usr/bin/env python3
"""Looks at a Windows download without Windows: does every program and library in it find what it needs, in it or in Windows itself?"""
import re
import subprocess
import sys
from pathlib import Path

WINDOWS = r"(kernel32|user32|gdi32|shell32|ole32|oleaut32|advapi32|ws2_32|iphlpapi|winmm|version|imm32|uxtheme|dwmapi|netapi32|userenv|mpr|crypt32|bcrypt|bcryptprimitives|secur32|d3d9|d3d11|dxgi|dxva2|wtsapi32|setupapi|cfgmgr32|rpcrt4|shlwapi|comdlg32|comctl32|winspool\.drv|dnsapi|winusb|dbghelp|msvcrt|ntdll|psapi|pathcch|propsys|combase|opengl32|cabinet|msi|ucrtbase|usp10|normaliz|kernelbase|powrprof|avrt|dcomp|shcore|winhttp|wldap32|mswsock|credui|dhcpcsvc|authz|oleacc|api-ms-win-.*|ext-ms-win-.*)(\.dll)?$"
folder = Path(sys.argv[1])
have, wrong, count = {path.name.lower() for path in folder.rglob("*") if path.suffix.lower() in (".dll", ".pyd", ".exe")}, [], 0
for path in sorted(folder.rglob("*")):
    if path.suffix.lower() not in (".dll", ".pyd", ".exe"):
        continue
    count += 1
    said = subprocess.run(["x86_64-w64-mingw32-objdump", "-p", path], capture_output=True, text=True).stdout
    for name in re.findall(r"DLL Name: (\S+)", said):
        if name.lower() not in have and not re.match(WINDOWS, name.lower()):
            wrong.append(f"{path.relative_to(folder)} needs {name}")
print(f"{count} files looked at")
print("\n".join(wrong) or "everything they need is there")
sys.exit(bool(wrong))
