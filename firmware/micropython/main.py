"""EnergyOS ESP32 Meter firmware for MicroPython.

For Flespi TLS on the ESP32, run build_esp32.py on the PC. Upload the
generated launcher and energyos.mpy as described in README.md.
"""

import json
import os
import time
import ubinascii

import network
import ntptime
from machine import Pin, PWM, UART

from config import *
from mqtt_simple import MQTTClient
from pzem004t import PZEM004T

try:
    from display import Display
except ImportError:
    Display = None


wifi = network.WLAN(network.STA_IF)
wifi.active(True)
try:
    wifi.config(pm=0xA11140)
except Exception:
    pass

# Dat GPIO ve muc OFF ngay khi khoi tao, tranh relay dong thoang qua khi reset.
relay = Pin(RELAY_PIN, Pin.OUT, value=1 if not RELAY_ACTIVE_HIGH else 0)
status_led = Pin(STATUS_LED_PIN, Pin.OUT, value=0)
button_on = Pin(BUTTON_ON_PIN, Pin.IN, Pin.PULL_UP)
button_off = Pin(BUTTON_OFF_PIN, Pin.IN, Pin.PULL_UP)
uart = UART(2, baudrate=9600, bits=8, parity=None, stop=1,
            tx=PZEM_TX_PIN, rx=PZEM_RX_PIN, timeout=1000)
pzem = PZEM004T(uart)

display = None
if USE_TFT and Display is not None:
    try:
        display = Display(TFT_SCLK, TFT_MOSI, TFT_CS, TFT_DC, TFT_RST)
    except Exception as exc:
        print("TFT disabled:", exc)

client = None
boot_session = ubinascii.hexlify(os.urandom(4)).decode()
sequence_no = 0
previous_power = 0.0
relay_on = False
auto_trip_latched = False
over_since = None
auto_trip_published = False
mqtt_online = False
time_synced = False
last_voltage = None
last_current = None
last_power = None
last_energy = None
last_pf = None
last_error = False
last_alert = False
last_alert_id = ""
last_mqtt_attempt = 0
last_mqtt_ping = 0
last_state_at = 0
pzem_status = "waiting" if USE_PZEM else "disabled"
last_sample_at = 0
last_spool_flush = 0
last_stats_save = 0
spool_inflight = set()
command_cache = []
stats = {}


def mqtt_topic(kind):
    return "energy/{}/{}".format(DEVICE_ID, kind)


def utc_iso():
    if not time_synced:
        return ""
    value = time.gmtime()
    return "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(
        value[0], value[1], value[2], value[3], value[4], value[5]
    )


def now_epoch():
    return time.time() if time_synced else 0


def parse_iso(value):
    try:
        if not value or len(value) < 19:
            return 0
        return time.mktime((int(value[0:4]), int(value[5:7]), int(value[8:10]),
                            int(value[11:13]), int(value[14:16]), int(value[17:19]), 0, 0))
    except Exception:
        return 0


def set_relay(on):
    global relay_on
    relay_on = bool(on)
    value = 1 if relay_on == RELAY_ACTIVE_HIGH else 0
    relay.value(value)
    status_led.value(1 if relay_on else 0)


def beep(frequency, duration_ms):
    try:
        buzzer = PWM(Pin(BUZZER_PIN), freq=frequency, duty=512)
        time.sleep_ms(duration_ms)
        buzzer.duty(0)
        buzzer.deinit()
    except Exception as exc:
        print("Buzzer error:", exc)


def render():
    if display is None:
        return
    try:
        display.render(last_voltage, last_current, last_power, last_energy,
                       relay_on, mqtt_online, last_error, last_alert)
    except Exception as exc:
        print("TFT render error:", exc)


def show_error(message):
    global last_error, last_alert
    last_error = True
    last_alert = False
    print("ERROR:", message)
    render()
    beep(500, 220)


def show_alert(message, audible=False):
    global last_error, last_alert
    last_error = False
    last_alert = True
    print("ALERT:", message)
    render()
    if audible:
        beep(1200, 180)


def show_live():
    global last_error, last_alert
    last_error = False
    last_alert = False
    render()


def publish_json(kind, data):
    if client is None or not mqtt_online:
        return False
    data = dict(data)
    data["kind"] = kind
    client.publish(mqtt_topic(kind), json.dumps(data), qos=0)
    return True


