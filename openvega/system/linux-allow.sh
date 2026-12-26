#!/bin/bash
# Run as admin: lets one user use the USB serial line of a custom OS as soon as it is there. Ends when its input closes.
# allow.sh USER SERIAL
echo ready
for _ in $(seq 3000); do
    for tty in /sys/class/tty/ttyACM*; do
        device=$(readlink -f "$tty/device")/..
        if [ "$(cat "$device/serial" 2>/dev/null)" = "$2" ]; then
            chown "$1" "/dev/${tty##*/}"
            exit
        fi
    done
    read -r -t .3 _
    [ $? -gt 128 ] || exit  # over 128: no input yet. Anything else: OpenVega is done with it
done
