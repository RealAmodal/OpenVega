# <img align="center" width="56" src="docs/images/logo.png" alt=""> OpenVega 0.2.0 (pre-release)

## Android is back

<img align="right" width="340" src="docs/images/android-boot.gif" alt="Android 13 booting on a 4K Select">

**Native Android 13 on Vega OS Fire TV Sticks** (early build)

<br clear="right">

## What's new

### Setup Bypass

<img align="right" width="340" src="docs/images/setup-bypass.gif" alt="Setup Bypass: from the update screen to Settings and My Fire TV">

- <img align="center" width="110" src="docs/images/stick-4k-3rd-gen.png" alt="4K 3rd Gen"> factory new → root, fully offline
- <img align="center" width="110" src="docs/images/stick-hd.png" alt="HD"> factory new → update and login bypassed
- <img align="center" width="110" src="docs/images/stick-4k-select.png" alt="4K Select"> factory new → update and login bypassed

<br clear="right">

### Offline Developer Mode

No Amazon account or 6-digit code needed. Works on any firmware from Oct 2025 (505N) up to the 17 Nov patch (534N).

### New GUI

<img align="right" width="340" src="docs/images/gui.png" alt="The OpenVega window with a 4K 3rd Gen connected">

Currently Linux only.

<br clear="right">

### ESP32-S3 support

One board as USB keyboard, Ethernet adapter and Bluetooth remote. It can also pose as a newly plugged-in adapter in one click, which seems to be a more reliable way to get a stick to repeat its network requests.

## Progress

![Progress flowchart: kept offline or updated](docs/images/flowchart.png)

### Factory new (in box)

![Progress on factory-new devices](docs/images/factory-new.png)

- **HD (20N):** enabling Developer Mode kills USB. Peripherals stop working and ADB never shows up. Likely cause: on USB-C models (HD, 4K 3rd Gen), the firmware has to switch the port between host and device mode itself. The slightly newer 15N (4K 3rd Gen) has scripts for this, 20N most likely doesn't
- **4K Select (70N):** oldest Vega OS firmware to date (Jan 2025), and the least patched. Developer Mode is in there but hidden, and forged configs can't bring it up. With app launching and forged HTTPS already working, it comes down to flipping one protected setting or finding a root exploit

### Used (last updated before 17 Nov)

All 3 models: Developer Mode → root → persistence → native Android port. Not tested on every firmware.

**Setup Bypass:** not limited to factory firmware. Expected to work from 505N to 536N, so factory reset and second-hand sticks can also go setup → root, fully offline. Not tested end to end yet.

## Custom OS

<img align="right" width="340" src="docs/images/linux.jpg" alt="Custom Linux on a 4K Select">

**Early build, not ready for daily use yet.** The boot chain works and Android runs smoothly. Remaining: polish, and minor kernel changes per firmware and model.

Tested on 4K Select (532N), expected to work on all 3 models.

- **Android 13 TV:** display, Wi-Fi, Bluetooth, Fire TV remote, GPU acceleration, Aurora Store
- **Linux:** minimal base system

**USB-tethered for now.** Android loads into RAM, so Vega OS is never modified and there's nothing to brick. Every boot still starts in Vega OS before Android takes over, so it has to stay intact. Changing its files can break startup, or leave it in a crash loop where it boots but keeps crashing. (RIP Fire Stick no. 8)

Android and untethered boot are unfinished only because development time went into Setup Bypass for all 3 models, not because of a technical barrier.

<br clear="right">

## Roadmap

- 534N temp root, already working thanks to @S14t3r
- Factory new → root on HD and 4K Select
- Untethered boot for Custom OS
- Windows, Mac, Android app
- Wiki and documentation
- Standalone ESP32-S3, with captive portal as on-device UI
- Test harness for AI agents: logs every step and the resulting device state, so a working Setup Bypass run can be repeated

## For developers

- **Forged HTTPS:** up to 536N, the system trust store accepts a compromised eMudhra CA (`EM DV TLS CA - G3B`), so any client that isn't pinned can be forged. Arcus, Amazon's remote config service, has no signature beyond TLS, so its configs can be replaced: button maps, Turnstile access, app settings. 125 config requests mapped so far
- **App launching on 70N:** a forged button map binds apps to certain keys: Menu on the remote, or F-keys from a USB keyboard. Forged Home cards do the same through the Home app, which has different privileges
- **App launching on HD and 4K 3rd Gen:** DIAL starts Turnstile, a forged config sets its API key, and one local request opens Settings
- **Webview RCE on 70N:** CVE-2024-6100 (Chromium 124) gives native ARM code execution in the captive portal and Alexa webviews. Still sandboxed

**Possible routes: factory new → root (HD, 4K Select)**

- **Webview RCE:** from a more privileged webview. Around 13 candidate apps across 70N and 20N, 3 confirmed to load forged pages
- **Newer package (4K Select):** Settings or Developer Options from a later firmware, still signed by Amazon. The Appstore could install it, but errors on 70N without an Amazon login (MAP tokens). Logging in over a filtered WAN, with OTA blocked, hasn't been tried yet
- **Newer OTA:** the signature and version checks pass on any official OTA above the installed firmware. The ceiling is 536N, the last one before the patch. Amazon's update server skips straight past it

**Pinned, not forgeable:** login (device registration) and OTA clients