def publish_state():
    global last_state_at
    publish_json("state", {
        "device_id": DEVICE_ID,
        "pzem_status": pzem_status,
        "relay_on": relay_on,
        "auto_trip_latched": auto_trip_latched,
        "connection": "mqtt",
        "simulation": False,
        "created_at": utc_iso(),
    })
    last_state_at = time.ticks_ms()


def publish_auto_trip_alert():
    global auto_trip_published
    if not auto_trip_latched or auto_trip_published or not mqtt_online:
        return
    now = utc_iso()
    publish_json("alert", {
        "alert_id": "auto-trip-{}".format(boot_session),
        "device_id": DEVICE_ID,
        "alert_type": "auto_trip",
        "severity": "critical",
        "message": "Relay da tu ngat do vuot nguong duy tri",
        "created_at": now,
        "measured_at": now,
        "historical": False,
        "simulation": False,
    })
    auto_trip_published = True


def load_stats():
    global stats
    try:
        with open(ENERGY_STATS_FILE, "r") as file:
            stats = json.load(file)
    except Exception:
        stats = {}


def save_stats(force=False):
    global last_stats_save
    if not stats or (not force and time.ticks_diff(time.ticks_ms(), last_stats_save) < 30000):
        return
    temp_name = ENERGY_STATS_FILE + ".tmp"
    try:
        with open(temp_name, "w") as file:
            file.write(json.dumps(stats))
        try:
            os.remove(ENERGY_STATS_FILE)
        except OSError:
            pass
        os.rename(temp_name, ENERGY_STATS_FILE)
        last_stats_save = time.ticks_ms()
    except Exception as exc:
        print("Stats save error:", exc)


def update_stats(cumulative_kwh):
    if not time_synced:
        return
    now = time.gmtime()
    day_key = "{:04d}-{:02d}-{:02d}".format(now[0], now[1], now[2])
    month_key = "{:04d}-{:02d}".format(now[0], now[1])
    if stats.get("day_key") != day_key:
        if stats.get("day_key"):
            stats["yesterday_kwh"] = stats.get("today_kwh", 0.0)
            stats["has_yesterday"] = True
        stats["day_key"] = day_key
        stats["day_base_kwh"] = cumulative_kwh
        stats["today_kwh"] = 0.0
    if stats.get("month_key") != month_key:
        if stats.get("month_key"):
            stats["last_month_kwh"] = stats.get("month_kwh", 0.0)
            stats["has_last_month"] = True
        stats["month_key"] = month_key
        stats["month_base_kwh"] = cumulative_kwh
        stats["month_kwh"] = 0.0
    stats["today_kwh"] = max(0.0, cumulative_kwh - stats.get("day_base_kwh", cumulative_kwh))
    stats["month_kwh"] = max(0.0, cumulative_kwh - stats.get("month_base_kwh", cumulative_kwh))
    stats["initialized"] = True
    save_stats()


def spool(data):
    try:
        if os.stat(SPOOL_FILE)[6] > 64 * 1024:
            print("Spool full; dropping oldest measurement")
            return
    except OSError:
        pass
    try:
        with open(SPOOL_FILE, "a") as file:
            file.write(json.dumps(data) + "\n")
    except Exception as exc:
        print("Spool error:", exc)


def remove_spooled(sample_id):
    global spool_inflight
    spool_inflight.discard(sample_id)
    try:
        with open(SPOOL_FILE, "r") as source:
            lines = source.readlines()
        with open(SPOOL_FILE + ".tmp", "w") as target:
            for line in lines:
                try:
                    if json.loads(line).get("sample_id") != sample_id:
                        target.write(line)
                except Exception:
                    target.write(line)
        try:
            os.remove(SPOOL_FILE)
        except OSError:
            pass
        os.rename(SPOOL_FILE + ".tmp", SPOOL_FILE)
    except OSError:
        pass


def flush_spool():
    if not mqtt_online or client is None:
        return
    if time.ticks_diff(time.ticks_ms(), last_spool_flush) < 1000:
        return
    globals()["last_spool_flush"] = time.ticks_ms()
    try:
        with open(SPOOL_FILE, "r") as file:
            lines = file.readlines()
        sent = 0
        for line in lines:
            if sent >= 12:
                break
            try:
                data = json.loads(line)
            except Exception as exc:
                # A damaged old spool entry must not take down the live MQTT
                # connection used by relay control.  Ignore only that line;
                # valid queued telemetry can still be delivered.
                print("Spool malformed entry skipped:", exc)
                continue
            try:
                sample_id = data.get("sample_id")
                if not sample_id or sample_id in spool_inflight:
                    continue
                data["is_backfill"] = True
                client.publish(mqtt_topic("measurement"), json.dumps(data), qos=0)
                spool_inflight.add(sample_id)
                sent += 1
            except Exception as exc:
                # A transient socket error is handled by the normal MQTT
                # polling/reconnect path.  Do not tear down the client from
                # inside the spool loop and thereby lose relay commands.
                print("Spool publish deferred:", exc)
                return
    except OSError:
        return


