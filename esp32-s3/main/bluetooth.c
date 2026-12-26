// SPDX-License-Identifier: GPL-3.0-only
// A Fire TV remote over Bluetooth. Every stick it was paired with stays paired, also when the board restarts, and several can be connected at once.
#include <stdio.h>
#include <string.h>

#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "remote.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#define NAME "Amazon Fire TV Remote"
#define STICKS CONFIG_BT_NIMBLE_MAX_CONNECTIONS
#define KNOWN CONFIG_BT_NIMBLE_MAX_BONDS
#define SECOND 1000000LL

void ble_store_config_init(void);

// ---- what a stick reads from it. The same as bluetooth.py has ----

static const uint8_t REPORTS[] = {
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x05, 0x07, 0x85, 0x01, 0x95, 0x03, 0x75, 0x08, 0x15, 0x00, 0x25, 0xFF, 0x19, 0x00, 0x29, 0xFF, 0x81, 0x00, 0xC0,  // 1: three keys
    0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0x85, 0x02, 0x95, 0x02, 0x75, 0x10, 0x15, 0x00, 0x26, 0x9C, 0x02, 0x19, 0x00, 0x2A, 0x9C, 0x02, 0x81, 0x00, 0xC0,  // 2: two media buttons
    0x06, 0xFF, 0x00, 0x09, 0x00, 0xA1, 0x01, 0x85, 0xF0, 0x95, 0x50, 0x75, 0x08, 0x15, 0x00, 0x25, 0xFF, 0x81, 0x00,  // Amazon's own, for the microphone, the lights and the app buttons
    0x85, 0xF1, 0x95, 0x03, 0x75, 0x08, 0x09, 0x00, 0x81, 0x02, 0x85, 0xF2, 0x95, 0x01, 0x75, 0x08, 0x09, 0x00, 0x91, 0x02, 0x85, 0xF3, 0x95, 0x0A, 0x75, 0x08, 0x09, 0x00, 0x91, 0x02,
    0x85, 0xEF, 0x95, 0x03, 0x75, 0x08, 0x15, 0x00, 0x25, 0xFF, 0x19, 0x00, 0x29, 0xFF, 0x09, 0x01, 0x81, 0x00, 0xC0,
    0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0x85, 0x03, 0x05, 0x01, 0x09, 0x06, 0xA1, 0x02, 0x05, 0x06, 0x09, 0x20, 0x15, 0x00, 0x26, 0x64, 0x00, 0x75, 0x08, 0x95, 0x01, 0x81, 0x02, 0xC0, 0xC0};  // 3: the battery

typedef struct { uint8_t size; const void *data; } value_t;
#define VALUE(...) (void *)&(const value_t){sizeof((const uint8_t[]){__VA_ARGS__}), (const uint8_t[]){__VA_ARGS__}}
#define TEXT(words) (void *)&(const value_t){sizeof(words) - 1, words}

static uint16_t keys_handle, media_handle, app_handle;

static int answer(uint16_t connection, uint16_t handle, struct ble_gatt_access_ctxt *context, void *arg) {
  const value_t *value = arg;
  if (context->op == BLE_GATT_ACCESS_OP_WRITE_CHR) return 0;  // the stick switches the microphone on and off, or sleeps. There is nothing to do
  return os_mbuf_append(context->om, value->data, value->size) ? BLE_ATT_ERR_INSUFFICIENT_RES : 0;
}

#define UUID(number) BLE_UUID16_DECLARE(number)
#define REPORT(id, kind) .descriptors = (struct ble_gatt_dsc_def[]){{.uuid = UUID(0x2908), .att_flags = BLE_ATT_F_READ, .access_cb = answer, .arg = VALUE(id, kind)}, {0}}
#define INPUT (BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_READ_ENC | BLE_GATT_CHR_F_NOTIFY | BLE_GATT_CHR_F_NOTIFY_INDICATE_ENC)
#define OUTPUT (BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_READ_ENC | BLE_GATT_CHR_F_WRITE_NO_RSP | BLE_GATT_CHR_F_WRITE_ENC)

