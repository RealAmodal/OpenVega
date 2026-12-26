// SPDX-License-Identifier: GPL-3.0-only
// Makes an ESP32-S3 a USB keyboard and a USB Ethernet adapter at once, for the Fire Stick it is plugged into.
// What the stick sends over that Ethernet goes to OpenVega over the serial port, and back. The board answers nothing itself.
//
// Every message, both ways: 0xC0, kind, data, CRC-32 of kind and data, 0xC0. Inside, 0xC0 is sent as 0xDB 0xDC, and 0xDB as 0xDB 0xDD.
//   E  one Ethernet frame
//   T  text. From the PC:     LINK 0|1 (every second), NEW (another hardware address), PIN gpio (for HDMI CEC, 0 for none), PAIR 0|1 (over Bluetooth, for a minute), FORGET address
//                             a button: KEY keys media modifiers ms, BLE address keys media app ms, or CEC code ms
//            From the board:  BOARD 5 mounted=0|1 awake=0|1 pin=gpio cec=address pairing=0|1 remotes=address,... (every second), OK or ERR after a button
//   KEY and BLE hold all their buttons down together for that long, like 81,88 or 0 for none: up to 6 keys over USB and 3 over Bluetooth, and 2 media buttons. app: 161 to 164 for a remote's four app buttons
//   remotes: the sticks that take buttons over Bluetooth now, or - for none. cec: where the stick is on the CEC wire, or 0
#include <stdio.h>
#include <string.h>

#include "driver/uart.h"
#include "esp_mac.h"
#include "esp_rom_crc.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "remote.h"
#include "tinyusb.h"
#include "tinyusb_default_config.h"
#include "tinyusb_net.h"
#include "tusb.h"

#define PORT UART_NUM_0
#define BAUD 2000000   // also in board.py
#define FRAME 1514     // the longest Ethernet frame
#define SILENT 6000000 // microseconds without a word from OpenVega until the link goes down

void tud_network_link_state(uint8_t rhport, bool is_up);

typedef struct { uint16_t size; uint8_t data[]; } packet_t;
typedef struct { uint8_t keys[6]; uint16_t media[2]; unsigned modifiers, ms, cec, app; char address[13]; } key_press_t;  // cec: its code, and 256 more. address: over Bluetooth

static QueueHandle_t to_pc, presses;
static SemaphoreHandle_t writing;
static volatile bool link_up;
static volatile int64_t heard;

// ---- USB: what the stick sees ----

enum { KEYBOARD = 1, MEDIA = 2 };  // report ids
static const uint8_t REPORTS[] = {TUD_HID_REPORT_DESC_KEYBOARD(HID_REPORT_ID(KEYBOARD)), 
    HID_USAGE_PAGE(HID_USAGE_PAGE_CONSUMER), HID_USAGE(HID_USAGE_CONSUMER_CONTROL), HID_COLLECTION(HID_COLLECTION_APPLICATION), HID_REPORT_ID(MEDIA)
    HID_LOGICAL_MIN(0), HID_LOGICAL_MAX_N(0x03FF, 2), HID_USAGE_MIN(0), HID_USAGE_MAX_N(0x03FF, 2),
    HID_REPORT_COUNT(2), HID_REPORT_SIZE(16), HID_INPUT(HID_DATA | HID_ARRAY | HID_ABSOLUTE), HID_COLLECTION_END};
