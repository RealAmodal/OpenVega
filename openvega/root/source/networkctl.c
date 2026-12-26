#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define KVS_LIBRARY "/usr/lib/libacehal_kv_storage.so.1"
#define NETMGR_LIBRARY "/usr/lib/libace_netmgr.so"
#define NET_INTF_KEY "NetIntfSetting"
#define WIFI_INTERFACE_ID 1u
#define ETHERNET_INTERFACE_ID 2u
#define NETWORK_DISABLED_MASK ((1u << WIFI_INTERFACE_ID) | (1u << ETHERNET_INTERFACE_ID))
#define SET_INTERFACE_STATE_FUNCTION 0x66u

typedef void (*kvs_init_fn)(const char *databases);
typedef int (*kvs_get_fn)(const char *key, void *value, int length);
typedef int (*kvs_set_fn)(const char *key, const void *value, unsigned int length);
typedef int (*netmgr_init_fn)(void);
typedef int (*netmgr_deinit_fn)(void);
typedef int (*netmgr_rpc_async_fn)(unsigned int interface_id,
                                   unsigned int function_id,
                                   void *payload,
                                   unsigned int payload_length);

static void *require_symbol(void *handle, const char *name)
{
    void *symbol;

    dlerror();
    symbol = dlsym(handle, name);
    if (symbol == NULL) {
        fprintf(stderr, "%s: %s\n", name, dlerror());
        exit(70);
    }
    return symbol;
}

static void *open_library(const char *path)
{
    void *handle = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (handle == NULL) {
        fprintf(stderr, "dlopen %s: %s\n", path, dlerror());
        exit(65);
    }
    return handle;
}

static uint16_t read_boot_setting(void *handle)
{
    kvs_init_fn initialize = (kvs_init_fn)require_symbol(
        handle, "aceKeyValueDsHal_init"
    );
    kvs_get_fn get_value = (kvs_get_fn)require_symbol(
        handle, "aceKeyValueDsHal_get"
    );
    uint16_t value = 0;
    int result;

    initialize("kvsDefault");
    result = get_value(NET_INTF_KEY, &value, sizeof(value));
    if (result == -8) {
        /* A reset device has not created this optional record yet. The stock
         * behavior in that state is both interfaces enabled at boot. Treat it
         * as the canonical zero value so boot-disable can create and verify
         * the record instead of making first-time installation impossible. */
        return 0;
    }
    if (result < 1) {
        fprintf(stderr, "get %s failed: %d\n", NET_INTF_KEY, result);
        exit(66);
    }
    return value;
}

static void write_boot_setting(void *handle, uint16_t value)
{
    kvs_set_fn set_value = (kvs_set_fn)require_symbol(
        handle, "aceKeyValueDsHal_set"
    );
    uint16_t verified;
    int result = set_value(NET_INTF_KEY, &value, sizeof(value));

    if (result != 0) {
        fprintf(stderr, "set %s failed: %d\n", NET_INTF_KEY, result);
        exit(67);
    }
    verified = read_boot_setting(handle);
    if (verified != value) {
        fprintf(stderr, "verification failed: value=0x%04x expected=0x%04x\n",
                verified, value);
        exit(68);
    }
}

static void print_boot_setting(const char *label, uint16_t value)
{
    printf("%s=0x%04x wifi_boot=%s ethernet_boot=%s\n",
           label,
           value,
           (value & (1u << WIFI_INTERFACE_ID)) ? "off" : "on",
           (value & (1u << ETHERNET_INTERFACE_ID)) ? "off" : "on");
}

static int parse_saved_setting(const char *text, uint16_t *value)
{
    unsigned int parsed = 0;
    unsigned int digit;

    if (text[0] != '0' || (text[1] != 'x' && text[1] != 'X') || text[2] == '\0')
        return -1;
    for (text += 2; *text != '\0'; ++text) {
        if (*text >= '0' && *text <= '9')
            digit = (unsigned int)(*text - '0');
        else if (*text >= 'a' && *text <= 'f')
            digit = (unsigned int)(*text - 'a') + 10u;
        else if (*text >= 'A' && *text <= 'F')
            digit = (unsigned int)(*text - 'A') + 10u;
        else
            return -1;
        if (parsed > (UINT16_MAX - digit) / 16u)
            return -1;
        parsed = parsed * 16u + digit;
    }
    *value = (uint16_t)parsed;
    return 0;
}