static const uint8_t NONE[80];
static const struct ble_gatt_svc_def SERVICES[] = {
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = UUID(0x1812), .characteristics = (struct ble_gatt_chr_def[]){  // keyboard and remote
        {.uuid = UUID(0x2A4E), .access_cb = answer, .arg = VALUE(1), .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_WRITE_NO_RSP},
        {.uuid = UUID(0x2A4A), .access_cb = answer, .arg = VALUE(0x11, 0x01, 0x00, 0x02), .flags = BLE_GATT_CHR_F_READ},
        {.uuid = UUID(0x2A4C), .access_cb = answer, .arg = VALUE(0), .flags = BLE_GATT_CHR_F_WRITE_NO_RSP},
        {.uuid = UUID(0x2A4B), .access_cb = answer, .arg = (void *)&(const value_t){sizeof(REPORTS), REPORTS}, .flags = BLE_GATT_CHR_F_READ},
        {.uuid = UUID(0x2A4D), .access_cb = answer, .arg = (void *)&(const value_t){3, NONE}, .flags = INPUT, REPORT(0x01, 1), .val_handle = &keys_handle},
        {.uuid = UUID(0x2A4D), .access_cb = answer, .arg = (void *)&(const value_t){80, NONE}, .flags = INPUT, REPORT(0xF0, 1)},
        {.uuid = UUID(0x2A4D), .access_cb = answer, .arg = (void *)&(const value_t){1, NONE}, .flags = OUTPUT, REPORT(0xF2, 2)},
        {.uuid = UUID(0x2A4D), .access_cb = answer, .arg = (void *)&(const value_t){4, NONE}, .flags = INPUT, REPORT(0x02, 1), .val_handle = &media_handle},
        {.uuid = UUID(0x2A4D), .access_cb = answer, .arg = (void *)&(const value_t){3, NONE}, .flags = INPUT, REPORT(0xEF, 1), .val_handle = &app_handle},
        {0}}},
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = UUID(0x180F), .characteristics = (struct ble_gatt_chr_def[]){  // battery
        {.uuid = UUID(0x2A19), .access_cb = answer, .arg = VALUE(100), .flags = BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_NOTIFY},
        {0}}},
    {.type = BLE_GATT_SVC_TYPE_PRIMARY, .uuid = UUID(0x180A), .characteristics = (struct ble_gatt_chr_def[]){  // what it is
        {.uuid = UUID(0x2A29), .access_cb = answer, .arg = TEXT("Amazon"), .flags = BLE_GATT_CHR_F_READ},
        {.uuid = UUID(0x2A24), .access_cb = answer, .arg = TEXT(NAME), .flags = BLE_GATT_CHR_F_READ},
        {.uuid = UUID(0x2A26), .access_cb = answer, .arg = TEXT("53399901"), .flags = BLE_GATT_CHR_F_READ},  // its firmware: newer than any a stick could want to update it to
        {.uuid = UUID(0x2A50), .access_cb = answer, .arg = VALUE(0x01, 0x71, 0x01, 0x2F, 0x04, 0x7C, 0x00), .flags = BLE_GATT_CHR_F_READ},  // Amazon, 0x042F, 0x007C. A stick only takes its own remotes by itself
        {0}}},
    {0}};

// ---- the sticks ----

typedef struct {
  volatile bool used, fresh, safe, keys, media;  // fresh: not paired before. safe: encrypted. keys, media: it listens to those buttons
  volatile uint16_t handle;
  volatile int64_t since, asked;
} stick_t;

static stick_t sticks[STICKS];
static volatile bool ready, again;  // again: who may connect has changed
static volatile int64_t open_until;  // a new stick may pair until then
static uint8_t own_address;

static stick_t *find(uint16_t handle) {
  for (int n = 0; n < STICKS; n++) {
    if (sticks[n].used && sticks[n].handle == handle) return &sticks[n];
  }
  return NULL;
}

static bool takes_buttons(const stick_t *stick) { return stick->used && stick->safe && stick->keys && stick->media; }

bool bluetooth_pairing(void) { return open_until > esp_timer_get_time(); }

static bool is_paired(const ble_addr_t *address) {
  struct ble_store_key_sec key = {.peer_addr = *address};
  struct ble_store_value_sec value;
  return ble_store_read_peer_sec(&key, &value) == 0;
}

static int happened(struct ble_gap_event *event, void *context) {
  struct ble_gap_conn_desc who;
  stick_t *stick;
  switch (event->type) {
    case BLE_GAP_EVENT_CONNECT:
      again = true;
      if (event->connect.status || ble_gap_conn_find(event->connect.conn_handle, &who)) break;
      for (stick = sticks; stick < sticks + STICKS && stick->used; stick++) {}
      if (stick == sticks + STICKS) {
        ble_gap_terminate(event->connect.conn_handle, BLE_ERR_REM_USER_CONN_TERM);
        break;
      }
      *stick = (stick_t){.handle = event->connect.conn_handle, .fresh = !is_paired(&who.peer_id_addr), .since = esp_timer_get_time(), .asked = esp_timer_get_time()};
      stick->used = true;
      ble_gattc_exchange_mtu(stick->handle, NULL, NULL);
      ble_gap_security_initiate(stick->handle);  // a stick that looks for its remote waits for this
      break;
    case BLE_GAP_EVENT_DISCONNECT:
      again = true;
      if ((stick = find(event->disconnect.conn.conn_handle))) stick->used = false;
      break;
    case BLE_GAP_EVENT_ENC_CHANGE:
      if ((stick = find(event->enc_change.conn_handle)) && !ble_gap_conn_find(stick->handle, &who)) stick->safe = who.sec_state.encrypted;
      break;
    case BLE_GAP_EVENT_SUBSCRIBE:
      if (!(stick = find(event->subscribe.conn_handle))) break;
      if (event->subscribe.attr_handle == keys_handle) stick->keys = event->subscribe.cur_notify;
      if (event->subscribe.attr_handle == media_handle) stick->media = event->subscribe.cur_notify;
      break;
    case BLE_GAP_EVENT_REPEAT_PAIRING:  // the stick was reset, so it forgot this remote
      if (!ble_gap_conn_find(event->repeat_pairing.conn_handle, &who)) ble_store_util_delete_peer(&who.peer_id_addr);
      if ((stick = find(event->repeat_pairing.conn_handle))) stick->fresh = true;
      return BLE_GAP_REPEAT_PAIRING_RETRY;
  }
  return 0;
}

