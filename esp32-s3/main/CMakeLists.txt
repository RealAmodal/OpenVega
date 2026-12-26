idf_component_register(SRCS "main.c" "bluetooth.c" "cec.c" PRIV_REQUIRES bt esp_driver_gpio esp_driver_gptimer esp_driver_uart esp_timer nvs_flash)
