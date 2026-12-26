# Build: idf.py build && idf.py merge-bin -o flash.bin   (ESP-IDF 5.5)
cmake_minimum_required(VERSION 3.16)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(openvega-esp32-s3)