void bluetooth_pair(bool on) {
  struct ble_gap_conn_desc who;
  for (stick_t *stick = sticks; on && stick < sticks + STICKS; stick++) {
    if (!stick->used || takes_buttons(stick) || esp_timer_get_time() - stick->since < 5 * SECOND || ble_gap_conn_find(stick->handle, &who)) continue;
    ble_store_util_delete_peer(&who.peer_id_addr);  // right after a factory reset a stick can pair and then ignore every button. Starting over helps
    ble_gap_terminate(stick->handle, BLE_ERR_REM_USER_CONN_TERM);
  }
  open_until = on ? esp_timer_get_time() + 60 * SECOND : 0;
}

// ---- being found ----

enum { NOBODY, PAIRED, ANYONE };  // who may connect

static int waiting_for(ble_addr_t *away) {
  ble_addr_t paired[KNOWN];
  struct ble_gap_conn_desc who;
  int count = 0, left = 0;
  if (ble_store_util_bonded_peers(paired, &count, KNOWN)) return 0;
  for (int n = 0; n < count; n++) {
    if (ble_gap_conn_find_by_addr(&paired[n], &who)) away[left++] = paired[n];
  }
  return left;
}

static bool be_found(int by, const ble_addr_t *away, int count) {
  const uint8_t amazon[] = {0x71, 0x01, 0x04, 0x2F};
  struct ble_hs_adv_fields first = {.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP, .uuids16 = (ble_uuid16_t[]){BLE_UUID16_INIT(0x1812)}, .num_uuids16 = 1, .uuids16_is_complete = 1,
                                    .appearance = 0x03C0, .appearance_is_present = 1, .mfg_data = amazon, .mfg_data_len = sizeof(amazon), .tx_pwr_lvl = BLE_HS_ADV_TX_PWR_LVL_AUTO, .tx_pwr_lvl_is_present = 1};
  struct ble_hs_adv_fields more = {.name = (const uint8_t *)NAME, .name_len = strlen(NAME), .name_is_complete = 1};
  struct ble_gap_adv_params how = {.conn_mode = BLE_GAP_CONN_MODE_UND, .disc_mode = BLE_GAP_DISC_MODE_GEN, .itvl_min = BLE_GAP_ADV_ITVL_MS(20), .itvl_max = BLE_GAP_ADV_ITVL_MS(30),
                                   .filter_policy = by == PAIRED ? BLE_HCI_ADV_FILT_BOTH : BLE_HCI_ADV_FILT_NONE};
  return (by != PAIRED || !ble_gap_wl_set(away, count)) && !ble_gap_adv_set_fields(&first) && !ble_gap_adv_rsp_set_fields(&more) && !ble_gap_adv_start(own_address, NULL, BLE_HS_FOREVER, &how, happened, NULL);
}

void bluetooth_look(void) {
  static int now = NOBODY;
  static ble_addr_t away[KNOWN];
  if (!ready) return;
  int64_t time = esp_timer_get_time();
  int here = 0;
  for (stick_t *stick = sticks; stick < sticks + STICKS; stick++) {
    if (!stick->used) continue;
    here++;
    if (stick->fresh && takes_buttons(stick)) {  // that is the one we were looking for
      stick->fresh = false;
      open_until = 0;
    }
    if (stick->safe) continue;
    if (time - stick->since > 20 * SECOND) {
      ble_gap_terminate(stick->handle, BLE_ERR_REM_USER_CONN_TERM);
      stick->since = time;
    } else if (time - stick->asked > SECOND) {
      ble_gap_security_initiate(stick->handle);
      stick->asked = time;
    }
  }
  int count = here < STICKS && !bluetooth_pairing() ? waiting_for(away) : 0;
  int want = here == STICKS ? NOBODY : bluetooth_pairing() ? ANYONE : count ? PAIRED : NOBODY;
  if (!ble_gap_adv_active()) now = NOBODY;  // it stops when a stick connects
  if (now != NOBODY && (now != want || again)) {
    ble_gap_adv_stop();
    now = NOBODY;  // and on again the next time: right after stopping it often fails
  } else if (now != want && be_found(want, away, count)) {
    now = want;
  }
  again = false;
}