def cache_command(command_id, payload):
    if not command_id:
        return
    command_cache.append((command_id, payload))
    while len(command_cache) > 8:
        command_cache.pop(0)


def cached_command(command_id):
    for cached_id, payload in command_cache:
        if cached_id == command_id:
            return payload
    return None


def on_measurement_ack(data):
    if data.get("saved") and data.get("sample_id"):
        remove_spooled(data["sample_id"])


def on_command(data):
    command_id = str(data.get("command_id", ""))
    old = cached_command(command_id)
    if old is not None:
        if mqtt_online:
            client.publish(mqtt_topic("command_ack"), old, qos=0)
        return

    action = str(data.get("action", "")).upper()
    requested_on = action == "ON" or (action == "SET_RELAY" and bool(data.get("relay_on", False)))
    accepted = True
    reason = "executed"
    if not command_id:
        accepted, reason = False, "missing_command_id"
    elif not time_synced:
        accepted, reason = False, "clock_not_synchronized"
    elif parse_iso(str(data.get("expires_at", ""))) <= now_epoch():
        accepted, reason = False, "expired_or_missing_expires_at"
    elif auto_trip_latched and requested_on:
        accepted, reason = False, "blocked_by_auto_trip_reset_required"
    elif action not in ("ON", "OFF", "SET_RELAY"):
        accepted, reason = False, "unsupported_action"
    else:
        set_relay(requested_on)
        show_live()
        print("COMMAND_EXECUTED:", command_id, "relay=", relay_on)

    if not accepted:
        show_error(reason)
    ack = {
        "command_id": command_id or "missing",
        "device_id": DEVICE_ID,
        "action": action,
        "accepted": accepted,
        "reason": reason,
        "executed_at": utc_iso(),
        "relay_on": relay_on,
        "simulation": False,
    }
    payload = json.dumps(ack)
    cache_command(command_id, payload)
    if mqtt_online:
        client.publish(mqtt_topic("command_ack"), payload, qos=0)
    if accepted:
        publish_state()


def on_alert(data):
    global last_alert_id
    alert_id = str(data.get("alert_id", ""))
    if alert_id and alert_id == last_alert_id:
        return
    last_alert_id = alert_id
    show_alert(str(data.get("message", data.get("alert_type", "alert")))[:30], not bool(data.get("historical", False)))


def mqtt_callback(topic, message):
    try:
        name = topic.decode() if isinstance(topic, bytes) else topic
        data = json.loads(message.decode() if isinstance(message, bytes) else message)
        if name.endswith("/command"):
            on_command(data)
        elif name.endswith("/measurement_ack"):
            on_measurement_ack(data)
        elif name.endswith("/alert"):
            on_alert(data)
    except Exception as exc:
        print("MQTT message error:", exc)


def disconnect_mqtt(reason="unknown"):
    global client, mqtt_online, spool_inflight
    print("MQTT disconnect:", reason)
    mqtt_online = False
    spool_inflight = set()
    if client is not None:
        try:
            client.disconnect()
        except Exception:
            pass
    client = None
    render()


