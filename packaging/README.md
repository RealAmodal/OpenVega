# Publishing a new version

1. Change `VERSION` in `openvega/__init__.py`, and `version` in `windows/hotspot/Cargo.toml`. A check fails when they differ.
2. Push a tag with the same number, such as `v0.2.0`. This is off in `release.yml` until every system is released.
3. GitHub builds every download from that one commit, tries it on its own system, and puts them all in a **draft** release.
4. Look at the draft, write what is new, publish it.

| Download | For |
|---|---|
| `OpenVega-…-Linux.zip` | Linux |
| `OpenVega-…-Windows.zip` | Windows 10 and 11, 64-bit |
| `OpenVega-…-Mac.zip` | Macs with Apple silicon, macOS 11 and newer |
| `OpenVega-…-Mac-Intel.zip` | Macs with Intel |
| `OpenVega-…-Android.apk` | Android 7 and newer, 64-bit |

One of them by hand: `python3 packaging/build.py linux`, or `windows`, `mac-arm64`, `mac-intel`. It works from any computer, and two builds of the same files are the same, byte for byte.
On Linux, building for macOS needs `clang`, `lld` and `rcodesign`, and for Windows `gcc-mingw-w64-x86-64` and Rust.

## Android's key

Android only updates an app that is signed with the same key as before, so the key has to be made once and kept for good. Losing it means everyone has to uninstall first.

```
keytool -genkeypair -keystore openvega.jks -alias openvega -keyalg RSA -keysize 4096 -validity 20000 -dname "CN=OpenVega"
```

Keep `openvega.jks` and its password somewhere safe, never in this repository. In the repository's settings, under Secrets, add `OPENVEGA_KEYSTORE` (`base64 -w0 openvega.jks`) and `OPENVEGA_KEYSTORE_PASSWORD`.