static const uint8_t CONFIGURATION[] = {
    TUD_CONFIG_DESCRIPTOR(1, 3, 0, TUD_CONFIG_DESC_LEN + TUD_HID_DESC_LEN + TUD_CDC_NCM_DESC_LEN, TUSB_DESC_CONFIG_ATT_REMOTE_WAKEUP, 100),
    TUD_HID_DESCRIPTOR(0, 0, HID_ITF_PROTOCOL_NONE, sizeof(REPORTS), 0x81, CFG_TUD_HID_EP_BUFSIZE, 10),
    TUD_CDC_NCM_DESCRIPTOR(1, 0, 3, 0x82, 64, 0x03, 0x83, 64, FRAME),  // 3: its hardware address is the third string
};
static const tusb_desc_device_t DEVICE = {
    .bLength = sizeof(tusb_desc_device_t), .bDescriptorType = TUSB_DESC_DEVICE, .bcdUSB = 0x0200,
    .bDeviceClass = TUSB_CLASS_MISC, .bDeviceSubClass = MISC_SUBCLASS_COMMON, .bDeviceProtocol = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0 = CFG_TUD_ENDPOINT0_SIZE, .idVendor = 0x303A, .idProduct = 0x4001, .bcdDevice = 0x0100,
    .iManufacturer = 1, .iProduct = 2, .iSerialNumber = 3, .bNumConfigurations = 1,
};
static char address[13];
static const char *STRINGS[] = {(const char[]){0x09, 0x04}, "OpenVega", "OpenVega Bridge HID + Ethernet", address, NULL, NULL};

const uint8_t *tud_hid_descriptor_report_cb(uint8_t instance) { return REPORTS; }
uint16_t tud_hid_get_report_cb(uint8_t instance, uint8_t id, hid_report_type_t type, uint8_t *buffer, uint16_t size) { return 0; }
void tud_hid_set_report_cb(uint8_t instance, uint8_t id, hid_report_type_t type, const uint8_t *buffer, uint16_t size) {}
bool tud_network_default_link_state_cb(void) { return link_up; }  // the stick asks again after it restarts

static void set_link(bool up) {
  if (link_up != up) {
    link_up = up;
    tud_network_link_state(0, up);
  }
}

static esp_err_t from_stick(void *frame, uint16_t size, void *context) {
  packet_t *packet = link_up && size <= FRAME ? malloc(sizeof(packet_t) + size) : NULL;
  if (packet) {
    packet->size = size;
    memcpy(packet->data, frame, size);
    if (xQueueSend(to_pc, &packet, 0) != pdTRUE) free(packet);  // the serial port is slower. The stick sends it again
  }
  return ESP_OK;
}

static void to_stick(void *frame, uint16_t size) {
  for (int n = 0; n < 20 && link_up; n++) {  // it can be busy for a moment
    esp_err_t result = tinyusb_net_send_sync(frame, size, NULL, pdMS_TO_TICKS(50));
    if (result == ESP_OK || result == ESP_ERR_INVALID_STATE) return;
    vTaskDelay(1);
  }
}

// ---- the serial port: OpenVega ----

static void say(char kind, const void *data, size_t size) {
  static uint8_t out[2 * (1 + FRAME + 4) + 2];
  xSemaphoreTake(writing, portMAX_DELAY);
  uint32_t crc = esp_rom_crc32_le(esp_rom_crc32_le(0, (const uint8_t *)&kind, 1), data, size);
  size_t end = 0;
  out[end++] = 0xC0;
  for (size_t n = 0; n < 1 + size + 4; n++) {
    uint8_t byte = n == 0 ? kind : n <= size ? ((const uint8_t *)data)[n - 1] : crc >> 8 * (n - size - 1);
    if (byte == 0xC0 || byte == 0xDB) {
      out[end++] = 0xDB;
      byte = byte == 0xC0 ? 0xDC : 0xDD;
    }
    out[end++] = byte;
  }
  out[end++] = 0xC0;
  uart_write_bytes(PORT, out, end);
  xSemaphoreGive(writing);
}

static void say_text(const char *text) { say('T', text, strlen(text)); }

static uint16_t kept(const char *name, uint16_t other) {
  nvs_handle_t store;
  if (nvs_open("openvega", NVS_READONLY, &store) == ESP_OK) {
    nvs_get_u16(store, name, &other);
    nvs_close(store);
  }
  return other;
}

static void keep(const char *name, uint16_t number) {
  nvs_handle_t store;
  if (nvs_open("openvega", NVS_READWRITE, &store) == ESP_OK) {
    if (nvs_set_u16(store, name, number) == ESP_OK) nvs_commit(store);
    nvs_close(store);
  }
}

