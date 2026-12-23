"""Copy to config.py and enter your Wi-Fi and MQTT broker address."""

WIFI_SSID = "your-wifi"
WIFI_PASSWORD = "your-password"
MQTT_HOST = "192.168.1.100"
MQTT_PORT = 1883
MQTT_USERNAME = ""
MQTT_PASSWORD = ""
MQTT_TLS = False
MQTT_CA_FILE = "mqtt_ca.der"

DEVICE_ID = "esp32-meter-02"
RELAY_ACTIVE_HIGH = False
RELAY_PIN = 26
PZEM_RX_PIN = 16
PZEM_TX_PIN = 17
TFT_SCLK = 18
TFT_MOSI = 23
TFT_CS = 5
TFT_DC = 21
TFT_RST = 22
BUTTON_ON_PIN = 32
BUTTON_OFF_PIN = 33
STATUS_LED_PIN = 2
BUZZER_PIN = 25

MAX_POWER_W = 2500.0
MAX_CURRENT_A = 10.0
# Sampling and consecutive count are fixed in main.py.
ELECTRICITY_PRICE_VND_PER_KWH = 2500

USE_TFT = True
USE_PZEM = True
SPOOL_FILE = "spool.ndjson"
ENERGY_STATS_FILE = "energy_stats.json"