static int change_live_interface(unsigned int interface_id, int enable)
{
    void *handle = open_library(NETMGR_LIBRARY);
    netmgr_init_fn initialize = (netmgr_init_fn)require_symbol(
        handle, "aceNetMgr_init"
    );
    netmgr_deinit_fn deinitialize = (netmgr_deinit_fn)require_symbol(
        handle, "aceNetMgr_deinit"
    );
    netmgr_rpc_async_fn rpc_async = (netmgr_rpc_async_fn)require_symbol(
        handle, "aceNetMgr_rpcAsync"
    );
    unsigned int payload[2] = { enable ? 1u : 0u, 0u };
    int init_result = initialize();
    int rpc_result = init_result == 0
        ? rpc_async(interface_id, SET_INTERFACE_STATE_FUNCTION,
                    payload, sizeof(payload))
        : init_result;
    int deinit_result;

    usleep(250000);
    deinit_result = deinitialize();
    dlclose(handle);
    if (init_result != 0 || rpc_result != 0 || deinit_result != 0) {
        fprintf(stderr,
                "live interface change failed: id=%u init=%d rpc=%d deinit=%d\n",
                interface_id, init_result, rpc_result, deinit_result);
        return -1;
    }
    return 0;
}

static int change_live(const char *target, int enable)
{
    int result = 0;

    if (!strcmp(target, "wifi") || !strcmp(target, "all"))
        result |= change_live_interface(WIFI_INTERFACE_ID, enable);
    if (!strcmp(target, "ethernet") || !strcmp(target, "all"))
        result |= change_live_interface(ETHERNET_INTERFACE_ID, enable);
    if (strcmp(target, "wifi") && strcmp(target, "ethernet") && strcmp(target, "all")) {
        fprintf(stderr, "unknown interface: %s\n", target);
        return 64;
    }
    if (result != 0)
        return 69;
    printf("current_network=%s target=%s persist=false\n",
           enable ? "enabled" : "disabled", target);
    return 0;
}

static void usage(const char *program)
{
    fprintf(stderr,
            "usage: %s status|boot-disable|boot-restore HEX|enable-current wifi|ethernet|all|disable-current wifi|ethernet|all\n",
            program);
}

int main(int argc, char **argv)
{
    void *handle;
    uint16_t current;
    uint16_t updated;
    uint16_t saved;

    if (argc == 3 && !strcmp(argv[1], "enable-current"))
        return change_live(argv[2], 1);
    if (argc == 3 && !strcmp(argv[1], "disable-current"))
        return change_live(argv[2], 0);
    if (argc != 2 && !(argc == 3 && !strcmp(argv[1], "boot-restore"))) {
        usage(argv[0]);
        return 64;
    }

    handle = open_library(KVS_LIBRARY);
    current = read_boot_setting(handle);
    print_boot_setting("net_intf_setting", current);
    if (!strcmp(argv[1], "status")) {
        dlclose(handle);
        return 0;
    }
    if (!strcmp(argv[1], "boot-disable")) {
        updated = (uint16_t)(current | NETWORK_DISABLED_MASK);
    } else if (!strcmp(argv[1], "boot-restore") &&
               parse_saved_setting(argv[2], &saved) == 0) {
        updated = (uint16_t)((current & ~NETWORK_DISABLED_MASK) |
                             (saved & NETWORK_DISABLED_MASK));
    } else {
        usage(argv[0]);
        dlclose(handle);
        return 64;
    }
    if (updated != current)
        write_boot_setting(handle, updated);
    print_boot_setting("updated_net_intf_setting", updated);
    dlclose(handle);
    return 0;
}
