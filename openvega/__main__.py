"""Starts OpenVega's window: python3 -m openvega"""
import sys


def main():
    from openvega.system import here as system
    system.ready()  # asks to install what the window needs, where that isn't part of OpenVega
    from openvega.desktop.window import main as window
    return window()


if __name__ == "__main__":
    sys.exit(main())
