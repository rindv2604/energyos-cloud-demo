"""Configure this PC's ESP32 source copy for Flespi without echoing the token."""
from getpass import getpass
from pathlib import Path
import re

folder = Path(__file__).resolve().parent
config = folder / "config.py"
ca_file = "mqtt_flespi_ca.der"
if not config.is_file() or not (folder / ca_file).is_file():
    raise SystemExit("Missing config.py or MQTT root CA")

token = getpass("Flespi MQTT token for ESP32: ").strip()
if not token or not token.isprintable() or any(char.isspace() for char in token):
    raise SystemExit("Invalid token")

settings = {
    "MQTT_HOST": "mqtt.flespi.io",
    "MQTT_PORT": 8883,
    "MQTT_USERNAME": token,
    "MQTT_PASSWORD": "",
    "MQTT_TLS": True,
    "MQTT_CA_FILE": ca_file,
}
source = config.read_text(encoding="utf-8")
for name, value in settings.items():
    assignment = f"{name} = {value!r}"
    source, count = re.subn(rf"^{name}[ \t]*=.*$", lambda _: assignment, source, flags=re.M)
    if not count:
        source = source.rstrip() + "\n" + assignment + "\n"

backup = folder / "config.py.before-flespi"
if not backup.exists():
    backup.write_bytes(config.read_bytes())
temp = folder / "config.py.next"
temp.write_text(source, encoding="utf-8")
temp.replace(config)
print("Config prepared. For an existing Flespi installation upload config.py only. See README.md for first setup.")
