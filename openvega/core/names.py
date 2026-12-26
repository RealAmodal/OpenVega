"""Names that more than one part needs."""
WIFI, ETHERNET = "Wi-Fi", "Ethernet"  # the two kinds of adapter
USB, TURNSTILE, BLUETOOTH, CEC = WAYS = "USB", "Turnstile", "Bluetooth", "CEC"  # how buttons can reach a stick. The first one it has is used until another is picked
USES = {"keyboard": "USB keyboard", "ethernet": "Ethernet", "bluetooth": "Bluetooth remote"}  # what a stick can have of the ESP32-S3
BOARD, ADAPTER = "ESP32-S3", "esp32s3"  # what the board is called, and its network adapter on this computer
PASSWORD = "12345678"  # of the Wi-Fi hotspot
REPLUG = (("Same Network", 0, False), ("Same Network + Advance Time", 48 * 3600, False), ("New Network", 0, True), ("New Network + Advance Time", 48 * 3600, True))
