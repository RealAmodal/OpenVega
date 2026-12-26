// SPDX-License-Identifier: GPL-3.0-only
// HDMI CEC: one wire that every device on a TV shares. It is high by itself, and whoever talks pulls it low. This board is the TV, because a stick takes buttons from its TV.
// With a real TV on the wire it only sends the buttons, in the TV's name, and leaves the rest to that TV.
#include <string.h>

#include "driver/gpio.h"
#include "driver/gptimer.h"
#include "esp_rom_sys.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "remote.h"

#define ONE_BIT 2400  // microseconds, like all of these. A 1 is low for 600 of them, a 0 for 1500
#define START 4500
#define TV 0
#define ALL 15

// The pins a board has free: not its USB (19, 20), its serial port (43, 44), its memory (22 to 37), or the ones it starts with (0, 3, 45, 46). Also in board.py
static const uint8_t PINS[] = {1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 21, 38, 39, 40, 41, 42, 47};

typedef struct { uint8_t size, data[16]; } frame_t;
typedef enum { TAKEN, NOT_TAKEN, IN_USE } result_t;  // IN_USE: another device was talking

static gptimer_handle_t timer;
static QueueHandle_t came;
static SemaphoreHandle_t wire, sent;
static volatile uint8_t pin, stick;
static volatile bool is_tv;  // this board is the TV here
static volatile int64_t last_edge;

static inline int64_t now(void) {
  uint64_t count = 0;
  gptimer_get_raw_count(timer, &count);
  return count;
}

static inline void low(void) { gpio_set_level(pin, 0); }
static inline void let_go(void) { gpio_set_level(pin, 1); }

static inline void wake_at(int64_t when) {
  gptimer_alarm_config_t alarm = {.alarm_count = when};
  gptimer_set_alarm_action(timer, &alarm);
}

// ---- one frame out: the timer does each step, so nothing waits for it ----

static frame_t out;
static volatile bool sending, answering;  // answering: holding the wire low to say a byte arrived
static volatile int place;                // which bit: -1 is the start, then ten for each byte
static volatile enum { DOWN, UP, LOOK } step;
static volatile int64_t began;
static volatile result_t result;

static inline bool bit_at(int n) {
  int byte = n / 10, bit = n % 10;
  return bit < 8 ? out.data[byte] >> (7 - bit) & 1 : bit == 8 ? byte == out.size - 1 : true;  // the last two: whether it is the last byte, and room for an answer
}

static bool on_time(gptimer_handle_t which, const gptimer_alarm_event_data_t *event, void *context) {
  BaseType_t woke = pdFALSE;
  if (answering) {
    let_go();
    answering = false;
  } else if (sending && step == DOWN) {
    if (place == out.size * 10 || result != TAKEN) {
      sending = false;
      xSemaphoreGiveFromISR(sent, &woke);
    } else {
      began = now();
      low();
      step = UP;
      wake_at(began + (place < 0 ? 3700 : bit_at(place) ? 600 : 1500));
    }
  } else if (sending && step == UP) {
    let_go();
    step = LOOK;
    wake_at(began + (place < 0 ? 4100 : bit_at(place) ? 1050 : 1900));
  } else if (sending) {
    bool high = gpio_get_level(pin);
    if (place >= 0 && place % 10 == 9) {  // everyone may answer a frame for all by pulling it low, which means no
      if (high != ((out.data[0] & 15) == ALL)) result = NOT_TAKEN;
    } else if (!high) {
      result = IN_USE;
    }
    int64_t next = began + (place < 0 ? START : ONE_BIT);
    place++;
    step = DOWN;
    wake_at(next);
  }
  return woke == pdTRUE;
}