static bool read_press(const char *text, key_press_t *key) {
  char keys[32], media[16];
  unsigned k[6] = {0}, m[2] = {0};
  *key = (key_press_t){0};
  if (sscanf(text, "CEC %u %u", &key->cec, &key->ms) == 2) {
    key->cec += 256;
    return key->cec < 512 && key->ms <= 20000;
  }
  bool usb = sscanf(text, "KEY %31[0-9,] %15[0-9,] %u %u", keys, media, &key->modifiers, &key->ms) == 4;
  if (!usb && sscanf(text, "BLE %12[0-9A-F] %31[0-9,] %15[0-9,] %u %u", key->address, keys, media, &key->app, &key->ms) != 5) return false;
  sscanf(keys, "%u,%u,%u,%u,%u,%u", &k[0], &k[1], &k[2], &k[3], &k[4], &k[5]);
  sscanf(media, "%u,%u", &m[0], &m[1]);
  bool fits = key->modifiers <= 0xFF && key->ms <= 20000 && key->app <= 0xFF && (usb || !k[3]);
  for (int n = 0; n < 6; n++) fits = fits && (key->keys[n] = k[n]) == k[n];
  for (int n = 0; n < 2; n++) fits = fits && (key->media[n] = m[n]) == m[n];
  return fits;
}

static void told(const char *text) {
  key_press_t key;
  unsigned pin;
  heard = esp_timer_get_time();
  if (!strncmp(text, "LINK ", 5)) {
    set_link(text[5] == '1');
  } else if (!strncmp(text, "PAIR ", 5)) {
    bluetooth_pair(text[5] == '1');
  } else if (!strncmp(text, "FORGET ", 7)) {
    bluetooth_forget(text + 7);
  } else if (sscanf(text, "PIN %u", &pin) == 1) {
    if (pin < 256 && cec_use(pin)) keep("cec", pin);
  } else if (!strcmp(text, "NEW")) {
    keep("identity", kept("identity", 0) + 1);
    esp_restart();  // the stick has to see this adapter go, and another come
  } else if (!read_press(text, &key) || xQueueSend(presses, &key, 0) != pdTRUE) {
    say_text("ERR");
  }
}

static void from_pc_task(void *context) {
  static uint8_t in[1 + FRAME + 4 + 1], block[1024];
  size_t have = 0;
  bool escaped = false;
  for (;;) {
    int got = uart_read_bytes(PORT, block, 1, portMAX_DELAY);  // wait for one byte, then take all there is
    size_t more = 0;
    uart_get_buffered_data_len(PORT, &more);
    if (got == 1 && more) got += uart_read_bytes(PORT, block + 1, more < sizeof(block) - 1 ? more : sizeof(block) - 1, 0);
    for (int n = 0; n < got; n++) {
      uint8_t byte = block[n];
      if (byte == 0xC0) {
        uint32_t crc;
        if (have > 5 && have < sizeof(in) && (memcpy(&crc, in + have - 4, 4), crc == esp_rom_crc32_le(0, in, have - 4))) {
          in[have - 4] = 0;
          if (in[0] == 'E') to_stick(in + 1, have - 5);
          if (in[0] == 'T') told((const char *)in + 1);
        }
        have = 0;
        escaped = false;
      } else if (byte == 0xDB) {
        escaped = true;
      } else {
        if (escaped) byte = byte == 0xDC ? 0xC0 : 0xDB;
        escaped = false;
        if (have < sizeof(in)) in[have++] = byte;  // full means too long, so not one of ours
      }
    }
  }
}

static void to_pc_task(void *context) {
  packet_t *packet;
  for (;;) {
    xQueueReceive(to_pc, &packet, portMAX_DELAY);
    say('E', packet->data, packet->size);
    free(packet);
  }
}

// ---- buttons ----

static bool report(uint8_t id, const key_press_t *key) {  // key: NULL lets go
  static const key_press_t NOTHING;
  if (!key) key = &NOTHING;
  for (int n = 0; n < 200 && tud_mounted(); n++) {  // the stick fetches one of these at a time, every 10 ms
    if (tud_suspended()) {
      if (n == 0) tud_remote_wakeup();  // like any keyboard, a button wakes a sleeping stick
    } else if (tud_hid_ready() && (id == KEYBOARD ? tud_hid_keyboard_report(id, key->modifiers, key->keys) : tud_hid_report(id, key->media, sizeof(key->media)))) {
      return true;
    }
    vTaskDelay(1);  // 10 ms, the shortest there is here
  }
  return false;
}

