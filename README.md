# OpenVega

Use at your own risk. I am not responsible for damage or loss of root. This is
not a bootloader exploit, so the risk of using it as intended is low.

OpenVega is a desktop GUI for Fire TV Sticks with Vega OS. It gets a new stick past
setup, turns on Developer Mode without Amazon, and roots it so root comes back
after every restart. It runs on Linux for now.

Release thread: [XDA Forums](https://xdaforums.com/t/root-openvega-persistent-root-for-vega-os-fire-tv-sticks-4k-select.4810626/)

## What works

| Fire TV Stick | Firmware | Setup Bypass | Developer Mode bypass | Root |
| --- | --- | --- | --- | --- |
| 4K Select | 70N | Yes | Not yet | Not yet |
| 4K Select | 505N, 518N, 98N, 101N, 547N, 48N, 515N, 529N, 532N, 536N | No | Yes | Yes |
| 4K Select | 534N, 543N | No | No | No |
| HD | 20N | Yes | Yes | Not yet, a USB bug stops ADB |
| 4K 3rd Gen | 15N | Yes | Yes | Yes |
| 4K 3rd Gen | 90N | No | Yes | Yes |

Not every firmware here has been tried on a real stick. If yours isn't listed,
**All tools** at the bottom of its page lets you try everything anyway.

**Custom OS (alpha)** starts Android 13 TV or a small Linux from RAM on a rooted
4K Select with 515N, 529N, 532N or 536N. It has only been tested on 532N.

## Platforms

| Platform | State |
| --- | --- |
| Linux | This release |
| Windows | Planned |
| Mac | Planned |
| Android app | Planned |

## Requirements

- Linux with a desktop. On Ubuntu, Debian and Mint, OpenVega offers to install
  what it needs. On others, install PyQt5, hostapd, dnsmasq and nftables
  yourself.
- A Wi-Fi adapter, a USB Ethernet adapter or an ESP32-S3 for the hotspot. An
  ESP32-S3 is also a USB keyboard, a Bluetooth remote and an HDMI CEC remote for
  the stick.
- A USB cable, for Root and Custom OS

## Install

Download OpenVega from
[Releases](https://github.com/RealAmodal/OpenVega/releases), unzip it, then run
`python3 openvega_gui.py` in that folder.

## Instructions

1. Click **New**, then **Start hotspot**.
2. On the Fire Stick, join **wifi-1**. The password is **12345678**. With an
   adapter or an ESP32-S3, plug it in instead.
3. Open the stick in OpenVega. **Available tools** shows what works on its
   firmware. Switch it on, or click its button, and follow what it says.
4. For Root, plug the Fire Stick in with USB once Developer Mode is on.

## Keep the Fire Stick off the internet

Once it's online, Amazon can install an update or silently change its configs.
Only connect it to a hotspot started in OpenVega. It has no internet.

## What Root installs

Root installs all of these. **Custom** lets you pick.

- **Persistence (auto-root):** root comes back after every restart.
- **Early boot root helper:** a second way in, over USB, or over the network
  with a password.
- **Developer Mode menu, offline unlock:** Developer Options without internet.
- **OTA + telemetry blocking:**
  - **Reasonable (default):** blocks updates, Arcus, Minerva and known
    telemetry or remote configs that could disable root.
  - **Strict:** restricts external traffic and may interfere with some stock
    apps or features.

Because root returns mid-boot, OpenVega turns Wi-Fi and Ethernet off at each
boot, then turns them back on after restoring the OTA and telemetry blocks.

## Root helper from a terminal

```
python3 -m openvega.root.helper ADDRESS
python3 -m openvega.root.helper usb
```

## Your data

Names, serials, history and your own configs stay on your device. Nothing is sent
unless you switch on **Anonymous telemetry** in Settings or click **Report…**.

## License

OpenVega is licensed under GPL-3.0-only.
