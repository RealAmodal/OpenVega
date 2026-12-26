// SPDX-License-Identifier: GPL-3.0-only
// The two other ways this board presses a Fire Stick's buttons, besides USB.
#include <stdbool.h>
#include <stdint.h>

// bluetooth.c: a Fire TV remote
void bluetooth_start(void);
void bluetooth_look(void);        // several times a second: be found by a stick, or stop that
void bluetooth_pair(bool on);     // take a new stick, for a minute
bool bluetooth_pairing(void);
void bluetooth_ready(char *list, unsigned size);  // the addresses of the sticks that take buttons now, like 0011AABBCCDD,... or -
bool bluetooth_press(const char *address, const uint8_t keys[3], const uint16_t media[2], uint8_t app, unsigned ms);
void bluetooth_forget(const char *address);

// cec.c: a TV, on one wire to pin 13 of the stick's HDMI
void cec_start(uint8_t pin);
bool cec_use(uint8_t pin);        // another GPIO, or 0 for none. false: this one can't be used
uint8_t cec_pin(void);
uint8_t cec_stick(void);          // its address on the wire, or 0 while there is none
bool cec_press(uint8_t code, unsigned ms);