static result_t send(const uint8_t *data, int size) {
  result_t how = NOT_TAKEN;
  xSemaphoreTake(wire, portMAX_DELAY);
  for (int tries = 0; pin && tries < 5; tries++) {
    int waits = 0;
    while (waits < 50 && (now() - last_edge < 7 * ONE_BIT || !gpio_get_level(pin))) {  // until nobody is talking
      vTaskDelay(1);
      waits++;
    }
    if (waits == 50) break;  // low all the time: nothing is connected any more
    out.size = size;
    memcpy(out.data, data, size);
    place = -1;
    step = DOWN;
    result = TAKEN;
    xSemaphoreTake(sent, 0);
    sending = true;
    wake_at(now() + 50);
    if (xSemaphoreTake(sent, pdMS_TO_TICKS(500)) != pdTRUE) {
      sending = false;
      let_go();
      result = NOT_TAKEN;
    }
    last_edge = now();
    how = result;
    if (how == TAKEN || size == 1) break;  // one byte only asks whether that device is there
  }
  xSemaphoreGive(wire);
  return how;
}

#define SEND(...) send((const uint8_t[]){__VA_ARGS__}, sizeof((const uint8_t[]){__VA_ARGS__}))

// ---- frames in ----

static void on_edge(void *context) {
  static frame_t in;
  static int64_t fell;
  static int bits = -1;  // of the byte so far. -1: waiting for a start
  static uint8_t byte;
  static bool last;
  int64_t time = now();
  bool high = gpio_get_level(pin);
  last_edge = time;
  if (sending) {
    bits = -1;
    return;
  }
  if (!high) {
    fell = time;
    if (bits == 9 && is_tv && (in.data[0] & 15) == TV) {  // for us: hold it low to say so
      low();
      answering = true;
      wake_at(time + 1500);
    }
    return;
  }
  int64_t width = time - fell;
  BaseType_t woke = pdFALSE;
  if (width > 3300) {
    in.size = bits = 0;
  } else if (width < 150 || bits < 0) {
    return;
  } else if (bits < 8) {
    byte = byte << 1 | (width < 1050);
    bits++;
  } else if (bits == 8) {
    last = width < 1050;
    if (in.size < sizeof(in.data)) in.data[in.size++] = byte;
    bits = 9;
  } else {  // the answer has gone by
    bits = last ? -1 : 0;
    if (last && in.size > 1) xQueueSendFromISR(came, &in, &woke);
  }
  if (woke) portYIELD_FROM_ISR();
}

// ---- being the TV ----

static void reply(const frame_t *frame) {
  uint8_t who = frame->data[0] >> 4;
  if (!is_tv || (frame->data[0] & 15) != TV || who == TV || who == ALL) return;
  switch (frame->data[1]) {
    case 0x00: break;                                       // it does not know what we said
    case 0x44: case 0x45: break;                            // buttons
    case 0x83: SEND(ALL, 0x84, 0, 0, 0); break;             // where are you: the TV is at 0.0.0.0
    case 0x8F: SEND(who, 0x90, 0); break;                   // are you on: yes
    case 0x9F: SEND(who, 0x9E, 0x05); break;                // which CEC: 1.4
    case 0x46: SEND(who, 0x47, 'O', 'p', 'e', 'n', 'V', 'e', 'g', 'a'); break;
    default: SEND(who, 0x00, frame->data[1], 0);            // we do not know that one
  }
}

/* Whether a wire with something on it is connected: HDMI pulls it high by itself, an empty pin stays low for a while. */
static bool connected(void) {
  gpio_intr_disable(pin);
  low();
  esp_rom_delay_us(500);
  let_go();
  vTaskDelay(2);
  bool high = gpio_get_level(pin);
  if (high) gpio_intr_enable(pin);
  return high;
}