static void press_task(void *context) {
  key_press_t key;
  for (;;) {
    xQueueReceive(presses, &key, portMAX_DELAY);
    if (key.cec || key.address[0]) {
      say_text((key.cec ? cec_press(key.cec - 256, key.ms) : bluetooth_press(key.address, key.keys, key.media, key.app, key.ms)) ? "OK" : "ERR");
      continue;
    }
    bool ok = (!key.keys[0] || report(KEYBOARD, &key)) && (!key.media[0] || report(MEDIA, &key));
    if (ok) vTaskDelay(pdMS_TO_TICKS(key.ms));
    if (key.keys[0]) ok = report(KEYBOARD, NULL) && ok;
    if (key.media[0]) ok = report(MEDIA, NULL) && ok;
    say_text(ok ? "OK" : "ERR");
  }
}

void app_main(void) {
  if (nvs_flash_init() != ESP_OK) {  // other firmware was on this board
    nvs_flash_erase();
    nvs_flash_init();
  }
  to_pc = xQueueCreate(48, sizeof(packet_t *));
  presses = xQueueCreate(1, sizeof(key_press_t));
  writing = xSemaphoreCreateMutex();

  const uart_config_t serial = {.baud_rate = BAUD, .data_bits = UART_DATA_8_BITS, .parity = UART_PARITY_DISABLE, .stop_bits = UART_STOP_BITS_1};
  ESP_ERROR_CHECK(uart_driver_install(PORT, 32768, 16384, 0, NULL, 0));
  ESP_ERROR_CHECK(uart_param_config(PORT, &serial));
  ESP_ERROR_CHECK(uart_set_pin(PORT, 43, 44, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
  ESP_ERROR_CHECK(uart_set_rx_full_threshold(PORT, 48));  // at this speed the 128 bytes the chip holds fill up quickly

  const uint16_t number = kept("identity", 0);
  tinyusb_net_config_t ethernet = {.on_recv_callback = from_stick};
  uint8_t *mac = ethernet.mac_addr;
  esp_read_mac(mac, ESP_MAC_ETH);
  mac[4] ^= number >> 8;
  mac[5] ^= number;
  snprintf(address, sizeof(address), "%02X%02X%02X%02X%02X%02X", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  ESP_ERROR_CHECK(tinyusb_net_init(&ethernet));
  tinyusb_config_t usb = TINYUSB_DEFAULT_CONFIG();
  usb.descriptor = (tinyusb_desc_config_t){.device = &DEVICE, .string = STRINGS, .string_count = 6, .full_speed_config = CONFIGURATION};
  ESP_ERROR_CHECK(tinyusb_driver_install(&usb));

  bluetooth_start();
  cec_start(kept("cec", 4));

  xTaskCreate(from_pc_task, "from_pc", 4096, NULL, 6, NULL);
  xTaskCreate(to_pc_task, "to_pc", 4096, NULL, 6, NULL);
  xTaskCreate(press_task, "press", 4096, NULL, 5, NULL);

  char now[180], before[180] = "", remotes[100];
  for (int n = 0;; n++) {
    if (link_up && esp_timer_get_time() - heard > SILENT) set_link(false);  // OpenVega is gone
    bluetooth_look();
    bluetooth_ready(remotes, sizeof(remotes));
    snprintf(now, sizeof(now), "BOARD 5 mounted=%d awake=%d pin=%d cec=%d pairing=%d remotes=%s", tud_mounted(), tud_mounted() && !tud_suspended(), cec_pin(), cec_stick(), bluetooth_pairing(), remotes);
    if (n % 10 == 0 || strcmp(now, before)) say_text(now);
    strcpy(before, now);
    vTaskDelay(pdMS_TO_TICKS(100));
  }
}
