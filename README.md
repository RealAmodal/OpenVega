# OpenVega

Use at your own risk. I am not responsible for damage or loss of root. This is
not a bootloader exploit, so the risk of using it as intended is low.

OpenVega provides persistent root access for Vega OS.

Release thread: [XDA Forums](https://xdaforums.com/t/root-openvega-persistent-root-for-vega-os-fire-tv-sticks-4k-select.4810626/)

## Requirements

- Windows
- Python (downloaded automatically if missing)
- ADB (downloaded automatically if missing)
- A Vega OS device already past the mandatory initial update
- Developer Mode enabled
- A supported firmware listed in `COMPATIBILITY.md`

## Instructions

Connect the Fire Stick to the PC via USB and run `Root.cmd`.

TCP/IP connections can also be selected inside the tool.

Backup USB and password-protected LAN root access is also available through
`Recovery.cmd`.

## Telemetry blocking

- **Reasonable (default):** blocks Arcus, Minerva and known telemetry or remote
  configs that could disable root.
- **Strict:** restricts external traffic and may interfere with some stock apps
  or features.

Rushed for V1; may be incomplete or overprotective.

Because root returns mid-boot, OpenVega forces Wi-Fi/Ethernet persistence OFF
each boot, then re-enables networking after restoring the OTA and telemetry
blocks.

## Updates

A warning appears if rebooting could switch the device to `534N` or unknown
firmware.

OTA updates are blocked automatically to prevent a silent update to `534N`,
which removes root and patches the current root method.

## Safety

The device and firmware are verified before installing. Unknown devices
require explicit confirmation. Firmware `534N` is not supported.

## License

OpenVega is licensed under GPL-3.0-only.