def connect_mqtt():
    global client, mqtt_online, last_mqtt_attempt, last_mqtt_ping
    if not wifi.isconnected():
        return
    # Do not create a second client every retry interval while the current
    # session is healthy.  Reconnecting with the same MQTT client ID makes
    # Mosquitto take over the previous session and drops incoming commands.
    if mqtt_online and client is not None:
        return
    if time.ticks_diff(time.ticks_ms(), last_mqtt_attempt) < 5000:
        return
    last_mqtt_attempt = time.ticks_ms()
    candidate = None
    try:
        ensure_dns()
        ca = None
        if globals().get('MQTT_TLS', False):
            if not time_synced:
                sync_clock()
                if not time_synced:
                    return
            with open(globals().get('MQTT_CA_FILE', 'mqtt_ca.der'), 'rb') as cert:
                ca = cert.read()
        candidate = MQTTClient(DEVICE_ID, MQTT_HOST, MQTT_PORT,
                               MQTT_USERNAME or None, MQTT_PASSWORD or None,
                               tls_ca=ca)
        candidate.set_callback(mqtt_callback)
        candidate.connect()
        candidate.subscribe(mqtt_topic("command"), qos=1)
        candidate.subscribe(mqtt_topic("measurement_ack"), qos=1)
        candidate.subscribe(mqtt_topic("alert"), qos=1)
        client = candidate
        mqtt_online = True
        last_mqtt_ping = time.ticks_ms()
        print("MQTT connected to {}:{}".format(MQTT_HOST, MQTT_PORT))
        publish_state()
        publish_auto_trip_alert()
        render()
    except Exception as exc:
        mqtt_online = False
        client = None
        if candidate is not None:
            candidate.close()
        print("MQTT connect failed:", exc)


def poll_mqtt():
    global last_mqtt_ping
    if not mqtt_online or client is None:
        return
    try:
        if time.ticks_diff(time.ticks_ms(), last_mqtt_ping) >= 25000:
            client.ping()
            last_mqtt_ping = time.ticks_ms()
        client.check_msg()
        # A USB-only meter is still reachable. Never fabricate power samples.
        if time.ticks_diff(time.ticks_ms(), last_state_at) >= 15000:
            publish_state()
    except Exception as exc:
        print("MQTT disconnected:", exc)
        disconnect_mqtt("poll: " + str(exc))


def ensure_dns():
    # Some Windows hotspots give the station an IP but no DNS server.
    if wifi.ifconfig()[3] == "0.0.0.0":
        network.ipconfig(dns="8.8.8.8")


def sync_clock():
    global time_synced
    for host in ("time.google.com", "pool.ntp.org", "time.cloudflare.com"):
        try:
            ensure_dns()
            ntptime.host = host
            ntptime.timeout = 3
            ntptime.settime()
            # ESP32 can count seconds from 2000 instead of the Unix epoch.
            time_synced = time.gmtime()[0] >= 2024
            if time_synced:
                print("Clock synchronized:", utc_iso())
                return
        except Exception as exc:
            print("NTP unavailable:", exc)
        time.sleep_ms(1000)
    print("Clock not synchronized; relay commands will be rejected")


def connect_wifi():
    print("Connecting Wi-Fi:", WIFI_SSID)
    # ESP32 MicroPython can retain a half-initialized STA state after a soft
    # reset.  Clear it before connect so one transient radio error cannot
    # terminate main() and leave the device at the REPL prompt.
    try:
        wifi.active(True)
    except Exception as exc:
        print("Wi-Fi activate warning:", exc)
    try:
        if wifi.isconnected():
            print("Wi-Fi already connected:", wifi.ifconfig())
            sync_clock()
            return True
    except Exception as exc:
        print("Wi-Fi state warning:", exc)
    try:
        wifi.disconnect()
    except Exception:
        pass
    time.sleep_ms(200)
    try:
        wifi.connect(WIFI_SSID, WIFI_PASSWORD)
    except Exception as exc:
        print("Wi-Fi connect error:", exc)
        try:
            wifi.active(False)
            time.sleep_ms(300)
            wifi.active(True)
            wifi.connect(WIFI_SSID, WIFI_PASSWORD)
        except Exception as retry_exc:
            print("Wi-Fi retry error:", retry_exc)
            return False
    deadline = time.ticks_add(time.ticks_ms(), 15000)
    while not wifi.isconnected() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
        time.sleep_ms(250)
    if wifi.isconnected():
        print("Wi-Fi connected:", wifi.ifconfig())
        sync_clock()
        return True
    else:
        print("Wi-Fi connection failed; check SSID/password")
        return False


def check_button(pin, state):
    current = pin.value()
    now = time.ticks_ms()
    if current != state["last"]:
        state["changed"] = now
        state["last"] = current
    if current == 0 and not state["pressed"] and time.ticks_diff(now, state["changed"]) >= 35:
        state["pressed"] = True
        return True
    if current != 0:
        state["pressed"] = False
    return False


def local_relay_request(requested_on):
    if auto_trip_latched and requested_on:
        show_error("blocked by auto trip")
        return
    set_relay(requested_on)
    print("LOCAL_RELAY:", "ON" if requested_on else "OFF")
    publish_state()
    beep(1200 if requested_on else 700, 80)
    show_live()


