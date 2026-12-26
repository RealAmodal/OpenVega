"""What differs between computers, and nothing else. Each file has the same names, so the rest of OpenVega never asks which one it is on.

NAME                    what to call this kind of computer
data()                  the folder for what OpenVega keeps
QUIET                   what subprocess needs so that no black window flashes up
door()                  the name a second OpenVega finds the first one by
adapters()              [{"name", "kind", "internet", "usb"}]: the network adapters a hotspot could use
made_by, speed, cable   what an adapter is, its Mb/s, and whether a cable is in it
missing(kind)           packages this kind of hotspot still needs, or the Bluetooth remote
packages(), can_install(), install_command(names)   for those
hotspot(...)            makes an adapter a hotspot: see core/network.py
OWN                     the kinds of adapter that go through OpenVega's own network, core/ethernet.py, because this system has no other way
hardware(ip)            the hardware address behind an address
boards(), allowed(port), unlock(port)   ESP32-S3 boards on USB, and leave to use one
remote(...)             makes this computer a Bluetooth remote: see core/bluetooth.py. Nothing where that is not possible
allow_line(serial)      leave to use the USB line of a custom OS that is about to start
program(name)           where adb or esptool is, or nothing
FLASH                   whether it can put OpenVega's firmware on an ESP32-S3
PLUG                    what to do before a stick can be rooted
NOTHING, EMPTY          what to say when there is no free adapter, and none at all
ADB                     what does the work of the adb program where there is none: core/adb_client.py
Line                    an open serial line: usb_line.py
add_to_menu(), ready()  what has to be there before the window opens
REFUSED                 what the password window answers when it is closed or wrong: {code: words}"""
import sys

if hasattr(sys, "getandroidapilevel"):
    from openvega.system import android as here
elif sys.platform == "win32":
    from openvega.system import windows as here
elif sys.platform == "darwin":
    from openvega.system import mac as here
else:
    from openvega.system import linux as here
