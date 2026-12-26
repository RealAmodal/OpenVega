# How it fits together

One OpenVega, four front ends. Everything it knows and does is written once.

```
data/  tools, configs, firmware lists, help      core/  what happens, and what each page shows
                     \                          /
                      openvega (the same files everywhere)
                     /             |            \
          desktop/  the window     |      android/  the phone's screens
        Linux, Windows, macOS      |
                                system/  one small file for each system
```

| To change | Go to | Then it changes on |
|---|---|---|
| a tool, its words, its firmware | `openvega/data/tools`, `openvega/data/configs` | all of them |
| the Help page | `openvega/data/help.md` | all of them |
| what a card says or does | `openvega/core/cards.py` | all of them |
| what happens with a stick | `openvega/core/session.py` | all of them |
| a colour or an icon | `openvega/core/look.py` | all of them |
| how the window looks | `openvega/desktop` | Linux, Windows, macOS |
| how the phone looks | `android/app/src/main/java` | Android |
| how a system makes a hotspot | `openvega/system` | that one |

## How a stick gets connected

| System | Wi-Fi | Ethernet | ESP32-S3 |
|---|---|---|---|
| Linux | yes | yes | yes |
| Windows | yes | yes | yes, no administrator needed |
| macOS | no: Apple gives programs no way | USB Ethernet | yes, no administrator needed |
| Android | no: Android keeps it for itself | USB Ethernet | yes, no root needed |

Where the system can't do it, `openvega/core/ethernet.py` is a small network of OpenVega's own. It needs no driver and no open port.

## How a button reaches a stick

| Way | Through | What only it can do, or can't |
|---|---|---|
| USB | ESP32-S3 | any keyboard key and media button, and it wakes the stick |
| Bluetooth | ESP32-S3, or on Linux this computer | the four app buttons. Has to be paired once |
| CEC | ESP32-S3 and two wires from the HDMI | no Play/Pause, Alexa or app buttons, and no combos |
| Turnstile | the network | only a few buttons, and text |

`openvega/core/presses.py` has every button's code. The board and this computer's Bluetooth take the same lines, which `esp32-s3/main/main.c` explains.
Windows and macOS can't be the Bluetooth remote themselves: Windows doesn't let a program say who made it, and macOS lets no program be a keyboard.
The board keeps its paired sticks and its CEC pin when it gets new firmware: `esp32-s3/partitions.csv` puts them after everything that is flashed.

## What keeps them the same

- `tests/test_layers.py`: core knows no window and no system, there is one version number, and nothing private is in here.
- `tests/test_system.py`: every file in `openvega/system` has the same functions.
- `tests/test_cards.py`: the window shows exactly what core says, for every model and firmware.
- `tests/test_remote.py`: every button's line, pairing, and that the firmware and the app agree.
- `tests/test_flow.py`: from plugging in to Setup Bypass, with a pretend stick.

All of them run on Linux, Windows and macOS for every change: `python3 -m unittest discover -s tests -t .`
