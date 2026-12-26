### Keep your Fire Stick off the internet

Once it is online, Amazon can:

- install an update (OTA)
- silently change its configs, which replaces the ones from OpenVega

Only connect it to a hotspot started here. It has no internet.

### Open Settings before sign-in

1. Click **New** and start a hotspot.
2. On the Fire Stick, join **wifi-1**. The password is **12345678**. With Ethernet, plug in the cable.
3. On the 4K Select, switch on **Setup Bypass**, wait, then press **Menu** on the remote. On the others, click **Open Settings** beside Setup Bypass.

#### Setup Bypass failed

If the Fire Stick was online before, it may already have a key from Amazon. A factory reset may remove it: hold **Right** and **Back** on the remote for 12 seconds.

### Turn on Developer Mode

Unlocks Developer Mode offline. No Amazon developer account or 6-digit code.

1. Open **Settings**, **My Fire TV**, **About**. If the Fire Stick isn't set up yet, use **Setup Bypass** to open Settings.
2. Press the model name 7 times.
3. Go back, open **Developer Options** and turn on Developer Mode.

Works from firmware 505N to 536N. On 20N (HD), a USB bug stops ADB from connecting.

### Custom OS

Boots Android 13 TV or a small Linux on the 4K Select. It needs root, firmware 515N, 529N, 532N or 536N, and the Fire Stick plugged into this computer by USB. It has only been tested on 532N.

- It's a tethered, temporary boot. The chainloader loads the system into RAM over USB, then warm boots from Vega OS straight into it.
- Nothing is flashed. The Fire Stick's own storage is switched off, so Vega OS isn't touched.
- A reboot clears it and returns to Vega OS. Apps, settings, Wi-Fi and the paired remote are cleared too.
- **Remote** in OpenVega works in Android until yours is paired. To pair it, open **Settings**, **Remotes & accessories**, **Add accessory** on the TV, then hold **Home** for 10 seconds.
- If it gets stuck, unplug the Fire Stick for 10 seconds and try again.

### Can't control your Fire Stick

#### Restart it

Unplug the Fire Stick for 60 seconds, then plug it back in.

#### Reset the remote

1. Unplug the Fire Stick from power and from the TV for 60 seconds.
2. Hold **Left**, **Menu** and **Back** on the remote for 12 seconds. Let go, wait 5 seconds, then take the batteries out.
3. Plug the Fire Stick back in. When the TV says it can't find the remote, put the batteries back.
4. Press **Home**. If it does not pair, hold **Home** for 10 seconds.

#### Pair the remote with a USB keyboard

1. Plug the keyboard into the Fire Stick with an OTG adapter. With an ESP32-S3, use **Remote** in OpenVega instead.
2. Open **Settings** with the arrow keys and Enter. If the Fire Stick isn't set up yet, use **Setup Bypass** to open Settings.
3. Go to **Controllers & Bluetooth Devices**, **Amazon Fire TV Remotes**, then **Add New Remote**.
4. Hold **Home** on the remote for 10 seconds, then press Enter to confirm.

On the 4K 3rd Gen, USB keyboards stop working once Developer Mode is on.

#### Factory reset

This erases everything on the Fire Stick.

- With an ESP32-S3: click **Reset** beside the remote
- With a remote: hold **Right** and **Back** for 12 seconds
- With a keyboard: **Settings**, **My Fire TV**, **Reset to Factory Defaults**

### ADB only

Fire Sticks that are not on a hotspot started here.

- ADB works if Developer Mode is already on
- OpenVega can't open Settings or turn on Developer Mode on them

### Telemetry

Nothing is sent unless you switch on **Anonymous telemetry** in Settings, or click **Report…** where something went wrong. Report… shows the report before it is uploaded.

A report has what failed and why, every step of that try, and the stick's model, firmware and state. It is anonymous: the serial number is removed, and your IP address isn't stored.
