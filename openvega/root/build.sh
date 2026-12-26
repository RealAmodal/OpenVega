#!/bin/sh
# Builds the programs that run on the stick. Needs gcc-arm-linux-gnueabihf.
set -eu
cd "$(dirname "$0")"
export SOURCE_DATE_EPOCH=0
CC="arm-linux-gnueabihf-gcc -std=c11 -O2 -s -Wall -Wextra -Werror"
$CC -static -o device/openvega-rootd source/rootd.c
$CC -static -o device/openvega-roothelper source/roothelper.c
$CC -static -o device/openvega-recoveryd source/recoveryd.c
$CC -D_TIME_BITS=32 -D_FILE_OFFSET_BITS=32 -o device/openvega-networkctl source/networkctl.c -ldl