/* A Fire Stick calls itself that. If it doesn't, the only device there will do. */
static uint8_t look_for_stick(void) {
  static const uint8_t PLAYERS[] = {4, 8, 11};
  frame_t frame;
  uint8_t only = 0;
  int found = 0;
  for (int n = 0; n < 3; n++) {
    uint8_t who = PLAYERS[n];
    if (SEND(who) != TAKEN) continue;
    found++;
    only = who;
    if (SEND(who, 0x46) != TAKEN) continue;
    for (int tries = 0; tries < 8 && xQueueReceive(came, &frame, pdMS_TO_TICKS(250)) == pdTRUE; tries++) {
      if (frame.data[0] >> 4 == who && frame.data[1] == 0x47) {
        if (frame.size >= 9 && !memcmp(frame.data + 2, "Fire TV", 7)) return who;
        break;
      }
      reply(&frame);
    }
  }
  return found == 1 ? only : 0;
}

static void look(void *context) {
  frame_t frame;
  for (int quiet = 0;;) {
    if (xQueueReceive(came, &frame, pdMS_TO_TICKS(1000)) == pdTRUE) {
      reply(&frame);
      continue;
    }
    if (++quiet < (stick ? 10 : 3)) continue;  // seconds
    quiet = 0;
    if (!pin || (!stick && !connected())) continue;
    is_tv = SEND(TV) != TAKEN;  // does a TV answer?
    if (stick && SEND(stick) == TAKEN) continue;  // still there
    stick = 0;
    uint8_t found = look_for_stick();
    if (found && is_tv) SEND(ALL, 0x84, 0, 0, 0);  // so the stick gets to know its TV. It only takes buttons from one it knows
    stick = found;
  }
}

bool cec_press(uint8_t code, unsigned ms) {
  uint8_t to = stick;
  if (!to) return false;
  bool ok = SEND(to, 0x44, code) == TAKEN;
  for (unsigned held = 0; ok && held < ms; held += 400) {  // held down: said again and again
    if (held) ok = SEND(to, 0x44, code) == TAKEN;
    vTaskDelay(pdMS_TO_TICKS(ms - held < 400 ? ms - held : 400));
  }
  ok = SEND(to, 0x45) == TAKEN && ok;
  if (!ok) stick = 0;  // look for it again
  return ok;
}

// ---- starting, and changing the pin ----

uint8_t cec_pin(void) { return pin; }
uint8_t cec_stick(void) { return stick; }

bool cec_use(uint8_t other) {
  bool fits = !other || memchr(PINS, other, sizeof(PINS));
  if (!fits || other == pin) return fits;
  xSemaphoreTake(wire, portMAX_DELAY);
  if (pin) {
    gpio_isr_handler_remove(pin);
    gpio_reset_pin(pin);
  }
  stick = 0;
  pin = other;
  if (pin) {
    gpio_set_level(pin, 1);
    gpio_config_t wired = {.pin_bit_mask = 1ULL << pin, .mode = GPIO_MODE_INPUT_OUTPUT_OD, .intr_type = GPIO_INTR_ANYEDGE};
    gpio_config(&wired);
    gpio_intr_disable(pin);  // until something is connected
    gpio_isr_handler_add(pin, on_edge, NULL);
  }
  xSemaphoreGive(wire);
  return true;
}

static void start(void *first) {  // on the other core than USB and the serial port, and so are its interrupts
  gptimer_config_t clock = {.clk_src = GPTIMER_CLK_SRC_DEFAULT, .direction = GPTIMER_COUNT_UP, .resolution_hz = 1000000};
  gptimer_event_callbacks_t calls = {.on_alarm = on_time};
  gpio_install_isr_service(0);
  if (gptimer_new_timer(&clock, &timer) || gptimer_register_event_callbacks(timer, &calls, NULL) || gptimer_enable(timer) || gptimer_start(timer)) vTaskDelete(NULL);
  cec_use((uintptr_t)first);
  look(NULL);
}

void cec_start(uint8_t first) {
  came = xQueueCreate(8, sizeof(frame_t));
  wire = xSemaphoreCreateMutex();
  sent = xSemaphoreCreateBinary();
  xTaskCreatePinnedToCore(start, "cec", 4096, (void *)(uintptr_t)first, 5, NULL, 1);
}