def enforce_safety(power, current):
    global over_since, auto_trip_latched
    over = power > MAX_POWER_W or current > MAX_CURRENT_A
    now = time.ticks_ms()
    if over and over_since is None:
        over_since = now
    if not over:
        over_since = None
    if (over and over_since is not None and not auto_trip_latched and
            time.ticks_diff(now, over_since) >= TRIP_SUSTAIN_SECONDS * 1000):
        auto_trip_latched = True
        set_relay(False)
        show_alert("AUTO TRIP - relay OFF", True)
        publish_auto_trip_alert()
        publish_state()
        print("AUTO_TRIP: relay locked OFF until reset")


def publish_or_spool(data):
    if mqtt_online and client is not None:
        try:
            publish_json("measurement", data)
            return
        except Exception as exc:
            print("Measurement publish failed:", exc)
            disconnect_mqtt("measurement: " + str(exc))
    spool(data)


def read_and_publish():
    global pzem_status
    global sequence_no, previous_power, last_voltage, last_current
    global last_power, last_energy, last_pf, last_error, last_sample_at
    try:
        result = pzem.read()
    except Exception as exc:
        pzem_status = "unavailable"
        last_error = True
        print("PZEM read error:", exc)
        render()
        # Do not hammer a disconnected PZEM on every 50 ms loop.  Retrying at
        # the normal telemetry cadence leaves enough time for MQTT polling,
        # including incoming relay commands.
        last_sample_at = time.ticks_ms()
        return

    pzem_status = "ok"
    last_error = False
    voltage = result["voltage_v"]
    current = result["current_a"]
    power = result["power_w"]
    energy = result["energy_kwh"]
    pf = result["pf"]
    enforce_safety(power, current)
    last_voltage, last_current = voltage, current
    last_power, last_energy, last_pf = power, energy, pf
    update_stats(energy)
    sequence_no += 1
    now = utc_iso()
    sample = {
        "sample_id": "{}:{}:{}".format(DEVICE_ID, boot_session, sequence_no),
        "device_id": DEVICE_ID,
        "boot_session": boot_session,
        "sequence_no": sequence_no,
        "measured_at": now,
        "timestamp_known": bool(time_synced),
        "received_at": now,
        "voltage_v": voltage,
        "current_a": current,
        "power_w": power,
        "energy_kwh": energy,
        "pf": pf,
        "power_delta_w": 0.0 if sequence_no == 1 else power - previous_power,
        "relay_on": relay_on,
        "startup": sequence_no == 1,
        "simulation": False,
    }
    previous_power = power
    publish_or_spool(sample)
    last_sample_at = time.ticks_ms()
    show_live()
    print("sample #{}: V={:.1f} V, I={:.3f} A, P={:.1f} W, E={:.3f} kWh, PF={:.2f}, relay={}".format(
        sequence_no, voltage, current, power, energy, pf, "ON" if relay_on else "OFF"))


def report_pzem_disabled():
    """Keep network-only bench tests quiet when AC/PZEM is not connected."""
    global last_sample_at
    last_sample_at = time.ticks_ms()


def main():
    global last_sample_at
    set_relay(False)
    load_stats()
    render()
    print("EnergyOS MicroPython meter", DEVICE_ID)
    print("MQTT {}:{}; PZEM RX={} TX={}".format(MQTT_HOST, MQTT_PORT, PZEM_RX_PIN, PZEM_TX_PIN))
    connect_wifi()
    last_sample_at = time.ticks_ms() - SAMPLE_PERIOD_MS
    button_on_state = {"last": button_on.value(), "changed": time.ticks_ms(), "pressed": False}
    button_off_state = {"last": button_off.value(), "changed": time.ticks_ms(), "pressed": False}

    while True:
        if check_button(button_on, button_on_state):
            local_relay_request(True)
        if check_button(button_off, button_off_state):
            local_relay_request(False)

        if not wifi.isconnected():
            disconnect_mqtt("wifi_lost")
            connect_wifi()
        else:
            connect_mqtt()
            poll_mqtt()
            flush_spool()

        if USE_PZEM and time.ticks_diff(time.ticks_ms(), last_sample_at) >= SAMPLE_PERIOD_MS:
            read_and_publish()
        elif not USE_PZEM:
            report_pzem_disabled()
        save_stats()
        time.sleep_ms(50)


main()
