"""OpenVega: unlock, root and manage Fire TV Sticks.

core      everything OpenVega knows and does. No window, and nothing about one kind of computer
system    the few things that differ between Linux, Windows, macOS and Android, one file for each
desktop   the window on Linux, Windows and macOS
root      what goes on the stick
data      tools, configs, firmware lists, help and pictures, the same for every version
The Android app is in android/ at the top of the repository. It runs core and shows it its own way."""
from pathlib import Path

VERSION = "0.2.0"
HOME = Path(__file__).resolve().parent
DATA = HOME / "data"