void bluetooth_ready(char *list, unsigned size) {
  struct ble_gap_conn_desc who;
  unsigned end = 0;
  for (stick_t *stick = sticks; stick < sticks + STICKS; stick++) {
    if (!takes_buttons(stick) || ble_gap_conn_find(stick->handle, &who) || end + 14 > size) continue;
    const uint8_t *at = who.peer_id_addr.val;
    end += snprintf(list + end, size - end, "%s%02X%02X%02X%02X%02X%02X", end ? "," : "", at[5], at[4], at[3], at[2], at[1], at[0]);
  }
  if (!end) snprintf(list, size, "-");
}

// ---- buttons ----

static bool tell(uint16_t connection, uint16_t handle, const void *data, unsigned size) {
  struct os_mbuf *packet = ble_hs_mbuf_from_flat(data, size);
  return packet && ble_gatts_notify_custom(connection, handle, packet) == 0;
}

static bool read_address(const char *text, ble_addr_t *address) {
  unsigned at[6];
  if (sscanf(text, "%2x%2x%2x%2x%2x%2x", &at[5], &at[4], &at[3], &at[2], &at[1], &at[0]) != 6) return false;
  *address = (ble_addr_t){.type = BLE_ADDR_PUBLIC};
  for (int n = 0; n < 6; n++) address->val[n] = at[n];
  return true;
}

static stick_t *called(const char *text) {
  struct ble_gap_conn_desc who;
  ble_addr_t address;
  for (stick_t *stick = sticks; read_address(text, &address) && stick < sticks + STICKS; stick++) {
    if (stick->used && !ble_gap_conn_find(stick->handle, &who) && !memcmp(who.peer_id_addr.val, address.val, 6)) return stick;
  }
  return NULL;
}

bool bluetooth_press(const char *address, const uint8_t keys[3], const uint16_t media[2], uint8_t app, unsigned ms) {
  static const uint8_t nothing[4];
  const uint8_t apps[3] = {app};
  stick_t *stick = called(address);
  if (!stick || !takes_buttons(stick)) return false;
  bool ok = (!keys[0] || tell(stick->handle, keys_handle, keys, 3)) && (!media[0] || tell(stick->handle, media_handle, media, 4)) && (!app || tell(stick->handle, app_handle, apps, 3));
  vTaskDelay(pdMS_TO_TICKS(ms));
  if (keys[0]) ok = tell(stick->handle, keys_handle, nothing, 3) && ok;
  if (media[0]) ok = tell(stick->handle, media_handle, nothing, 4) && ok;
  if (app) ok = tell(stick->handle, app_handle, nothing, 3) && ok;
  return ok;
}

void bluetooth_forget(const char *text) {
  ble_addr_t address;
  stick_t *stick = called(text);
  if (read_address(text, &address)) ble_store_util_delete_peer(&address);
  if (stick) ble_gap_terminate(stick->handle, BLE_ERR_REM_USER_CONN_TERM);
  again = true;
}

// ---- starting ----

static void started(void) { ready = ble_hs_util_ensure_addr(0) == 0 && ble_hs_id_infer_auto(0, &own_address) == 0; }
static void stopped(int why) { ready = false; }

static void run(void *context) {
  nimble_port_run();
  nimble_port_freertos_deinit();
}

void bluetooth_start(void) {
  if (nimble_port_init() != ESP_OK) return;
  ble_hs_cfg.sync_cb = started;
  ble_hs_cfg.reset_cb = stopped;
  ble_hs_cfg.store_status_cb = ble_store_util_status_rr;  // full: the oldest goes
  ble_hs_cfg.sm_io_cap = BLE_SM_IO_CAP_NO_IO;
  ble_hs_cfg.sm_bonding = ble_hs_cfg.sm_sc = 1;
  ble_hs_cfg.sm_our_key_dist = ble_hs_cfg.sm_their_key_dist = BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID;
  ble_att_set_preferred_mtu(185);
  ble_svc_gap_init();
  ble_svc_gatt_init();
  ble_svc_gap_device_name_set(NAME);
  ble_svc_gap_device_appearance_set(0x03C0);
  if (ble_gatts_count_cfg(SERVICES) || ble_gatts_add_svcs(SERVICES)) return;
  ble_store_config_init();
  nimble_port_freertos_init(run);
}
